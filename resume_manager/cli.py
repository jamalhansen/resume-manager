import json
import os
import re
import sys
from datetime import date
from enum import Enum
from pathlib import Path
from typing import Annotated

import typer
from dotenv import load_dotenv
from local_first_common.tracking import register_tool

from .db import get_connection, get_db_path, init_db

_TOOL = register_tool("resume-manager")

app = typer.Typer(help="One career database, a tailored and branded resume for every role.", add_completion=False)


class Template(str, Enum):
    brand = "brand"
    executive = "executive"
    compact = "compact"
    all = "all"


class ListTable(str, Enum):
    jobs = "jobs"
    bullets = "bullets"
    skills = "skills"
    education = "education"
    extras = "extras"
    logs = "logs"


class EditTable(str, Enum):
    job = "job"
    bullet = "bullet"
    skill = "skill"
    profile = "profile"


TemplateOption = Annotated[Template, typer.Option("--template", "-t", help="Page design, or 'all' for one of each")]
PagesOption = Annotated[int, typer.Option("--pages", min=1, max=3, help="Most pages it may take")]
BrandOption = Annotated[str | None, typer.Option("--brand", "-b", help="A brand from 'brands', or your own brand file")]


def _fail(message: str) -> typer.Exit:
    typer.echo(f"Error: {message}", err=True)
    return typer.Exit(1)


@app.callback(invoke_without_command=True)
def _root(
    ctx: typer.Context,
    db: Annotated[str | None, typer.Option("--db", help="Path to SQLite database")] = None,
    verbose: Annotated[bool, typer.Option("--verbose", "-v", help="Verbose output")] = False,
) -> None:
    """One career database, a tailored and branded resume for every role."""
    load_dotenv()
    ctx.obj = {"db_path": get_db_path(db), "verbose": verbose}
    if ctx.invoked_subcommand is None:
        typer.echo(ctx.get_help())


def _connect(ctx: typer.Context):
    db_path = ctx.obj["db_path"]
    if not db_path.exists():
        raise _fail(f"no database at {db_path}. Run 'init' first.")
    init_db(db_path)  # adds columns that are newer than the database
    return get_connection(db_path)


@app.command("init")
def init_cmd(ctx: typer.Context) -> None:
    """Create the career database"""
    init_db(ctx.obj["db_path"])
    print(f"Database initialized at {ctx.obj['db_path']}")


@app.command("status")
def status_cmd(ctx: typer.Context) -> None:
    """Count what's in the database"""
    conn = _connect(ctx)
    print(f"Database: {ctx.obj['db_path']}")
    for table in ["profile", "jobs", "bullets", "skills", "education", "volunteer", "extras", "resume_log"]:
        count = conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
        print(f"  {table.capitalize()}: {count} records")
    conn.close()


@app.command("import")
def import__cmd(
    ctx: typer.Context,
    ecv: Annotated[
        list[Path] | None, typer.Option("--ecv", help="Enhancv PDF, or a folder of them. Repeat for more.")
    ] = None,
    linkedin: Annotated[Path | None, typer.Option("--linkedin", help="LinkedIn data export zip")] = None,
    career: Annotated[Path | None, typer.Option("--yaml", help="Career file made by 'export'")] = None,
) -> None:
    """Add to the database from old resumes, LinkedIn or a career file. Duplicates are merged."""
    conn = _connect(ctx)
    if not (ecv or linkedin or career):
        raise _fail("nothing to import. Use --ecv, --linkedin or --yaml.")
    try:
        if ecv:
            from .intake.enhancv import created, import_enhancv

            files = [f for path in ecv for f in (sorted(path.rglob("*.pdf")) if path.is_dir() else [path])]
            for pdf in sorted(files, key=created, reverse=True):  # newest first: its details win
                counts = import_enhancv(pdf, conn)
                print(f"Imported {pdf}: {_summary(counts)}")
        if linkedin:
            from .intake.linkedin import import_linkedin

            print(f"Imported {linkedin}: {_summary(import_linkedin(linkedin, conn))}")
        if career:
            from .intake.career_file import import_yaml

            done = import_yaml(career, conn)
            print(f"Imported {career}: {done['added']} added, {done['updated']} updated")
    except (ValueError, OSError) as e:
        raise _fail(str(e)) from e
    finally:
        conn.close()


def _summary(counts) -> str:
    return ", ".join(f"{n} {what}" for what, n in counts.items()) or "nothing new"


@app.command("export")
def export_cmd(
    ctx: typer.Context,
    path: Annotated[Path, typer.Argument(help="Where to write the career file")] = Path("career.yaml"),
    force: Annotated[bool, typer.Option("--force", help="Replace the file if it exists")] = False,
) -> None:
    """Write the whole career to one editable file; 'import --yaml' reads it back"""
    from .intake.career_file import export_yaml

    conn = _connect(ctx)
    if path.exists() and not force:
        raise _fail(f"{path} exists. Use --force to replace it.")
    export_yaml(conn, path)
    print(f"Career written to {path}")
    conn.close()


@app.command("add")
def add_cmd(
    ctx: typer.Context,
    text: Annotated[str, typer.Argument(help="One accomplishment, or the title of a talk, post, project or award")],
    job: Annotated[str | None, typer.Option("--job", "-j", help="Job id, or part of its company or title")] = None,
    kind: Annotated[str | None, typer.Option("--kind", "-k", help="talk, writing, project or award")] = None,
    venue: Annotated[str | None, typer.Option("--venue", help="Where it was given, published or used")] = None,
    year: Annotated[str | None, typer.Option("--year")] = None,
    detail: Annotated[str | None, typer.Option("--detail", help="One line about it")] = None,
    url: Annotated[str | None, typer.Option("--url")] = None,
    tag: Annotated[list[str] | None, typer.Option("--tag", help="Topic, for searching. Repeat for more.")] = None,
    strength: Annotated[int, typer.Option("--strength", min=1, max=5, help="5 is your best material")] = 3,
) -> None:
    """Put one thing in the pool while you remember it"""
    from .db.queries import insert, rows

    conn = _connect(ctx)
    if bool(job) == bool(kind):
        raise _fail("say where it belongs: --job for work in a job, or --kind for a talk, writing, project or award.")
    source = f"added by hand {date.today():%Y-%m-%d}"  # noqa: DTZ011 - the local calendar date is the intent
    try:
        if kind:
            fields = {"detail": detail, "venue": venue, "year": year, "url": url, "tags": tag}
            new_id = insert(conn, "extras", kind=kind, title=text, source=source, **fields)
            print(f"Added {kind} [{new_id}] {text}")
        else:
            jobs = rows(conn, "jobs", "ORDER BY start_date DESC")
            look = job.lower()
            found = [j for j in jobs if str(j["id"]) == job] or [
                j for j in jobs if look in f"{j['company']} {j['role']}".lower()
            ]
            if len(found) != 1:
                options = "\n".join(f"  [{j['id']}] {j['role']}, {j['company']}" for j in found or jobs)
                raise _fail(f"{'several jobs match' if found else 'no job matches'} {job!r}. Use an id:\n{options}")
            new_id = insert(
                conn, "bullets", job_id=found[0]["id"], content=text, tags=tag, strength=strength, source=source
            )
            print(f"Added [{new_id}] to {found[0]['role']}, {found[0]['company']}")
    except ValueError as e:
        raise _fail(str(e)) from e
    finally:
        conn.close()


@app.command("pool")
def pool_cmd(
    ctx: typer.Context,
    search: Annotated[str | None, typer.Argument(help="Only entries with this word in the text, tags or job")] = None,
    sources: Annotated[bool, typer.Option("--sources", help="Show where each entry came from")] = False,
) -> None:
    """Browse or search everything a resume can draw from"""
    from .db.queries import get_all_content

    conn = _connect(ctx)
    content = get_all_content(conn, include_hidden=True)
    conn.close()
    want, shown = (search or "").lower(), 0

    def section(title: str, entries: list[tuple[dict, str]]) -> None:
        nonlocal shown
        lines = []
        for record, text in entries:
            if want not in f"{title} {text} {' '.join(record.get('tags') or [])}".lower():
                continue
            tags = f"  #{' #'.join(record['tags'])}" if record.get("tags") else ""
            hidden = "  (hidden)" if record.get("hidden") else ""
            lines.append(f"  [{record['id']}] {text}{tags}{hidden}")
            if sources and record.get("source"):
                lines.append(f"        from {record['source']}")
            shown += 1
        if lines:
            print("\n".join([title, *lines, ""]))

    for job in content["jobs"]:
        titles = " / ".join([job["role"], *job["alt_roles"]])
        years = f"{job['start_date']} to {job['end_date'] or 'present'}"
        section(f"{titles}, {job['company']} ({years})", [(b, b["content"]) for b in job["bullets"]])
    named = lambda *parts: ", ".join(p for p in parts if p)
    section(
        "Talks, writing, projects and awards",
        [(x, f"{x['kind']}: {named(x['title'], x['venue'], x['year'])}") for x in content["extras"]],
    )
    section("Strengths", [(s, f"{s['name']}: {s['description'] or ''}") for s in content["skills"]])
    section(
        "Education and certifications",
        [(e, named(e["degree"], e["field"], e["institution"])) for e in content["education"]],
    )
    section("Community", [(v, named(v["role"], v["organization"])) for v in content["volunteer"]])
    print(f"{shown} {'entry' if shown == 1 else 'entries'}")


@app.command("collect")
def collect_cmd(
    ctx: typer.Context,
    notes: Annotated[str, typer.Argument(help="Text file of notes or a voice transcript, or - to paste it")],
    output: Annotated[Path, typer.Option("--output", "-o", help="Where to write the proposal")] = Path(
        "additions.yaml"
    ),
    provider: Annotated[str, typer.Option("--provider", "-p", help="LLM provider")] = "anthropic",
    model: Annotated[str | None, typer.Option("--model", "-m", help="LLM model")] = None,
) -> None:
    """Pull accomplishments out of loose notes, into a file you review before importing"""
    from .db.queries import get_all_content
    from .intake.collect import collect, write_proposal

    if notes != "-" and not Path(notes).is_file():
        raise _fail(f"notes not found: {notes}")
    if output.exists():
        raise _fail(f"{output} exists. Import or move it first, or choose another with --output.")
    text = sys.stdin.read() if notes == "-" else Path(notes).read_text()
    if not text.strip():
        raise _fail("the notes are empty")
    conn = _connect(ctx)
    content = get_all_content(conn, include_hidden=True)
    conn.close()
    print("Reading your notes...")
    try:
        data, left_out, questions = collect(text, content, provider_name=provider, model=model)
    except (RuntimeError, ValueError) as e:
        raise _fail(f"collecting failed: {e}") from e
    write_proposal(data, "pasted notes" if notes == "-" else Path(notes).name, output)
    count = sum(len(j["bullets"]) for j in data.get("jobs", [])) + len(data.get("extras", []))
    print(
        f"{count} proposed {'entry' if count == 1 else 'entries'} in {output}. Review it, then: resume-manager import --yaml {output}"
    )
    for line in left_out:
        print(f"  Left out: {line}")
    if questions:
        print("\n".join(["Worth answering, to make these stronger:", *(f"  - {q}" for q in questions)]))


@app.command("brands")
def brands_cmd() -> None:
    """List the ready-made looks. See them all with: demo --brand all"""
    from .brand import presets

    for name, description in presets().items():
        print(f"{name:<12}{description}")


@app.command("gaps")
def gaps_cmd(ctx: typer.Context) -> None:
    """Show what's missing from the record, and claims worth checking"""
    from .db.queries import get_all_content
    from .generate.gaps import find_gaps

    conn = _connect(ctx)
    found = find_gaps(get_all_content(conn))
    print("\n".join(f"- {line}" for line in found) if found else "No gaps found.")
    conn.close()


def _render_all(template: Template, content: dict, plan, brand: str | None, pages: int, folder: Path, stem: str):
    from .brand import load_brand
    from .render.renderer import RenderError, render
    from .render.view import build_view

    names = [t.value for t in Template if t is not Template.all] if template is Template.all else [template.value]
    notes, written = [], []
    try:
        look = load_brand(brand)
        for name in names:
            path = folder / (f"{stem} ({name}).pdf" if len(names) > 1 else f"{stem}.pdf")
            found = render(name, build_view(content, plan), look, path, pages)
            notes += [f"{name}: {n}" if len(names) > 1 else n for n in found]
            written.append(path)
            print(f"Wrote {path}")
    except (RenderError, ValueError, OSError) as e:
        raise _fail(str(e)) from e
    for note in notes:
        print(f"  {note}")
    return written, notes


@app.command("demo")
def demo_cmd(
    template: TemplateOption = Template.brand,
    output: Annotated[Path, typer.Option("--output", "-o", help="Folder to write to")] = Path("output"),
    pages: PagesOption = 1,
    brand: BrandOption = None,
) -> None:
    """Render an invented person's resume, to see the designs"""
    from .brand import presets
    from .generate.tailor import untailored

    content = json.loads((Path(__file__).parent / "demo.json").read_text())
    output.mkdir(parents=True, exist_ok=True)
    for look in presets() if brand == "all" else [brand]:
        stem = f"Demo resume, {look}" if brand == "all" else "Demo resume"
        _render_all(template, content, untailored(content), look, pages, output, stem)


def _slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")[:50]


def _file_stem(content: dict, role: str) -> str:
    return re.sub(r"[/\\:*?\"<>|]+", " ", f"{content['profile'].get('name') or 'Resume'} - {role or 'Resume'}")[:90]


def _new_folder(base: Path | None, label: str) -> Path:
    base = base or Path(os.getenv("RESUME_MANAGER_OUTPUT", "~/Documents/resume/tailored")).expanduser()
    name = f"{date.today():%Y-%m-%d}-{label or 'resume'}"  # noqa: DTZ011 - the local calendar date is the intent
    folder, n = base / name, 2
    while folder.exists():
        folder, n = base / f"{name}-{n}", n + 1
    folder.mkdir(parents=True)
    return folder


@app.command("generate", context_settings={"allow_extra_args": True})
def generate_cmd(
    ctx: typer.Context,
    jd_file: Annotated[
        str | None, typer.Argument(help="Job posting text file, or - to paste it. Leave out for a general resume.")
    ] = None,
    template: TemplateOption = Template.brand,
    title: Annotated[str | None, typer.Option("--title", help="Your own line under the name")] = None,
    target_questions: Annotated[
        list[str] | None,
        typer.Option("--target-questions", help="Interview questions you want to be asked (one or more values)"),
    ] = None,
    pages: PagesOption = 1,
    rewrite: Annotated[bool, typer.Option("--rewrite/--no-rewrite", help="Allow light rewording")] = True,
    brand: BrandOption = None,
    output: Annotated[Path | None, typer.Option("--output", "-o", help="Folder to put the results folder in")] = None,
    provider: Annotated[str, typer.Option("--provider", "-p", help="LLM provider")] = "anthropic",
    model: Annotated[str | None, typer.Option("--model", "-m", help="LLM model")] = None,
    dry_run: Annotated[bool, typer.Option("--dry-run", "-n", help="Print the plan, write nothing")] = False,
) -> None:
    """Make a resume for one job posting, with a review sheet of every change"""
    # `--target-questions "q1" "q2"` (several values after one flag) keeps working:
    # values after the first land in ctx.args.
    if ctx.args:
        if not target_questions:
            typer.echo(f"Error: unexpected arguments: {' '.join(ctx.args)}", err=True)
            raise typer.Exit(2)
        target_questions = [*target_questions, *ctx.args]
    from .db.queries import get_all_content, log_resume_generation
    from .generate.review import review_markdown
    from .generate.tailor import Tailored, tailor, untailored

    conn = _connect(ctx)
    posting = ""
    if jd_file:
        if jd_file != "-" and not Path(jd_file).is_file():
            raise _fail(f"job posting not found: {jd_file}")
        posting = (sys.stdin.read() if jd_file == "-" else Path(jd_file).read_text()).strip()
        if not posting:
            raise _fail("the job posting is empty")
    content = get_all_content(conn)
    if not content["profile"] or not content["jobs"]:
        raise _fail("the database has no career in it yet. Use 'import' first.")

    from .brand import load_brand

    try:
        load_brand(brand)  # a typo in --brand should be caught before paying for a model call
    except ValueError as e:
        raise _fail(str(e)) from e
    if posting:
        print("Choosing and checking what goes on the resume...")
        try:
            tailored = tailor(posting, content, target_questions, pages, rewrite, provider, model)
        except (RuntimeError, ValueError) as e:
            raise _fail(f"tailoring failed: {e}") from e
    else:
        tailored = Tailored(plan=untailored(content))
    plan = tailored.plan
    if title:
        plan.headline = title
    if not plan.headline:
        plan.headline = content["profile"].get("headline") or ""
    if not plan.summary:
        plan.summary = content["profile"].get("summary") or ""

    if dry_run:
        print(review_markdown(tailored, content, []))
        conn.close()
        return

    folder = _new_folder(output, _slug(f"{plan.company} {plan.role}"))
    (folder / "plan.json").write_text(
        plan.model_dump_json(indent=2) + "\n"
    )  # before the PDF, so a failure loses nothing
    if posting:
        (folder / "posting.txt").write_text(posting + "\n")
    stem = _file_stem(content, plan.role if posting else "")
    written, notes = _render_all(template, content, plan, brand, pages, folder, stem)
    (folder / "review.md").write_text(review_markdown(tailored, content, notes))
    print(f"Wrote {folder / 'review.md'}")
    if tailored.rejected:
        print(f"{len(tailored.rejected)} rewording(s) said more than your record does, so your own words were kept.")
    if not tailored.checked_by_model:
        print("The second check failed to run, so no rewording was used. Try again for a tailored version.")

    import hashlib

    log_resume_generation(
        conn,
        job_title=plan.role,
        company=plan.company,
        template=template.value,
        jd_hash=hashlib.sha256(posting.encode()).hexdigest(),
        output_path=str(written[0]),
        config_json=plan.model_dump_json(),
    )
    conn.close()


@app.command("render")
def render_cmd(
    ctx: typer.Context,
    plan_file: Annotated[Path, typer.Argument(help="plan.json from a generated resume, edited or not")],
    template: TemplateOption = Template.brand,
    pages: PagesOption = 1,
    brand: BrandOption = None,
) -> None:
    """Rebuild the PDF from an edited plan, or in another design. No model is used."""
    from pydantic import ValidationError

    from .db.queries import get_all_content
    from .generate.tailor import Plan

    conn = _connect(ctx)
    try:
        plan = Plan.model_validate_json(plan_file.read_text())
        _render_all(
            template,
            content := get_all_content(conn),
            plan,
            brand,
            pages,
            plan_file.parent,
            _file_stem(content, "" if plan.role == "General" else plan.role),
        )
    except (ValidationError, OSError) as e:
        raise _fail(f"can't read {plan_file}: {e}") from e
    except KeyError as e:
        raise _fail(f"the plan uses record {e}, which is no longer in the database (or is hidden)") from e
    finally:
        conn.close()


@app.command("list")
def list_cmd(
    ctx: typer.Context,
    table: Annotated[ListTable, typer.Argument(help="Table to list")],
    job_id: Annotated[int | None, typer.Option("--job-id", help="Filter bullets by job ID")] = None,
) -> None:
    """List database contents"""
    conn = _connect(ctx)
    cursor = conn.cursor()

    if table.value == "jobs":
        cursor.execute("SELECT id, company, role, start_date FROM jobs ORDER BY start_date DESC")
        for row in cursor.fetchall():
            print(f"[{row[0]}] {row[1]} - {row[2]} ({row[3]})")

    elif table.value == "bullets":
        if job_id:
            cursor.execute("SELECT id, content FROM bullets WHERE job_id = ?", (job_id,))
        else:
            cursor.execute("SELECT id, job_id, content FROM bullets")
        for row in cursor.fetchall():
            if job_id:
                print(f"[{row[0]}] {row[1]}")
            else:
                print(f"[{row[0]}] (Job {row[1]}) {row[2]}")

    elif table.value == "skills":
        cursor.execute("SELECT id, name, category FROM skills")
        for row in cursor.fetchall():
            print(f"[{row[0]}] {row[1]} ({row[2]})")

    elif table.value == "education":
        cursor.execute("SELECT id, institution, degree, year FROM education")
        for row in cursor.fetchall():
            print(f"[{row[0]}] {row[1]} - {row[2]} ({row[3]})")

    elif table.value == "extras":
        cursor.execute("SELECT id, kind, title, year FROM extras")
        for row in cursor.fetchall():
            print(f"[{row[0]}] {row[1]}: {row[2]} ({row[3]})")

    elif table.value == "logs":
        cursor.execute("SELECT id, created_at, job_title, company FROM resume_log ORDER BY created_at DESC")
        for row in cursor.fetchall():
            print(f"[{row[0]}] {row[1]} - {row[2]} ({row[3]})")

    conn.close()


@app.command("edit")
def edit_cmd(
    ctx: typer.Context,
    kind: Annotated[EditTable, typer.Argument(help="Table to edit")],
    record_id: Annotated[int | None, typer.Argument(help="ID of the record to edit")] = None,
) -> None:
    """Edit a specific record"""
    import subprocess
    import tempfile

    import yaml

    conn = _connect(ctx)
    cursor = conn.cursor()

    table_map = {"job": "jobs", "bullet": "bullets", "skill": "skills", "profile": "profile"}
    table = table_map[kind.value]

    if kind.value == "profile":
        cursor.execute(f"SELECT * FROM {table} LIMIT 1")
    else:
        if not record_id:
            print(f"Error: ID required to edit {kind.value}")
            raise typer.Exit()
        cursor.execute(f"SELECT * FROM {table} WHERE id = ?", (record_id,))

    row = cursor.fetchone()
    if not row:
        print(f"No record found in {table}")
        raise typer.Exit()

    columns = [d[0] for d in cursor.description]
    data = dict(zip(columns, row))

    # Open in editor
    with tempfile.NamedTemporaryFile(suffix=".yaml", mode="w+", delete=False) as tf:
        yaml.dump(data, tf, default_flow_style=False)
        temp_path = tf.name

    editor = os.getenv("EDITOR", "vi")
    subprocess.run(
        [editor, temp_path], check=False
    )  # a nonzero editor exit (e.g. user aborted) shouldn't crash the CLI

    # Read back
    with open(temp_path) as f:
        updated_data = yaml.safe_load(f)

    if updated_data == data:
        print("No changes made.")
        os.unlink(temp_path)
        raise typer.Exit()

    # Update
    update_cols = [c for c in columns if c != "id"]
    set_clause = ", ".join([f"{c} = ?" for c in update_cols])
    values = [updated_data.get(c) for c in update_cols]

    if kind.value == "profile":
        cursor.execute(f"UPDATE {table} SET {set_clause} WHERE id = ?", values + [data["id"]])
    else:
        cursor.execute(f"UPDATE {table} SET {set_clause} WHERE id = ?", values + [record_id])

    conn.commit()
    print(f"Updated {kind.value} record.")
    os.unlink(temp_path)
    conn.close()


if __name__ == "__main__":
    app()
