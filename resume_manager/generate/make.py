"""Make a resume folder: PDF, plan, review sheet, posting and settings. Used by the command line and the web page."""

import hashlib
import json
import os
import re
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

from ..brand import load_brand
from ..db.queries import log_resume_generation
from ..render.renderer import render
from ..render.view import build_view
from .review import review_markdown
from .tailor import Plan, Tailored, tailor, untailored

LAYOUTS = ("brand", "executive", "compact")


@dataclass
class Made:
    folder: Path
    tailored: Tailored
    written: list[Path] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)


def output_base() -> Path:
    """Beside the database. Not ~/Documents: macOS blocks background services there."""
    return Path(os.getenv("RESUME_MANAGER_OUTPUT", "~/.local/share/resume-manager/resumes")).expanduser()


def file_stem(content: dict, role: str) -> str:
    role = "" if role == "General" else role
    return re.sub(r"[/\\:*?\"<>|]+", " ", f"{content['profile'].get('name') or 'Resume'} - {role or 'Resume'}")[:90]


def new_folder(base: Path | None, label: str) -> Path:
    base = base or output_base()
    slug = re.sub(r"[^a-z0-9]+", "-", label.lower()).strip("-")[:50]
    name = f"{date.today():%Y-%m-%d}-{slug or 'resume'}"  # noqa: DTZ011 - the local calendar date is the intent
    folder, n = base / name, 2
    while folder.exists():
        folder, n = base / f"{name}-{n}", n + 1
    folder.mkdir(parents=True)
    return folder


def render_plan(
    content: dict,
    plan: Plan,
    brand: str | None,
    layout: str,
    pages: int,
    folder: Path,
    stem: str,
    say: Callable[[str], None] = lambda _: None,
) -> tuple[list[Path], list[str]]:
    """Write one PDF, or one for each layout when layout is 'all'."""
    names = LAYOUTS if layout == "all" else (layout,)
    look, notes, written = load_brand(brand), [], []
    for name in names:
        path = folder / (f"{stem} ({name}).pdf" if len(names) > 1 else f"{stem}.pdf")
        found = render(name, build_view(content, plan), look, path, pages)
        notes += [f"{name}: {n}" if len(names) > 1 else n for n in found]
        written.append(path)
        say(f"Wrote {path}")
    return written, notes


def choose(
    content: dict,
    posting: str = "",
    questions: list[str] | None = None,
    pages: int = 1,
    rewrite: bool = True,
    provider: str = "anthropic",
    model: str | None = None,
    title: str | None = None,
) -> Tailored:
    """Decide what goes on the resume. Without a posting no model is used."""
    if posting:
        tailored = tailor(posting, content, questions, pages, rewrite, provider, model)
    else:
        tailored = Tailored(plan=untailored(content))
    plan = tailored.plan
    plan.headline = title or plan.headline or content["profile"].get("headline") or ""
    plan.summary = plan.summary or content["profile"].get("summary") or ""
    return tailored


def make(
    conn,
    content: dict,
    tailored: Tailored,
    posting: str = "",
    brand: str | None = None,
    layout: str = "brand",
    pages: int = 1,
    output: Path | None = None,
    say: Callable[[str], None] = lambda _: None,
) -> Made:
    plan = tailored.plan
    made = Made(new_folder(output, f"{plan.company} {plan.role}"), tailored)
    # the plan is written before the PDF, so a failure loses nothing
    (made.folder / "plan.json").write_text(plan.model_dump_json(indent=2) + "\n")
    if posting:
        (made.folder / "posting.txt").write_text(posting + "\n")
    save_settings(made.folder, brand, layout, pages, rejected=tailored.rejected, checked=tailored.checked_by_model)
    stem = file_stem(content, plan.role if posting else "")
    made.written, made.notes = render_plan(content, plan, brand, layout, pages, made.folder, stem, say)
    save_settings(made.folder, brand, layout, pages, notes=made.notes, files=[p.name for p in made.written])
    (made.folder / "review.md").write_text(review_markdown(tailored, content, made.notes))
    say(f"Wrote {made.folder / 'review.md'}")
    log_resume_generation(
        conn,
        job_title=plan.role,
        company=plan.company,
        template=layout,
        jd_hash=hashlib.sha256(posting.encode()).hexdigest(),
        output_path=str(made.written[0]),
        config_json=plan.model_dump_json(),
    )
    return made


def read_settings(folder: Path) -> dict:
    path = folder / "settings.json"
    return json.loads(path.read_text()) if path.exists() else {}


def save_settings(folder: Path, brand: str | None, layout: str, pages: int, **more) -> None:
    settings = {**read_settings(folder), "brand": brand, "layout": layout, "pages": pages, **more}
    (folder / "settings.json").write_text(json.dumps(settings, indent=2, ensure_ascii=False) + "\n")
