"""The web page: who may open it, what it saves, and one trip through it in a real browser."""

import http.client
import json
import threading
from pathlib import Path

import pytest
from local_first_common.testing import MockProvider
from playwright.sync_api import expect, sync_playwright

from resume_manager.db import get_connection, init_db
from resume_manager.db.queries import get_all_content, insert
from resume_manager.web.server import access, build

DEMO = json.loads((Path("resume_manager") / "demo.json").read_text())
PLAN = {
    "company": "Acme",
    "role": "Head of Data",
    "strategy": "Leads with scale.",
    "headline": "Engineering leader",
    "jobs": [{"job_id": 1, "bullets": [{"id": 101}, {"id": 103}]}],
    "matched": ["Leading teams"],
    "missing": ["Rust"],
}
FOUND = {"entries": [{"job_id": 1, "text": "Taught SQL to 12 people", "quote": "taught SQL to 12 people"}]}


@pytest.fixture
def db(tmp_path, monkeypatch):
    monkeypatch.setenv("RESUME_MANAGER_OUTPUT", str(tmp_path / "out"))
    monkeypatch.delenv("RESUME_MANAGER_BRAND", raising=False)
    path = tmp_path / "pool" / "t.db"
    init_db(path)
    conn = get_connection(path)
    insert(conn, "profile", **{k: v for k, v in DEMO["profile"].items() if v})
    for job in DEMO["jobs"]:
        bullets = job["bullets"]
        job_id = insert(conn, "jobs", **{k: v for k, v in job.items() if k not in ("id", "bullets")})
        for bullet in bullets:
            insert(conn, "bullets", job_id=job_id, content=bullet["content"])
            conn.execute("UPDATE bullets SET id = ? WHERE id = last_insert_rowid()", (bullet["id"],))
    insert(conn, "bullets", job_id=1, content="Won a prize", hidden=1, source="needs your yes: a note")
    insert(conn, "skills", name="Python", category="technical")
    conn.commit()
    conn.close()
    return path


@pytest.fixture
def model(monkeypatch):
    class ByShape(MockProvider):
        def complete(self, system, user, response_model=None, **_):
            self.calls.append((system, user))
            answer = {"Plan": PLAN, "Found": FOUND}.get(response_model.__name__, {})
            return response_model.model_validate(answer)

    provider = ByShape(response="")
    monkeypatch.setattr("resume_manager.generate.tailor.resolve_provider", lambda *a, **k: provider)
    monkeypatch.setattr("resume_manager.intake.collect.resolve_provider", lambda *a, **k: provider)
    return provider


@pytest.fixture
def serve(db):
    running = []

    def start(lan=False):
        server = build(db, lan, 0)
        running.append(server)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        return server.server_address[1]

    yield start
    for server in running:
        server.shutdown()
        server.server_close()


def ask(port, method, path, body=None, **headers):
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=20)
    headers = {k.replace("_", "-"): v for k, v in headers.items()}
    data = None
    if body is not None:
        data = body if isinstance(body, str) else json.dumps(body)
        headers.setdefault("Content-Type", "application/json")
    conn.request(method, path, data, headers)
    reply = conn.getresponse()
    raw = reply.read()
    conn.close()
    return reply.status, raw, reply.headers


def test_other_devices_need_the_passcode_for_everything(serve, db):
    port = serve(lan=True)
    assert ask(port, "GET", "/")[2]["Location"] == "/login"
    for path in ("/api/state", "/api/pdf?id=x", "/api/sheet?id=x", "/static/app.js"):
        status, raw, _ = ask(port, "GET", path)
        assert status == 401 and b"Alex" not in raw
    assert ask(port, "POST", "/api/save", {"table": "skills", "fields": {"name": "x"}})[0] == 401
    assert ask(port, "GET", "/api/state", Cookie="resume=guess")[0] == 401

    path, passcode, _ = access(db)
    assert path.stat().st_mode & 0o077 == 0
    status, _, headers = ask(port, "POST", "/api/login", {"passcode": passcode})
    assert status == 200 and "HttpOnly" in headers["Set-Cookie"] and "SameSite=Strict" in headers["Set-Cookie"]
    cookie = headers["Set-Cookie"].split(";")[0]
    assert b"Alex Rivera" in ask(port, "GET", "/api/state", Cookie=cookie)[1]


def test_guessing_the_passcode_is_slowed_down(serve, db):
    port = serve(lan=True)
    assert [ask(port, "POST", "/api/login", {"passcode": f"no{i}"})[0] for i in range(11)] == [403] * 10 + [429]
    assert ask(port, "POST", "/api/login", {"passcode": access(db)[1]})[0] == 429


def test_other_websites_cannot_reach_in(serve):
    port = serve()
    save = {"table": "skills", "fields": {"name": "x"}}
    assert ask(port, "GET", "/api/state", Host="evil.example.com")[0] == 421
    assert ask(port, "POST", "/api/save", save, Origin="https://evil.example.com")[0] == 403
    assert ask(port, "POST", "/api/save", json.dumps(save), Content_Type="text/plain")[0] == 415
    assert ask(port, "GET", "/api/state", Host="my-mac.local:8431")[0] == 200


@pytest.mark.parametrize("name", ["../pool", "..", "", "%2Fetc", "/etc"])
def test_only_resume_folders_can_be_read(serve, name):
    port = serve()
    assert ask(port, "GET", f"/api/pdf?id={name}")[0] == 400
    assert ask(port, "GET", f"/static/../server.py{name}")[0] == 404


@pytest.mark.parametrize(
    ("body", "words"),
    [
        ({"table": "resume_log", "fields": {}}, "can't be edited"),
        ({"table": "bullets", "fields": {"content": " ", "job_id": 1}}, "fill in"),
        ({"table": "jobs", "id": 1, "fields": {"start_date": "a while ago"}}, "Can't read a year"),
        ({"table": "jobs", "id": 99, "fields": {"location": "x"}}, "no longer there"),
        ({"table": "jobs", "id": 1, "fields": {"id = 5; --": "x"}}, "Unknown jobs field"),
    ],
)
def test_saving_says_what_is_wrong(serve, body, words):
    status, raw, _ = ask(serve(), "POST", "/api/save", body)
    assert status == 400 and words in json.loads(raw)["error"]


def test_a_failed_model_run_is_reported_and_the_next_can_start(serve, monkeypatch):
    def broken(*_a, **_k):
        raise RuntimeError("ANTHROPIC_API_KEY is required")

    monkeypatch.setattr("resume_manager.generate.tailor.resolve_provider", broken)
    port = serve()
    for _ in range(2):
        task = json.loads(ask(port, "POST", "/api/make", {"posting": "Lead"})[1])["task"]
        for _ in range(100):
            result = json.loads(ask(port, "GET", f"/api/task?id={task}")[1])
            if result["state"] != "working":
                break
            threading.Event().wait(0.05)
        assert result == {"kind": "make", "state": "failed", "error": "ANTHROPIC_API_KEY is required"}


def test_a_trip_through_the_page(serve, db, model):
    url, problems = f"http://127.0.0.1:{serve()}", []
    with sync_playwright() as p:
        browser = p.chromium.launch()
        page = browser.new_page()
        page.on("pageerror", lambda e: problems.append(str(e)))
        page.on("console", lambda m: problems.append(m.text) if m.type == "error" else None)

        page.goto(url)
        page.get_by_label("Job posting").fill("<b>Head of Data</b> at Acme")
        page.get_by_text("ledger").click()
        page.get_by_role("button", name="Make resume").click()
        expect(page.get_by_role("heading", name="Head of Data")).to_be_visible(timeout=30000)
        expect(page.get_by_text("Rust")).to_be_visible()

        line = page.get_by_label("Line on the resume").first
        line.fill("Grew the platform group a lot")
        page.get_by_role("button", name="Python").click()
        page.get_by_role("button", name="Update PDF").click()
        expect(page.get_by_text("PDF updated.")).to_be_visible(timeout=30000)
        with page.expect_download() as download:
            page.get_by_role("link", name="Download PDF").click()
        assert download.value.suggested_filename == "Alex Rivera - Head of Data.pdf"

        page.get_by_role("link", name="Finished").click()
        expect(page.locator(".resumes a")).to_have_count(1)

        page.get_by_role("link", name="My career").click()
        page.get_by_role("button", name="Use: Won a prize").click()
        expect(page.get_by_text("Are these true?")).to_have_count(0)
        page.get_by_placeholder("Since 2023").fill("I taught SQL to 12 people.")
        page.get_by_role("button", name="Find the accomplishments").click()
        page.get_by_role("button", name="Keep the ticked ones").click()
        expect(page.get_by_text("Added 1.")).to_be_visible()
        browser.close()

    assert problems == []
    (folder,) = (db.parent.parent / "out").iterdir()
    plan, settings = (json.loads((folder / f"{n}.json").read_text()) for n in ("plan", "settings"))
    assert plan["jobs"][0]["bullets"][0]["text"] == "Grew the platform group a lot"
    assert len(plan["tool_ids"]) == 1 and settings["brand"] == "ledger"
    assert "alex.rivera@example.com" not in str(model.calls)
    conn = get_connection(db)
    lines = [b["content"] for b in get_all_content(conn)["jobs"][0]["bullets"]]
    conn.close()
    assert "Won a prize" in lines and "Taught SQL to 12 people" in lines
