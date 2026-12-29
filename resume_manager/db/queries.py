"""Reading and writing career records."""

import json
from typing import Any

JSON_FIELDS = {"alt_roles", "tags", "interview_questions"}
# table -> the columns a caller may write
COLUMNS = {
    "profile": ["name", "headline", "email", "phone", "location", "linkedin", "github", "website", "summary"],
    "jobs": ["company", "role", "alt_roles", "start_date", "end_date", "location", "is_remote", "sort_order"],
    "bullets": ["job_id", "content", "impact_metric", "tags", "interview_questions", "strength", "hidden", "source"],
    "skills": ["name", "description", "category", "tags", "interview_questions", "strength", "hidden"],
    "education": ["institution", "degree", "field", "year", "is_certification", "hidden"],
    "volunteer": ["organization", "role", "description", "start_date", "end_date", "tags", "hidden"],
    "extras": ["kind", "title", "detail", "venue", "year", "url", "tags", "hidden", "source"],
}
EXTRA_KINDS = ("talk", "writing", "project", "award")


def _encode(column: str, value: Any) -> Any:
    return json.dumps(value) if column in JSON_FIELDS and value is not None else value


def rows(conn, table: str, where: str = "", params: tuple = ()) -> list[dict]:
    """Every row of a table as a dict, with JSON columns decoded."""
    cursor = conn.execute(f"SELECT * FROM {table} {where}", params)
    names = [d[0] for d in cursor.description]
    out = []
    for row in cursor.fetchall():
        record = dict(zip(names, row))
        for field in JSON_FIELDS & record.keys():
            record[field] = json.loads(record[field]) if record[field] else []
        out.append(record)
    return out


def insert(conn, table: str, **values) -> int:
    values = {k: _encode(k, v) for k, v in values.items() if v is not None}
    _check(table, values)
    marks = ", ".join("?" * len(values))
    cursor = conn.execute(f"INSERT INTO {table} ({', '.join(values)}) VALUES ({marks})", tuple(values.values()))
    conn.commit()
    return cursor.lastrowid


def update(conn, table: str, record_id: int, **values) -> None:
    values = {k: _encode(k, v) for k, v in values.items()}
    _check(table, values)
    if not values:
        return
    sets = ", ".join(f"{k} = ?" for k in values)
    if table == "bullets":
        sets += ", updated_at = datetime('now')"
    conn.execute(f"UPDATE {table} SET {sets} WHERE id = ?", (*values.values(), record_id))
    conn.commit()


def _check(table: str, values: dict) -> None:
    unknown = set(values) - set(COLUMNS[table])
    if unknown:
        raise ValueError(f"Unknown {table} field: {', '.join(sorted(unknown))}")
    if table == "extras" and values.get("kind", "talk") not in EXTRA_KINDS:
        raise ValueError(f"Kind must be one of {', '.join(EXTRA_KINDS)}, not {values['kind']!r}")


def get_all_content(conn, include_hidden: bool = False) -> dict:
    """Everything that can go on a resume. Jobs are newest first."""
    visible = "" if include_hidden else "WHERE COALESCE(hidden, 0) = 0"
    profile = rows(conn, "profile", "LIMIT 1")
    jobs = rows(conn, "jobs", "ORDER BY COALESCE(sort_order, 0) DESC, start_date DESC")
    bullets = rows(conn, "bullets", f"{visible} ORDER BY strength DESC, id")
    for job in jobs:
        job["bullets"] = [b for b in bullets if b["job_id"] == job["id"]]
    return {
        "profile": profile[0] if profile else {},
        "jobs": jobs,
        "skills": rows(conn, "skills", f"{visible} ORDER BY strength DESC, id"),
        "education": rows(conn, "education", f"{visible} ORDER BY is_certification, id"),
        "volunteer": rows(conn, "volunteer", f"{visible} ORDER BY id"),
        "extras": rows(conn, "extras", f"{visible} ORDER BY year DESC, id"),
    }


def log_resume_generation(conn, job_title, company, template, jd_hash, output_path, config_json):
    cursor = conn.execute(
        """
        INSERT INTO resume_log (job_title, company, template, jd_hash, output_path, config_json)
        VALUES (?, ?, ?, ?, ?, ?)
    """,
        (job_title, company, template, jd_hash, output_path, config_json),
    )
    conn.commit()
    return cursor.lastrowid
