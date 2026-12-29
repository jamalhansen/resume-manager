"""Turn loose notes or a voice transcript into proposed pool entries, for the person to review first."""

import json
import re
from pathlib import Path

import yaml
from local_first_common.cli import resolve_provider
from local_first_common.providers import PROVIDERS
from local_first_common.providers.base import BaseProvider
from pydantic import BaseModel

from ..generate.facts import additions
from ..generate.tailor import DEFAULT_MODELS, for_model
from .merge import similarity

PROMPT = Path(__file__).parent / "collect.txt"
HEADER = """\
# Proposed additions, taken from {name}. Nothing is in your pool yet.
# Fix or delete anything that's wrong, then run: resume-manager import --yaml {out}
# Each source quotes the words an entry came from.
"""


class Entry(BaseModel):
    job_id: int | None = None
    new_job: str = ""
    kind: str = ""
    text: str
    detail: str = ""
    venue: str = ""
    year: str = ""
    tags: list[str] = []
    quote: str


class NewJob(BaseModel):
    key: str
    company: str
    role: str
    start_date: str = ""
    end_date: str = ""
    location: str = ""


class Found(BaseModel):
    new_jobs: list[NewJob] = []
    entries: list[Entry] = []
    questions: list[str] = []


def collect(notes: str, content: dict, provider: BaseProvider | None = None, provider_name="anthropic", model=None):
    """Returns (career-file data, entries left out and why, questions worth answering)."""
    if provider is None:
        model = model or DEFAULT_MODELS.get(provider_name)
        provider = resolve_provider(PROVIDERS, provider_name, model=model, tool_name="resume-manager")
    request = {"pool": for_model(content), "notes": notes}
    found = provider.complete(PROMPT.read_text(), json.dumps(request, ensure_ascii=False), response_model=Found)

    flat = lambda text: re.sub(r"[^a-z0-9]+", " ", text.lower()).strip()
    known = {j["id"]: j for j in content["jobs"]}
    jobs: dict = {}
    for job in found.new_jobs:
        fields = {k: v for k, v in job.model_dump(exclude={"key"}).items() if v}
        fields.setdefault("start_date", "FILL IN: YYYY-MM")
        jobs[job.key] = {**fields, "bullets": []}
    extras, left_out = [], []
    for entry in found.entries:
        if not flat(entry.quote) or flat(entry.quote) not in flat(notes):
            left_out.append(f"{entry.text} (its quote isn't in the notes)")
            continue
        if problems := additions(entry.text, notes):
            left_out.append(f"{entry.text} ({'; '.join(problems)})")
            continue
        source = f'notes: "{entry.quote.strip()}"'
        if entry.kind in ("talk", "writing", "project", "award"):
            fields = {"kind": entry.kind, "title": entry.text, "detail": entry.detail, "venue": entry.venue}
            fields |= {"year": entry.year, "tags": entry.tags, "source": source}
            extras.append({k: v for k, v in fields.items() if v})
            continue
        if entry.job_id in known:
            if any(similarity(b["content"], entry.text) > 0.88 for b in known[entry.job_id]["bullets"]):
                left_out.append(f"{entry.text} (already in the pool)")
                continue
            target = jobs.setdefault(entry.job_id, {"id": entry.job_id, "bullets": []})
        elif entry.new_job in jobs:
            target = jobs[entry.new_job]
        else:
            left_out.append(f"{entry.text} (no job to put it under)")
            continue
        target["bullets"].append(
            {"content": entry.text, "source": source, **({"tags": entry.tags} if entry.tags else {})}
        )
    data = {k: v for k, v in {"jobs": list(jobs.values()), "extras": extras}.items() if v}
    return data, left_out, found.questions


def write_proposal(data: dict, notes_name: str, out: Path) -> None:
    body = yaml.safe_dump(data, sort_keys=False, allow_unicode=True, width=100) if data else ""
    out.write_text(HEADER.format(name=notes_name, out=out) + "\n" + body)
