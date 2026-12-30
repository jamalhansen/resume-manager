"""Import the zip from LinkedIn's "Get a copy of your data"."""

import csv
import io
import re
import zipfile
from collections import Counter
from datetime import date

from ..db.queries import rows
from .merge import merge_bullet, merge_education, merge_job, merge_profile, merge_skill, normal_date


def _table(archive: zipfile.ZipFile, name: str) -> list[dict]:
    if name not in archive.namelist():
        return []
    with archive.open(name) as f:
        return list(csv.DictReader(io.TextIOWrapper(f, encoding="utf-8-sig")))


def _months(text: str | None, when_missing: int) -> int:
    if not text:
        return when_missing
    year, _, month = text.partition("-")
    return int(year) * 12 + int(month or 6)


def _covering_job(jobs: list[dict], company: str, start: str | None, end: str | None) -> int | None:
    """A job already on record at the same company that spans most of this one.

    LinkedIn often lists each title at one company separately, where a resume has one longer entry.
    """
    names = lambda text: set(re.findall(r"[a-z0-9]{4,}", text.lower())) - {"bank", "corp", "company", "group"}
    first, last = _months(start, 0), _months(end, 10**6)
    best, best_overlap = None, 0
    for job in jobs:
        if job["start_date"] == start or not names(company) & names(job["company"]):
            continue
        overlap = min(last, _months(job["end_date"], 10**6)) - max(first, _months(job["start_date"], 0))
        if overlap > best_overlap:
            best, best_overlap = job["id"], overlap
    return best if best_overlap * 2 >= last - first else None


def import_linkedin(zip_path, conn, counts: Counter | None = None) -> Counter:
    counts = Counter() if counts is None else counts
    with zipfile.ZipFile(zip_path) as z:
        for row in _table(z, "Profile.csv"):
            sites = dict(re.findall(r"([A-Z_]+):(https?://[^,\]]+)", row.get("Websites") or ""))
            merge_profile(
                conn,
                counts,
                name=f"{row.get('First Name') or ''} {row.get('Last Name') or ''}",
                headline=row.get("Headline"),
                email=row.get("Email Address"),
                phone=row.get("Phone Numbers"),
                location=row.get("Geo Location") or row.get("Address"),
                linkedin=sites.pop("LINKEDIN", None),
                website=next(iter(sites.values()), None),
                summary=row.get("Summary"),
            )
        recorded = rows(conn, "jobs")
        for row in _table(z, "Positions.csv"):
            if row.get("Company Name") and row.get("Title") and row.get("Started On"):
                lines = [re.sub(r"^\s*[-*•·]\s*", "", t) for t in (row.get("Description") or "").split("\n")]
                span = normal_date(row["Started On"]), normal_date(row.get("Finished On"))
                if covered_by := _covering_job(recorded, row["Company Name"], *span):
                    counts["titles already covered by a longer job"] += 1
                    for line in lines:
                        merge_bullet(conn, counts, covered_by, line, "LinkedIn export")
                    continue
                merge_job(
                    conn,
                    counts,
                    company=row["Company Name"],
                    role=row["Title"],
                    start_date=row["Started On"],
                    end_date=row.get("Finished On"),
                    location=row.get("Location"),
                    bullets=lines,
                    source="LinkedIn export",
                )
        for row in _table(z, "Skills.csv"):  # bare words, many of them stale, so the person picks
            merge_skill(conn, counts, row.get("Name"), hidden=True)
        for row in _table(z, "Education.csv"):
            degree, year = row.get("Degree Name"), row.get("End Date") or row.get("Finished On")
            merge_education(
                conn, counts, row.get("School Name"), degree, year=year, hidden=not degree or not _has_passed(year)
            )
        for row in _table(z, "Certifications.csv"):
            earned, expires = row.get("Started On"), row.get("Finished On")
            merge_education(
                conn,
                counts,
                row.get("Authority"),
                row.get("Name"),
                year=(normal_date(earned) or "")[:4],
                certification=True,
                hidden=_has_passed(expires),
            )
    return counts


def _has_passed(text: str | None) -> bool:
    when = normal_date(text)
    return bool(when) and when <= f"{date.today():%Y-%m}"[: len(when)]  # noqa: DTZ011 - the local date is the intent
