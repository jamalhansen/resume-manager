import json
from pathlib import Path

import pytest
from local_first_common.testing import MockProvider
from typer.testing import CliRunner

from resume_manager.cli import app

runner = CliRunner()


def main_with(args):
    result = runner.invoke(app, args)
    assert result.exit_code == 0, result.output
    print(result.output, end="")


def test_cli_init(tmp_path, monkeypatch):
    db_path = tmp_path / "test.db"
    monkeypatch.setenv("RESUME_MANAGER_DB", str(db_path))

    main_with(["init"])

    assert db_path.exists()


def test_cli_import_ecv(tmp_path, monkeypatch):
    db_path = tmp_path / "test.db"
    monkeypatch.setenv("RESUME_MANAGER_DB", str(db_path))

    # Init first
    main_with(["init"])

    ecv_path = Path("tests/fixtures/sample_ecv.pdf")
    main_with(["import", "--ecv", str(ecv_path)])

    # Check if data was imported
    from resume_manager.db import get_connection

    conn = get_connection(db_path)
    cursor = conn.cursor()
    cursor.execute("SELECT name FROM profile")
    assert cursor.fetchone()[0] == "Jane Doe"
    conn.close()


def test_cli_status(tmp_path, monkeypatch, capsys):
    db_path = tmp_path / "test.db"
    monkeypatch.setenv("RESUME_MANAGER_DB", str(db_path))

    main_with(["init"])

    main_with(["status"])

    captured = capsys.readouterr()
    assert "Database:" in captured.out
    assert "Profile: 0 records" in captured.out


@pytest.fixture
def pool(tmp_path, monkeypatch):
    """A database holding the invented sample person, and somewhere safe for the output."""
    monkeypatch.setenv("RESUME_MANAGER_DB", str(tmp_path / "test.db"))
    monkeypatch.setenv("RESUME_MANAGER_OUTPUT", str(tmp_path / "out"))
    monkeypatch.delenv("RESUME_MANAGER_BRAND", raising=False)
    main_with(["init"])
    main_with(["import", "--ecv", "tests/fixtures/sample_ecv.pdf"])
    return tmp_path


def _answer_with(monkeypatch, *responses):
    queue = [json.dumps(r) for r in responses]

    class Queue(MockProvider):
        def complete(self, system, user, response_model=None, **_):
            self.calls.append((system, user))
            return response_model.model_validate_json(queue.pop(0))

    provider = Queue(response="")
    monkeypatch.setattr("resume_manager.generate.tailor.resolve_provider", lambda *a, **k: provider)
    monkeypatch.setattr("resume_manager.intake.collect.resolve_provider", lambda *a, **k: provider)
    return provider


PLAN = {
    "company": "Acme",
    "role": "Lead",
    "strategy": "Selected best items",
    "jobs": [{"job_id": 1, "bullets": [{"id": 2}]}],
    "questions": [{"question": "Why us?", "answer_from": "Tech Corp"}],
}


def test_generate_writes_pdf_plan_posting_and_review(pool, monkeypatch):
    provider = _answer_with(monkeypatch, PLAN)
    (pool / "jd.txt").write_text("Lead at Acme")
    main_with(["generate", str(pool / "jd.txt"), "--brand", "ledger", "--target-questions", "Why us?", "Biggest win?"])
    (folder,) = (pool / "out").iterdir()
    assert "acme" in folder.name
    assert {f.suffix for f in folder.iterdir()} == {".pdf", ".json", ".txt", ".md"}
    assert "Selected best items" in (folder / "review.md").read_text()
    assert "Why us?" in provider.calls[0][1] and "Biggest win?" in provider.calls[0][1]

    (pdf,) = folder.glob("*.pdf")
    pdf.unlink()
    main_with(["render", str(folder / "plan.json")])
    assert list(folder.glob("*.pdf"))


def test_generate_dry_run_writes_nothing(pool, monkeypatch):
    _answer_with(monkeypatch, PLAN)
    (pool / "jd.txt").write_text("Lead at Acme")
    main_with(["generate", str(pool / "jd.txt"), "--dry-run"])
    assert not (pool / "out").exists()


def test_mistyped_brand_is_caught_before_the_model_is_called(pool, monkeypatch):
    provider = _answer_with(monkeypatch, PLAN)
    (pool / "jd.txt").write_text("Lead at Acme")
    result = runner.invoke(app, ["generate", str(pool / "jd.txt"), "--brand", "legder"])
    assert result.exit_code == 1
    assert "ledger" in result.output
    assert provider.calls == []


def test_add_then_find_in_the_pool(pool):
    main_with(["add", "Cut close time by 3 days", "--job", "tech corp", "--tag", "finance"])
    main_with(["add", "Boring Kafka", "--kind", "talk", "--venue", "Data Day", "--year", "2024"])
    found = runner.invoke(app, ["pool", "finance", "--sources"]).output
    assert "Cut close time by 3 days" in found and "added by hand" in found and "Boring Kafka" not in found
    assert "talk: Boring Kafka, Data Day, 2024" in runner.invoke(app, ["pool", "kafka"]).output


@pytest.mark.parametrize(
    "args", [["x"], ["x", "--job", "nobody"], ["x", "--kind", "poem"], ["x", "--job", "1", "--kind", "talk"]]
)
def test_add_says_what_is_wrong(pool, args):
    result = runner.invoke(app, ["add", *args])
    assert result.exit_code == 1
    assert result.output.startswith("Error")


def test_collect_proposes_but_does_not_import(pool, monkeypatch):
    notes = "At Tech Corp I taught SQL to 12 people. Then in 2024 I joined NewCo as a director and hired 4 analysts."
    entry = lambda text, quote, **k: {"text": text, "quote": quote, **k}
    found = {
        "new_jobs": [{"key": "newco", "company": "NewCo", "role": "Director", "start_date": "2024"}],
        "entries": [
            entry("Taught SQL to 12 people", "taught SQL to 12 people", job_id=1),
            entry("Hired 4 analysts", "hired 4 analysts", new_job="newco"),
            entry("Hired 40 analysts", "hired 4 analysts", new_job="newco"),
            entry("Won an award", "I won an award", kind="award"),
            entry("Improved performance by 30%", "taught SQL to 12 people", job_id=1),
        ],
        "questions": ["What came of it?"],
    }
    provider = _answer_with(monkeypatch, found)
    (pool / "notes.txt").write_text(notes)
    out = pool / "additions.yaml"
    before = runner.invoke(app, ["pool"]).output
    result = runner.invoke(app, ["collect", str(pool / "notes.txt"), "-o", str(out)])
    assert result.exit_code == 0, result.output
    assert "2 proposed entries" in result.output
    assert result.output.count("Left out") == 3
    assert "jane@example.com" not in str(provider.calls)
    assert runner.invoke(app, ["pool"]).output == before
    main_with(["import", "--yaml", str(out)])
    after = runner.invoke(app, ["pool", "--sources"]).output
    assert "Hired 4 analysts" in after and 'notes: "taught SQL to 12 people"' in after


def test_stray_arguments_are_a_usage_error(tmp_path, monkeypatch):
    monkeypatch.setenv("RESUME_MANAGER_DB", str(tmp_path / "test.db"))
    result = runner.invoke(app, ["generate", "jd.txt", "extra", "--dry-run"])
    assert result.exit_code == 2
