from collections import Counter
from datetime import date

import pytest

from resume_manager.db import get_connection, init_db
from resume_manager.db.queries import get_all_content
from resume_manager.generate.gaps import find_gaps
from resume_manager.intake import merge
from resume_manager.intake.career_file import export_yaml, import_yaml


@pytest.fixture
def conn(tmp_path):
    init_db(tmp_path / "t.db")
    c = get_connection(tmp_path / "t.db")
    yield c
    c.close()


@pytest.mark.parametrize(
    ("text", "expected"),
    [("Dec 2019", "2019-12"), ("12/2019", "2019-12"), ("2019-12", "2019-12"), ("2019", "2019"), ("Present", None)],
)
def test_dates_from_every_source_match(text, expected):
    assert merge.normal_date(text) == expected


def test_same_job_from_two_resumes_becomes_one_with_both_titles(conn):
    counts = Counter()
    merge.merge_job(
        conn, counts, "Summit Bank", "Reporting Manager", "2011-03", "2013-05", bullets=["Built 10 reports"]
    )
    merge.merge_job(
        conn, counts, "JP Summit", "Data Scientist", "Mar 2011", bullets=["Built 10 reports.", "Built 12 reports"]
    )
    (job,) = get_all_content(conn)["jobs"]
    assert job["alt_roles"] == ["Data Scientist"]
    # the repeat is dropped; the one with a different number is a different claim
    assert [b["content"] for b in job["bullets"]] == ["Built 10 reports", "Built 12 reports"]


def test_two_banks_starting_the_same_month_stay_apart(conn):
    merge.merge_job(conn, Counter(), "First Bank", "Analyst", "2010-01")
    merge.merge_job(conn, Counter(), "Second Bank", "Analyst", "2010-01")
    assert len(get_all_content(conn)["jobs"]) == 2


def test_later_imports_fill_blanks_but_never_overwrite(conn):
    merge.merge_profile(conn, Counter(), name="Jane Doe", email="new@example.com")
    merge.merge_profile(conn, Counter(), name="J. Doe", email="old@example.com", phone="555")
    profile = get_all_content(conn)["profile"]
    assert (profile["name"], profile["email"], profile["phone"]) == ("Jane Doe", "new@example.com", "555")


def test_career_file_round_trip_and_additions(conn, tmp_path):
    merge.merge_profile(conn, Counter(), name="Jane Doe")
    merge.merge_job(conn, Counter(), "Tech Corp", "Engineer", "2020-01", bullets=["Shipped it"])
    path = tmp_path / "career.yaml"
    export_yaml(conn, path)
    before = get_all_content(conn, include_hidden=True)
    import_yaml(path, conn)
    after = get_all_content(conn, include_hidden=True)
    for content in (before, after):
        for job in content["jobs"]:
            for bullet in job["bullets"]:
                bullet.pop("updated_at")
    assert after == before

    path.write_text("jobs:\n- company: New Co\n  role: Lead\n  start_date: Mar 2024\n  bullets:\n  - Did a new thing\n")
    assert import_yaml(path, conn) == {"added": 2, "updated": 0}
    assert get_all_content(conn)["jobs"][0]["start_date"] == "2024-03"


@pytest.mark.parametrize("text", ["wins: []", "jobs:\n- id: 99\n  role: x", "skills:\n- nme: typo"])
def test_career_file_mistakes_are_reported(conn, tmp_path, text):
    (tmp_path / "c.yaml").write_text(text)
    with pytest.raises(ValueError):
        import_yaml(tmp_path / "c.yaml", conn)


def test_gaps_finds_impossible_percentages_and_missing_time(conn):
    merge.merge_profile(conn, Counter(), name="Jane Doe")
    merge.merge_job(conn, Counter(), "A Co", "Analyst", "2010-01", "2012-01", bullets=["Reduced backlog by over 200%"])
    merge.merge_job(conn, Counter(), "B Co", "Lead", "2013-01", "2020-01")
    found = "\n".join(find_gaps(get_all_content(conn), today=date(2026, 1, 1)))
    assert "nothing can be reduced by 200%" in found
    assert "Nothing between 2012-01 and 2013-01" in found
    assert "Lead, B Co: no accomplishments" in found
    assert "Nothing after 2020-01" in found


def test_database_from_before_the_new_columns_still_works(tmp_path):
    db = tmp_path / "old.db"
    init_db(db)
    c = get_connection(db)
    c.execute("ALTER TABLE bullets DROP COLUMN hidden")
    c.commit()
    init_db(db)
    assert "hidden" in {r[1] for r in c.execute("PRAGMA table_info(bullets)")}
    c.close()
