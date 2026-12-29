"""Import a PDF exported from Enhancv, which carries its own data as JSON in the metadata."""

import json
import re
from collections import Counter
from pathlib import Path

from pypdf import PdfReader

from .merge import clean, merge_education, merge_job, merge_profile, merge_skill, merge_volunteer


def extract_enhancv_data(pdf_path) -> dict:
    metadata = PdfReader(pdf_path).metadata or {}
    if "/ecv-data" not in metadata:
        raise ValueError(f"No Enhancv data in {Path(pdf_path).name}. Only PDFs downloaded from Enhancv have it.")
    raw = str(metadata["/ecv-data"])
    # pypdf hands back either the text itself or UTF-16 bytes read as latin-1, depending on the export.
    for decode in (lambda: raw, lambda: raw.encode("latin1").decode("utf-16")):
        try:
            return json.loads(decode())
        except (UnicodeError, json.JSONDecodeError):
            continue
    raise ValueError(f"The Enhancv data in {Path(pdf_path).name} can't be read.")


def created(pdf_path) -> str:
    """The PDF's creation date as sortable text, so the newest resume can be imported first."""
    return re.sub(r"\D", "", str((PdfReader(pdf_path).metadata or {}).get("/CreationDate", "")))[:14]


def _month(date_range: dict, which: str) -> str | None:
    year, month = date_range.get(f"{which}Year"), date_range.get(f"{which}Month")
    if not year:
        return None
    return f"{year}-{month + 1:02d}" if month is not None else str(year)  # Enhancv counts months from 0


def import_enhancv(pdf_path, conn, counts: Counter | None = None) -> Counter:
    counts = Counter() if counts is None else counts
    data = extract_enhancv_data(pdf_path)
    header = data.get("header", {})
    links = [clean(header.get(k)) for k in ("link", "extraLink")]
    merge_profile(
        conn,
        counts,
        name=header.get("name"),
        headline=header.get("title"),
        email=header.get("email"),
        phone=header.get("phone"),
        location=header.get("location"),
        linkedin=next((x for x in links if "linkedin.com" in x), None),
        github=next((x for x in links if "github.com" in x), None),
        website=next((x for x in links if x and "linkedin.com" not in x and "github.com" not in x), None),
    )
    for section in data.get("sections", []):
        kind = section.get("record")
        for item in section.get("items", []):
            dates = item.get("dateRange") or {}
            start, end = _month(dates, "from"), None if dates.get("isOngoing") else _month(dates, "to")
            if kind == "ExperienceSection" and item.get("position") and start:
                merge_job(
                    conn,
                    counts,
                    company=item.get("workplace"),
                    role=item["position"],
                    start_date=start,
                    end_date=end,
                    location=item.get("location"),
                    # the intro line under a job is a claim like any other
                    bullets=[item.get("description"), *(item.get("bullets") or [])],
                    source=f"{Path(pdf_path).parent.name}/{Path(pdf_path).name}",
                )
            elif kind == "TalentSection":
                merge_skill(conn, counts, item.get("title"), item.get("description"))
            elif kind == "EducationSection":
                merge_education(conn, counts, item.get("institution"), item.get("degree"), year=(end or "")[:4])
            elif kind == "VolunteerSection":
                merge_volunteer(
                    conn, counts, item.get("institution"), item.get("role"), item.get("description"), start, end
                )
            elif kind == "SummarySection":
                merge_profile(conn, counts, summary=item.get("text"))
            elif item and clean(str(item.get("title") or item.get("text") or "")):
                counts[f"skipped {kind}"] += 1
    return counts
