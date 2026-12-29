"""What the career record is missing, and claims worth a second look. No model involved."""

import re
from datetime import date
from itertools import pairwise


def find_gaps(content: dict, today: date | None = None) -> list[str]:
    today = today or date.today()  # noqa: DTZ011 - the local calendar date is the intent
    found = []
    profile = content["profile"]
    missing = [f for f in ("email", "phone", "location", "linkedin", "headline", "summary") if not profile.get(f)]
    if missing:
        found.append(f"Profile has no {', '.join(missing)}.")
    jobs = content["jobs"]
    for job in jobs:
        label = f"{job['role']}, {job['company']}"
        if not job["bullets"]:
            found.append(f"{label}: no accomplishments.")
        elif not any(re.search(r"\d", b["content"]) for b in job["bullets"]):
            found.append(f"{label}: no accomplishment has a number in it.")
        for bullet in job["bullets"]:
            text = bullet["content"]
            for percent in re.findall(r"(\d+)\s*%", text):
                if int(percent) > 100 and re.search(r"\b(reduc|decreas|cut|lower)", text, re.IGNORECASE):
                    found.append(f"{label}: nothing can be reduced by {percent}%. Bullet {bullet['id']}: {text}")
    dated = sorted((j for j in jobs), key=lambda j: j["start_date"])
    for before, after in pairwise(dated):
        if before["end_date"] is None:
            found.append(f"{before['role']}, {before['company']} has no end date, but a later job started.")
        elif _months(after["start_date"]) - _months(before["end_date"]) > 2:
            found.append(f"Nothing between {before['end_date']} and {after['start_date']}.")
    if dated and dated[-1]["end_date"] and _months(f"{today:%Y-%m}") - _months(dated[-1]["end_date"]) > 2:
        found.append(f"Nothing after {dated[-1]['end_date']}.")
    return found


def _months(text: str) -> int:
    year, _, month = text.partition("-")
    return int(year) * 12 + int(month or 6)
