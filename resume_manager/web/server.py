"""The web page: make, edit and download resumes, and look after the pool.

Standard library server over the same code the commands use. By default only this computer can
open it. With --lan other devices can too, and every page then needs the passcode.
"""

import hashlib
import hmac
import ipaddress
import json
import os
import secrets
import tempfile
import threading
import time
import uuid
from collections import deque
from contextlib import closing
from http.cookies import SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from io import BytesIO
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, quote, urlparse

import yaml
from pydantic import ValidationError

from ..brand import DEFAULT, presets
from ..db import get_connection, init_db
from ..db.queries import COLUMNS, get_all_content, insert, rows, update
from ..generate import make as maker
from ..generate.gaps import find_gaps
from ..generate.tailor import Plan
from ..intake.career_file import import_yaml
from ..intake.collect import collect
from ..intake.merge import normal_date
from ..render.renderer import RenderError

STATIC = Path(__file__).parent / "static"
FONTS = Path(__file__).parent.parent / "brand" / "fonts"
TYPES = {
    ".html": "text/html; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".js": "text/javascript; charset=utf-8",
    ".jpg": "image/jpeg",
    ".svg": "image/svg+xml",
    ".ttf": "font/ttf",
}
OPEN_TO_ALL = ("/login", "/static/app.css", "/static/login.js", "/static/icon.svg")
MAX_BODY = 512 * 1024
MAX_WRONG, WRONG_WINDOW = 10, 600  # wrong passcodes allowed in this many seconds, across all devices
EDITABLE = set(COLUMNS)


class Problem(Exception):
    """Something the person can fix. The message is shown on the page."""


def access(db_path: Path) -> tuple[Path, str, str]:
    """The passcode file beside the database, the passcode, and the key that signs logins."""
    path = db_path.parent / "web-access.json"
    if not path.exists():
        letters = "abcdefghjkmnpqrstuvwxyz23456789"
        words = ["".join(secrets.choice(letters) for _ in range(4)) for _ in range(3)]
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "w") as f:
            json.dump({"passcode": "-".join(words), "key": secrets.token_hex(32)}, f, indent=2)
    saved = json.loads(path.read_text())
    return path, saved["passcode"], saved["key"]


class Workshop:
    """Everything the page can do, apart from HTTP."""

    def __init__(self, db_path: Path):
        self.db_path = db_path
        self.tasks: dict[str, dict[str, Any]] = {}
        self.busy = threading.Lock()  # one paid model run at a time
        self.drawing = threading.Lock()  # one PDF browser at a time

    def connect(self):
        return closing(get_connection(self.db_path))

    def state(self) -> dict:
        with self.connect() as conn:
            pool = get_all_content(conn, include_hidden=True)
            gaps = find_gaps(get_all_content(conn))
        looks = [{"id": k, "description": v} for k, v in presets().items()]
        return {"pool": pool, "gaps": gaps, "looks": looks, "resumes": self.resumes()}

    # ---- the pool

    def save(self, table: str, record_id: int | None, fields: dict) -> dict:
        if table not in EDITABLE:
            raise Problem("That can't be edited here.")
        fields = {k: (v.strip() or None) if isinstance(v, str) else v for k, v in fields.items()}
        needed = {"jobs": ("company", "role", "start_date"), "bullets": ("content",), "extras": ("title",)}
        needed |= {"skills": ("name",), "education": ("institution",), "volunteer": ("organization", "role")}
        needed |= {"profile": ("name",)}
        for name in needed[table]:
            if not fields.get(name) and (record_id is None or name in fields):
                raise Problem(f"Please fill in the {name.replace('_', ' ')}.")
        try:
            for name in ("start_date", "end_date"):
                if fields.get(name):
                    fields[name] = normal_date(fields[name])
            if table == "bullets" and record_id is None:
                fields.setdefault("source", f"typed on the web page {time.strftime('%Y-%m-%d')}")
            with self.connect() as conn:
                if record_id is None:
                    return {"id": insert(conn, table, **fields)}
                if not rows(conn, table, "WHERE id = ?", (record_id,)):
                    raise Problem("That entry is no longer there. Reload the page.")
                update(conn, table, record_id, **fields)
        except ValueError as e:
            raise Problem(str(e)) from e
        return {"id": record_id}

    def add_found(self, data: dict) -> dict:
        """Put reviewed proposals from read_notes into the pool."""
        with tempfile.TemporaryDirectory() as tmp, self.connect() as conn:
            path = Path(tmp) / "additions.yaml"
            path.write_text(yaml.safe_dump({k: data[k] for k in ("jobs", "extras") if data.get(k)}))
            try:
                return import_yaml(path, conn)
            except (ValueError, TypeError, AttributeError) as e:
                raise Problem(f"Couldn't add those: {e}") from e

    # ---- slow work, run in the background while the page waits

    def start(self, kind: str, work, *args) -> dict:
        if not self.busy.acquire(blocking=False):
            raise Problem("Something is already being written. Wait for it to finish.")
        task_id = uuid.uuid4().hex
        self.tasks[task_id] = {"kind": kind, "state": "working"}

        def run() -> None:
            try:
                self.tasks[task_id] |= {"result": work(*args), "state": "done"}
            except Exception as e:  # noqa: BLE001 - whatever went wrong has to reach the page, not just the log
                self.tasks[task_id] |= {"state": "failed", "error": str(e) or type(e).__name__}
            finally:
                self.busy.release()

        threading.Thread(target=run, daemon=True).start()
        return {"task": task_id}

    def make(self, posting: str, questions: list[str], brand: str, layout: str, pages: int, rewrite: bool) -> dict:
        with self.connect() as conn:
            content = get_all_content(conn)
            if not content["profile"] or not content["jobs"]:
                raise Problem("The pool has no career in it yet.")
            tailored = maker.choose(content, posting, questions, pages, rewrite)
            with self.drawing:
                made = maker.make(conn, content, tailored, posting, brand, layout, pages)
        return {"resume": made.folder.name}

    def read_notes(self, notes: str) -> dict:
        with self.connect() as conn:
            content = get_all_content(conn, include_hidden=True)
        data, left_out, questions = collect(notes, content)
        for job in data.get("jobs", []):
            if str(job.get("start_date", "")).startswith("FILL IN"):
                job["start_date"] = ""
        return {"data": data, "left_out": left_out, "questions": questions}

    # ---- finished resumes

    def folder(self, name: str) -> Path:
        base = maker.output_base()
        if name not in {p.name for p in base.iterdir() if (p / "plan.json").is_file()} if base.is_dir() else True:
            raise Problem("That resume isn't there any more.")
        return base / name

    def resumes(self) -> list[dict]:
        base, found = maker.output_base(), []
        for path in base.glob("*/plan.json") if base.is_dir() else []:
            try:
                plan = json.loads(path.read_text())
            except ValueError:
                continue
            pdf = self.pdf(path.parent)
            if pdf:
                about = {"id": path.parent.name, "role": plan.get("role"), "company": plan.get("company")}
                found.append({**about, "changed": pdf.stat().st_mtime, **self.look(path.parent)})
        return sorted(found, key=lambda r: r["changed"], reverse=True)

    def look(self, folder: Path) -> dict:
        saved = maker.read_settings(folder)
        layout = saved.get("layout") if saved.get("layout") in maker.LAYOUTS else "brand"
        return {"brand": saved.get("brand") or DEFAULT, "layout": layout, "pages": saved.get("pages") or 1}

    def pdf(self, folder: Path) -> Path | None:
        """The PDF on show: the one last written."""
        return max(folder.glob("*.pdf"), key=lambda p: p.stat().st_mtime, default=None)

    def resume(self, name: str) -> dict:
        folder = self.folder(name)
        saved, posting, pdf = maker.read_settings(folder), folder / "posting.txt", self.pdf(folder)
        return {
            "id": name,
            "plan": json.loads((folder / "plan.json").read_text()),
            "posting": posting.read_text() if posting.exists() else "",
            "notes": saved.get("notes", []),
            "rejected": saved.get("rejected", []),
            "checked": saved.get("checked", True),
            "file": pdf.name if pdf else "",
            "sheets": self.sheet_count(pdf) if pdf else 0,
            **self.look(folder),
        }

    def redraw(self, name: str, plan: dict, brand: str, layout: str, pages: int) -> dict:
        folder = self.folder(name)
        try:
            checked = Plan.model_validate(plan)
        except ValidationError as e:
            raise Problem("Those changes couldn't be read. Reload the page and try again.") from e
        with self.connect() as conn:
            content = get_all_content(conn)
        try:
            with self.drawing:
                stem = maker.file_stem(content, checked.role)
                written, notes = maker.render_plan(content, checked, brand, layout, pages, folder, stem)
        except KeyError as e:
            raise Problem("This resume uses an entry that is now switched off in your pool. Take it off first.") from e
        (folder / "plan.json").write_text(checked.model_dump_json(indent=2) + "\n")
        maker.save_settings(folder, brand, layout, pages, notes=notes, files=[p.name for p in written])
        return self.resume(name)

    def sheet_count(self, pdf: Path) -> int:
        import pypdfium2

        with closing(pypdfium2.PdfDocument(pdf)) as document:
            return len(document)

    def sheet(self, name: str, number: int) -> bytes:
        """One page of the PDF as a picture, so every phone and browser shows it the same."""
        import pypdfium2

        pdf = self.pdf(self.folder(name))
        if pdf is None:
            raise Problem("There is no PDF for this resume.")
        with self.drawing, closing(pypdfium2.PdfDocument(pdf)) as document:
            if not 1 <= number <= len(document):
                raise Problem("There is no such page.")
            out = BytesIO()
            document[number - 1].render(scale=2).to_pil().save(out, "PNG")
        return out.getvalue()


def _choices(body: dict) -> tuple[str, str, int]:
    brand, layout, pages = body.get("brand") or DEFAULT, body.get("layout") or "brand", body.get("pages") or 1
    if brand not in presets() or layout not in maker.LAYOUTS or pages not in (1, 2, 3):
        raise Problem("Pick a look, a layout and a number of pages.")
    return brand, layout, pages


def _own_name(host: str) -> bool:
    """Only answer to this machine's own names, so no outside website can point its address here."""
    name = urlparse(f"//{host}").hostname or ""
    try:
        ipaddress.ip_address(name)
        return True
    except ValueError:
        return name == "localhost" or name.endswith(".local") or "." not in name


class Handler(BaseHTTPRequestHandler):
    server_version = "ResumeManager"
    sys_version = ""
    timeout = 60
    shop: Workshop
    passcode: str | None = None
    key = ""
    wrong: deque[float]

    def log_message(self, format: str, *args: Any) -> None:
        """Quiet: addresses here name employers and roles."""

    # ---- replies

    def _send(self, status: int, body: bytes, kind: str, **headers: str) -> None:
        self.send_response(status)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Content-Security-Policy", "default-src 'self'; frame-ancestors 'none'; form-action 'self'")
        headers.setdefault("Cache_Control", "no-store")
        for name, value in headers.items():
            self.send_header(name.replace("_", "-"), value)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def _json(self, data: Any, status: int = 200, **headers: str) -> None:
        self._send(status, json.dumps(data, ensure_ascii=False).encode(), "application/json", **headers)

    def _file(self, path: Path) -> None:
        self._send(200, path.read_bytes(), TYPES[path.suffix], Cache_Control="no-cache")

    # ---- who may come in

    def _token(self) -> str:
        return hmac.new(self.key.encode(), f"login:{self.passcode}".encode(), hashlib.sha256).hexdigest()

    def _allowed(self) -> bool:
        if self.passcode is None:
            return True
        cookie = SimpleCookie(self.headers.get("Cookie", "")).get("resume")
        return cookie is not None and hmac.compare_digest(cookie.value.encode(), self._token().encode())

    def _login(self, body: dict) -> None:
        now = time.monotonic()
        while self.wrong and now - self.wrong[0] > WRONG_WINDOW:
            self.wrong.popleft()
        if len(self.wrong) >= MAX_WRONG:
            return self._json({"error": "Too many wrong tries. Wait ten minutes."}, 429)
        given = str(body.get("passcode", "")).strip().lower()
        if self.passcode is not None and not hmac.compare_digest(given.encode(), self.passcode.encode()):
            self.wrong.append(now)
            return self._json({"error": "That isn't the passcode."}, 403)
        cookie = f"resume={self._token()}; Path=/; Max-Age=7776000; HttpOnly; SameSite=Strict"
        return self._json({"ok": True}, Set_Cookie=cookie)

    # ---- requests

    def do_GET(self) -> None:
        self._answer(self._get)

    do_HEAD = do_GET

    def do_POST(self) -> None:
        self._answer(self._post)

    def _answer(self, handle) -> None:
        url = urlparse(self.path)
        if not _own_name(self.headers.get("Host", "")):
            return self._json({"error": "Unknown address."}, 421)
        if url.path not in (*OPEN_TO_ALL, "/api/login") and not self._allowed():
            if url.path == "/":
                return self._send(303, b"", "text/plain", Location="/login")
            return self._json({"error": "Please sign in again.", "login": True}, 401)
        try:
            handle(url.path, {k: v[0] for k, v in parse_qs(url.query).items()})
        except (Problem, RenderError) as e:
            self._json({"error": str(e)}, 400)
        except BrokenPipeError:
            pass
        except Exception as e:
            self._json({"error": f"Something broke: {type(e).__name__}. Reload and try again."}, 500)
            raise
        return None

    def _get(self, path: str, query: dict[str, str]) -> None:
        shop = self.shop
        if path in ("/", "/login"):
            return self._file(STATIC / ("index.html" if path == "/" else "login.html"))
        for prefix, folder in (("/static/", STATIC), ("/fonts/", FONTS)):
            if path.startswith(prefix):
                found = (folder / path.removeprefix(prefix)).resolve()
                if found.is_relative_to(folder.resolve()) and found.is_file() and found.suffix in TYPES:
                    return self._file(found)
        if path == "/api/state":
            return self._json(shop.state())
        if path == "/api/task":
            task = shop.tasks.get(query.get("id", ""))
            return self._json(task or {"state": "failed", "error": "The server restarted. Please try again."})
        if path == "/api/resume":
            return self._json(shop.resume(query.get("id", "")))
        if path == "/api/sheet":
            number = query.get("page", "1")
            return self._send(200, shop.sheet(query.get("id", ""), int(number) if number.isdigit() else 0), "image/png")
        if path == "/api/pdf":
            pdf = shop.pdf(shop.folder(query.get("id", "")))
            if pdf:
                how = "inline" if "view" in query else "attachment"
                name = f"{how}; filename*=UTF-8''{quote(pdf.name)}"
                return self._send(200, pdf.read_bytes(), "application/pdf", Content_Disposition=name)
        return self._json({"error": "Not found."}, 404)

    def _post(self, path: str, _query: dict[str, str]) -> None:
        origin = self.headers.get("Origin")
        if origin and urlparse(origin).netloc != self.headers.get("Host"):
            return self._json({"error": "That came from another site."}, 403)
        if not self.headers.get("Content-Type", "").startswith("application/json"):
            return self._json({"error": "Expected JSON."}, 415)
        length = self.headers.get("Content-Length", "")
        if not length.isdigit() or int(length) > MAX_BODY:
            self.close_connection = True
            return self._json({"error": "That's too long."}, 413)
        try:
            body = json.loads(self.rfile.read(int(length)))
        except ValueError:
            body = None
        if not isinstance(body, dict):
            return self._json({"error": "That couldn't be read."}, 400)
        if path == "/api/login":
            return self._login(body)
        shop = self.shop
        if path == "/api/save":
            return self._json(shop.save(str(body.get("table")), body.get("id"), dict(body.get("fields") or {})))
        if path == "/api/make":
            questions = [q.strip() for q in str(body.get("questions") or "").splitlines() if q.strip()]
            posting = str(body.get("posting") or "").strip()
            args = (posting, questions, *_choices(body), bool(body.get("rewrite", True)))
            return self._json(shop.start("make", shop.make, *args))
        if path == "/api/resume":
            return self._json(shop.redraw(str(body.get("id")), body.get("plan") or {}, *_choices(body)))
        if path == "/api/notes":
            notes = str(body.get("notes") or "").strip()
            if not notes:
                raise Problem("Write or paste something first.")
            return self._json(shop.start("notes", shop.read_notes, notes))
        if path == "/api/found":
            return self._json(shop.add_found(body))
        return self._json({"error": "Not found."}, 404)


def build(db_path: Path, lan: bool = False, port: int = 8431) -> ThreadingHTTPServer:
    init_db(db_path)
    details: dict[str, Any] = {"shop": Workshop(db_path), "wrong": deque()}
    if lan:
        _, details["passcode"], details["key"] = access(db_path)
    handler = type("ResumeHandler", (Handler,), details)
    return ThreadingHTTPServer(("0.0.0.0" if lan else "127.0.0.1", port), handler)


def serve(db_path: Path, lan: bool, port: int) -> None:
    with build(db_path, lan, port) as server:
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            print("Stopped.")
