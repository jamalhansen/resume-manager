import zipfile
from collections import Counter
from pathlib import Path

import pytest

from resume_manager.db import get_connection, init_db
from resume_manager.db.queries import get_all_content
from resume_manager.intake.linkedin import import_linkedin
from resume_manager.intake.merge import merge_job


def test_import_linkedin(tmp_path):
    db_path = tmp_path / "test.db"
    init_db(db_path)
    conn = get_connection(db_path)

    zip_path = Path("tests/fixtures/sample_linkedin.zip")
    if not zip_path.exists():
        pytest.skip("Fixture sample_linkedin.zip not found")

    import_linkedin(zip_path, conn)

    cursor = conn.cursor()

    # Check profile
    cursor.execute("SELECT name, email, linkedin FROM profile")
    profile = cursor.fetchone()
    assert profile[0] == "Jane Doe"
    assert profile[1] == "jane@example.com"
    assert profile[2] == "https://linkedin.com/in/janedoe"

    # Check jobs
    cursor.execute("SELECT company, role FROM jobs")
    job = cursor.fetchone()
    assert job[0] == "Tech Corp"
    assert job[1] == "Senior Engineer"

    # Check bullets
    cursor.execute("SELECT content FROM bullets")
    bullets = [row[0] for row in cursor.fetchall()]
    assert "Led a team of 5 to deliver X." in bullets
    assert "Improved performance by 30%." in bullets

    conn.close()


def _export(tmp_path, **tables):
    path = tmp_path / "export.zip"
    with zipfile.ZipFile(path, "w") as z:
        for name, text in tables.items():
            z.writestr(f"{name}.csv", text)
    return path


@pytest.fixture
def conn(tmp_path):
    init_db(tmp_path / "t.db")
    c = get_connection(tmp_path / "t.db")
    yield c
    c.close()


POSITIONS = "Company Name,Title,Description,Location,Started On,Finished On\n"


def test_unfinished_degrees_and_expired_certificates_stay_off_resumes(conn, tmp_path):
    path = _export(
        tmp_path,
        Education="School Name,Start Date,End Date,Notes,Degree Name,Activities\n"
        "State U,2014,2018,,BS,\nNight U,Jan 2025,,,MBA,\nFirst U,1991,1993,,,\nLater U,2025,2099,,MA,\n",
        Certifications="Name,Url,Authority,Started On,Finished On,License Number\n"
        "Current,,Org A,Feb 2024,Mar 2099,\nLapsed,,Org B,Mar 2019,Mar 2021,\nNo End,,Org C,Sep 2022,,\n",
        Skills="Name\nPython\n",
    )
    import_linkedin(path, conn)
    shown = get_all_content(conn)
    assert [(e["degree"], e["year"]) for e in shown["education"]] == [
        ("BS", "2018"),
        ("Current", "2024"),
        ("No End", "2022"),
    ]
    assert shown["skills"] == []
    everything = get_all_content(conn, include_hidden=True)
    assert len(everything["education"]) == 7
    assert [s["name"] for s in everything["skills"]] == ["Python"]


def test_a_job_recorded_as_current_gets_its_end_date(conn, tmp_path):
    merge_job(conn, Counter(), "Summit", "Lead", "2019-12")
    path = _export(tmp_path, Positions=POSITIONS + "Summit,Lead,,,Dec 2019,May 2023\nNew Co,Chief,,,May 2023,\n")
    import_linkedin(path, conn)
    assert [(j["company"], j["end_date"]) for j in get_all_content(conn)["jobs"]] == [
        ("New Co", None),
        ("Summit", "2023-05"),
    ]


def test_titles_inside_a_longer_job_do_not_become_extra_jobs(conn, tmp_path):
    merge_job(conn, Counter(), "Summit Bank", "Manager", "2014-01", "2017-11")
    path = _export(
        tmp_path,
        Positions=POSITIONS
        + "Summit,Specialist,Built the controls,,Mar 2015,Mar 2016\n"
        + "Summit,Change Lead,,,Jan 2014,Mar 2015\n"  # same start, but held for only part of the job
        + "Summit,Clerk,,,Jan 2005,Dec 2006\nOther Bank,Teller,,,Jan 2015,Jan 2016\n",
    )
    import_linkedin(path, conn)
    jobs = {j["role"]: j for j in get_all_content(conn)["jobs"]}
    assert set(jobs) == {"Manager", "Clerk", "Teller"}
    assert jobs["Manager"]["alt_roles"] == []
    assert [b["content"] for b in jobs["Manager"]["bullets"]] == ["Built the controls"]
