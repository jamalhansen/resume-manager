"""The whole career as one YAML file: export it, edit or add anything, import it back."""

from pathlib import Path

import yaml

from ..db.queries import COLUMNS, get_all_content, insert, rows, update
from .merge import normal_date

HEADER = """\
# Your career, as resume-manager stores it. Edit anything, then run:
#   resume-manager import --yaml THIS_FILE
# Records with an id are updated. To add one, leave the id out.
# hidden: 1 keeps a record but never puts it on a resume. strength runs 1 to 5.
# Deleting a record here does not delete it from the database; use hidden: 1.
"""
SECTIONS = ("skills", "education", "volunteer", "extras")


def _slim(record: dict, table: str) -> dict:
    keep = {k: record.get(k) for k in ["id", *COLUMNS[table]] if k not in ("job_id", "sort_order", "is_remote")}
    return {k: v for k, v in keep.items() if v not in (None, [], "") and not (k == "hidden" and v == 0)}


def export_yaml(conn, path) -> None:
    content = get_all_content(conn, include_hidden=True)
    out = {"profile": {k: content["profile"].get(k) or "" for k in COLUMNS["profile"]}, "jobs": []}
    for job in content["jobs"]:
        out["jobs"].append({**_slim(job, "jobs"), "bullets": [_slim(b, "bullets") for b in job["bullets"]]})
    for section in SECTIONS:
        out[section] = [_slim(r, section) for r in content[section]]
    text = yaml.safe_dump(out, sort_keys=False, allow_unicode=True, width=100)
    Path(path).write_text(HEADER + "\n" + text)


def import_yaml(path, conn) -> dict[str, int]:
    data = yaml.safe_load(Path(path).read_text()) or {}
    unknown = set(data) - {"profile", "jobs", *SECTIONS}
    if unknown:
        raise ValueError(f"Unknown section: {', '.join(sorted(unknown))}")
    done = {"added": 0, "updated": 0}

    def save(table: str, record: dict) -> int:
        record = {k: None if v == "" else v for k, v in record.items()}
        for field in ("start_date", "end_date"):
            if field in record:
                record[field] = normal_date(str(record[field] or ""))
        record_id = record.pop("id", None)
        if record_id is None:
            done["added"] += 1
            return insert(conn, table, **record)
        if not rows(conn, table, "WHERE id = ?", (record_id,)):
            raise ValueError(f"No {table} record with id {record_id}. Leave the id out to add a new one.")
        update(conn, table, record_id, **record)
        done["updated"] += 1
        return record_id

    if profile := data.get("profile"):
        existing = rows(conn, "profile", "LIMIT 1")
        save("profile", {**profile, **({"id": existing[0]["id"]} if existing else {})})
    for job in data.get("jobs") or []:
        job = dict(job)
        bullets = job.pop("bullets", None) or []
        job_id = save("jobs", job)
        for bullet in bullets:
            bullet = {"content": bullet} if isinstance(bullet, str) else bullet
            save("bullets", {**bullet, "job_id": job_id})
    for section in SECTIONS:
        for record in data.get(section) or []:
            save(section, record)
    return done
