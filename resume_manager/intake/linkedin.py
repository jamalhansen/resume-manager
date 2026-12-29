"""Import the zip from LinkedIn's "Get a copy of your data"."""

import csv
import io
import re
import zipfile
from collections import Counter

from .merge import merge_education, merge_job, merge_profile, merge_skill


def _table(archive: zipfile.ZipFile, name: str) -> list[dict]:
    if name not in archive.namelist():
        return []
    with archive.open(name) as f:
        return list(csv.DictReader(io.TextIOWrapper(f, encoding="utf-8-sig")))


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
        for row in _table(z, "Positions.csv"):
            if row.get("Company Name") and row.get("Title") and row.get("Started On"):
                lines = (row.get("Description") or "").split("\n")
                merge_job(
                    conn,
                    counts,
                    company=row["Company Name"],
                    role=row["Title"],
                    start_date=row["Started On"],
                    end_date=row.get("Finished On"),
                    location=row.get("Location"),
                    bullets=[re.sub(r"^\s*[-*•·]\s*", "", line) for line in lines],
                    source="LinkedIn export",
                )
        for row in _table(z, "Skills.csv"):
            merge_skill(conn, counts, row.get("Name"))
        for row in _table(z, "Education.csv"):
            year = row.get("End Date") or row.get("Finished On")
            merge_education(conn, counts, row.get("School Name"), row.get("Degree Name"), year=year)
        for row in _table(z, "Certifications.csv"):
            year = row.get("Finished On")
            merge_education(conn, counts, row.get("Authority"), row.get("Name"), year=year, certification=True)
    return counts
