"""Merge records from several resumes into one database without duplicates.

Old resumes describe the same job in slightly different words. The same job is
recognized by its start date and company; near-identical bullets are kept once,
and genuinely different wordings are all kept, because tailoring chooses among them.
"""

import html
import re
from collections import Counter
from difflib import SequenceMatcher

from ..db.queries import COLUMNS, insert, rows, update

SAME_TEXT = 0.88
MONTHS = {
    m: i for i, m in enumerate(["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"], 1)
}


def clean(text: str | None) -> str:
    """Plain text: no tags, entities, ligatures or doubled spaces."""
    text = re.sub(r"<[^>]+>", " ", html.unescape(text or ""))
    text = text.replace("ﬁ", "fi").replace("ﬂ", "fl").replace("ﬃ", "ffi").replace("\u200b", "")
    return re.sub(r"\s+", " ", text).strip()


def key(text: str | None) -> str:
    return re.sub(r"[^a-z0-9]", "", clean(text).lower())


def similarity(a: str, b: str) -> float:
    """0 to 1. Texts whose numbers differ are never the same claim."""
    if re.findall(r"\d+", a) != re.findall(r"\d+", b):
        return 0.0
    return SequenceMatcher(None, clean(a).lower(), clean(b).lower(), autojunk=False).ratio()


def normal_date(text: str | None) -> str | None:
    """'Dec 2019', '12/2019', '2019-12' and '2019' become 2019-12 or 2019; 'Present' becomes None."""
    text = clean(text).lower()
    if not text or text in ("present", "current", "ongoing", "now"):
        return None
    year = re.search(r"\b(19|20)\d{2}\b", text)
    if not year:
        raise ValueError(f"Can't read a year in the date {text!r}")
    rest = text.replace(year.group(), " ", 1)
    word = re.search(r"[a-z]{3}", rest)
    number = re.search(r"\b(0?[1-9]|1[0-2])\b", rest)
    month = MONTHS.get(word.group()) if word else int(number.group()) if number else None
    return f"{year.group()}-{month:02d}" if month else year.group()


def merge_profile(conn, counts: Counter, **values) -> None:
    """Fill in blanks only: the first import wins, later ones never overwrite it."""
    values = {k: clean(v) for k, v in values.items() if k in COLUMNS["profile"] and clean(v)}
    existing = rows(conn, "profile", "LIMIT 1")
    if not existing:
        if values.get("name"):
            insert(conn, "profile", **values)
            counts["profile"] += 1
        return
    update(conn, "profile", existing[0]["id"], **{k: v for k, v in values.items() if not existing[0].get(k)})


def merge_job(
    conn, counts: Counter, company, role, start_date, end_date=None, location=None, bullets=(), source=None
) -> int:
    company, role = clean(company), clean(role)
    start_date, end_date = normal_date(start_date), normal_date(end_date)
    words = set(re.findall(r"[a-z0-9]+", company.lower())) - {"the", "inc", "llc", "co", "bank", "of", "and"}
    for job in rows(conn, "jobs", "WHERE start_date = ?", (start_date,)):
        if words & set(re.findall(r"[a-z0-9]+", job["company"].lower())) or key(job["company"]) == key(company):
            job_id = job["id"]
            titles = [job["role"], *job["alt_roles"]]
            if end_date and not job["end_date"]:  # an older resume called this job current; it has ended since
                update(conn, "jobs", job_id, end_date=end_date)
                counts["jobs now ended"] += 1
            same_span = not end_date or not job["end_date"] or end_date == job["end_date"]
            if same_span and key(role) not in map(key, titles):
                update(conn, "jobs", job_id, alt_roles=[*job["alt_roles"], role])
                counts["alternate titles"] += 1
            break
    else:
        job_id = insert(
            conn,
            "jobs",
            company=company,
            role=role,
            start_date=start_date,
            end_date=end_date,
            location=clean(location) or None,
        )
        counts["jobs"] += 1
    for bullet in bullets:
        merge_bullet(conn, counts, job_id, bullet, source)
    return job_id


def merge_bullet(conn, counts: Counter, job_id: int, content: str, source: str | None = None) -> None:
    content = clean(content)
    if not content:
        return
    for existing in rows(conn, "bullets", "WHERE job_id = ?", (job_id,)):
        if similarity(existing["content"], content) >= SAME_TEXT:
            counts["duplicates skipped"] += 1
            return
    insert(conn, "bullets", job_id=job_id, content=content, source=source)
    counts["bullets"] += 1


def merge_skill(conn, counts: Counter, name, description=None, category=None, hidden=False) -> None:
    name, description = clean(name), clean(description)
    if not name:
        return
    for existing in rows(conn, "skills"):
        same_words = description and similarity(existing["description"] or "", description) >= SAME_TEXT
        if key(existing["name"]) == key(name) or same_words:
            counts["duplicates skipped"] += 1
            return
    insert(conn, "skills", name=name, description=description or None, category=category, hidden=int(hidden))
    counts["skills, hidden until you choose them" if hidden else "skills"] += 1


def merge_education(
    conn, counts: Counter, institution, degree=None, field=None, year=None, certification=None, hidden=False
) -> None:
    institution, degree = clean(institution), clean(degree)
    if not institution:
        return
    for existing in rows(conn, "education"):
        a, b = key(existing["degree"]), key(degree)
        if key(existing["institution"]) == key(institution) and (a in b or b in a):
            counts["duplicates skipped"] += 1
            return
    if certification is None:
        certification = bool(re.match(r"certif", degree, re.IGNORECASE))
    insert(
        conn,
        "education",
        institution=institution,
        degree=degree or None,
        field=clean(field) or None,
        year=clean(year) or None,
        is_certification=int(certification),
        hidden=int(hidden),
    )
    counts["education, hidden because unfinished or expired" if hidden else "education"] += 1


def merge_volunteer(conn, counts: Counter, organization, role, description=None, start_date=None, end_date=None):
    organization, role = clean(organization), clean(role)
    if not organization or not role:
        return
    for existing in rows(conn, "volunteer"):
        a, b = key(existing["organization"]), key(organization)
        if a in b or b in a:
            counts["duplicates skipped"] += 1
            return
    insert(
        conn,
        "volunteer",
        organization=organization,
        role=role,
        description=clean(description) or None,
        start_date=normal_date(start_date),
        end_date=normal_date(end_date),
    )
    counts["volunteer"] += 1
