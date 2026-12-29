import json
from collections import Counter

import pytest
from pypdf import PdfWriter

from resume_manager.db import get_connection, init_db
from resume_manager.db.queries import get_all_content
from resume_manager.intake.enhancv import extract_enhancv_data, import_enhancv

FIXTURE = "tests/fixtures/sample_ecv.pdf"


@pytest.fixture
def conn(tmp_path):
    init_db(tmp_path / "t.db")
    c = get_connection(tmp_path / "t.db")
    yield c
    c.close()


def test_import_reads_every_section(conn):
    import_enhancv(FIXTURE, conn)
    content = get_all_content(conn)
    assert content["profile"]["name"] == "Jane Doe"
    assert content["profile"]["headline"] == "Engineering Lead"
    assert content["profile"]["linkedin"] == "https://linkedin.com/in/janedoe"
    (job,) = content["jobs"]
    assert (job["company"], job["role"]) == ("Tech Corp", "Senior Engineer")
    assert (job["start_date"], job["end_date"]) == ("2020-01", "2023-01")
    assert [b["content"] for b in job["bullets"]] == [
        "Ran the data & platform group",
        "Led a team of 5 to deliver X.",
        "Improved performance by 30%.",
    ]
    assert [s["name"] for s in content["skills"]] == ["Python", "SQL"]
    assert content["volunteer"][0]["organization"] == "Code Club"


def test_importing_twice_adds_nothing(conn):
    import_enhancv(FIXTURE, conn)
    before = get_all_content(conn)
    counts = import_enhancv(FIXTURE, conn, Counter())
    assert set(counts) == {"duplicates skipped"}
    assert get_all_content(conn) == before


@pytest.mark.parametrize("encode", [lambda s: s, lambda s: s.encode("utf-16").decode("latin1")])
def test_reads_plain_ascii_and_utf16_exports(tmp_path, encode):
    writer = PdfWriter()
    writer.add_blank_page(72, 72)
    writer.add_metadata({"/ecv-data": encode(json.dumps({"header": {"name": "All Ascii"}}))})
    writer.write(tmp_path / "x.pdf")
    assert extract_enhancv_data(tmp_path / "x.pdf")["header"]["name"] == "All Ascii"


def test_a_pdf_from_elsewhere_says_so(tmp_path):
    writer = PdfWriter()
    writer.add_blank_page(72, 72)
    writer.write(tmp_path / "other.pdf")
    with pytest.raises(ValueError, match="No Enhancv data in other.pdf"):
        extract_enhancv_data(tmp_path / "other.pdf")
