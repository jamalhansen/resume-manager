#!/usr/bin/env python3
"""Regenerate tests/fixtures/sample_ecv.pdf: an invented person in the layout real Enhancv PDFs use.

The first version of this fixture used an invented layout, so the import passed its tests and
could not read one real resume. The shape here was taken from five real exports (2022 and 2023).

Run from the repo root: uv run scripts/make_sample_ecv_fixture.py
"""

import json
from pathlib import Path

from pypdf import PdfWriter

OUT_PATH = Path(__file__).parent.parent / "tests" / "fixtures" / "sample_ecv.pdf"

PAYLOAD = {
    "header": {
        "name": "Jane Doe",
        "title": "Engineering Lead",
        "email": "jane@example.com",
        "phone": "555-1234",
        "location": "Remote",
        "link": "https://linkedin.com/in/janedoe",
        "extraLink": "",
    },
    "sections": [
        {
            "record": "ExperienceSection",
            "items": [
                {
                    "position": "Senior Engineer",
                    "workplace": "Tech Corp",
                    "description": "Ran the data &amp; platform group",
                    "location": "Remote",
                    # months count from 0, so this is January 2020 to January 2023
                    "dateRange": {"fromYear": 2020, "fromMonth": 0, "toYear": 2023, "toMonth": 0, "isOngoing": False},
                    "bullets": ["Led a team of 5 to deliver X.", "Improved performance by 30%.", ""],
                }
            ],
        },
        {
            "record": "TalentSection",
            "items": [{"title": "Python", "description": "Ten years"}, {"title": "SQL", "description": "Every day"}],
        },
        {
            "record": "EducationSection",
            "items": [{"institution": "State University", "degree": "BS - Computer Science", "dateRange": {}}],
        },
        {
            "record": "VolunteerSection",
            "items": [{"institution": "Code Club", "role": "Mentor", "description": "", "dateRange": {}}],
        },
    ],
}


def main() -> None:
    data_str = json.dumps(PAYLOAD, ensure_ascii=False)

    writer = PdfWriter()
    writer.add_blank_page(width=612, height=792)
    writer.add_metadata({"/ecv-data": data_str})

    OUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    with OUT_PATH.open("wb") as f:
        writer.write(f)

    print(f"Wrote {OUT_PATH}")


if __name__ == "__main__":
    main()
