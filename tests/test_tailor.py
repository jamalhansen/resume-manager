"""Tailoring may choose, order and polish. It may not make a person sound like more than they are."""

import json

import pytest
from local_first_common.testing import MockProvider

from resume_manager.generate.facts import additions, numbers
from resume_manager.generate.review import review_markdown
from resume_manager.generate.tailor import for_model, tailor, untailored

CONTENT = {
    "profile": {
        "name": "Jane Doe",
        "headline": "Data lead",
        "email": "jane@example.com",
        "phone": "555-1234",
        "location": "1 Main Street",
        "linkedin": "https://linkedin.com/in/janedoe",
        "summary": "",
    },
    "jobs": [
        {
            "id": 1,
            "company": "Tech Corp",
            "role": "Lead",
            "alt_roles": ["Manager"],
            "start_date": "2020-01",
            "end_date": None,
            "bullets": [
                {"id": 10, "content": "Supported a migration that saved $2 million a year"},
                {"id": 11, "content": "Taught SQL to 40 analysts"},
                {"id": 12, "content": "Taught SQL to 40 of the analysts"},
            ],
        },
        {
            "id": 2,
            "company": "Old Co",
            "role": "Analyst",
            "alt_roles": [],
            "start_date": "2015-01",
            "end_date": "2019-12",
            "bullets": [{"id": 20, "content": "Built weekly reports"}],
        },
    ],
    "skills": [{"id": 1, "name": "SQL", "description": "Daily"}],
    "education": [],
    "volunteer": [],
}


class Scripted(MockProvider):
    """Returns each response in turn; an exception in the list is raised."""

    def __init__(self, *responses):
        super().__init__(response="")
        self.queue = list(responses)

    def complete(self, system, user, response_model=None, **_):
        self.calls.append((system, user))
        response = self.queue.pop(0)
        if isinstance(response, Exception):
            raise response
        return response_model.model_validate(response)


def plan(*bullets, **extra):
    return {"role": "Director", "jobs": [{"job_id": 1, "bullets": list(bullets)}], "skill_ids": [1, 99], **extra}


def test_contact_details_never_reach_the_model():
    provider = Scripted(plan({"id": 11, "text": "Trained 40 analysts in SQL"}), {"problems": []})
    tailor("posting", CONTENT, provider=provider)
    sent = json.dumps(provider.calls)
    assert len(provider.calls) == 2
    for secret in ("Jane", "jane@example.com", "555-1234", "Main Street", "linkedin.com"):
        assert secret not in sent
    assert "Tech Corp" in sent


def test_good_rewording_is_kept_and_every_job_stays_newest_first():
    provider = Scripted(plan({"id": 11, "text": "Trained 40 analysts in SQL"}, title="x"), {"problems": []})
    result = tailor("posting", CONTENT, provider=provider)
    assert [j.job_id for j in result.plan.jobs] == [1, 2]
    assert result.plan.jobs[0].bullets[0].text == "Trained 40 analysts in SQL"
    assert result.plan.skill_ids == [1]
    assert result.rejected == []


@pytest.mark.parametrize(
    "text",
    [
        "Supported a migration that saved $3 million a year",
        "Supported a migration that saved $2 billion a year",
        "Supported a Snowflake migration that saved $2 million a year",
        "Supported a migration that saved $2 million a year for 40 analysts",  # a number from another bullet
    ],
)
def test_new_numbers_and_names_go_back_to_the_original(text):
    result = tailor("posting", CONTENT, provider=Scripted(plan({"id": 10, "text": text})))
    assert result.plan.jobs[0].bullets[0].text == ""
    assert result.rejected[0]["key"] == "b10"


def test_inflated_role_caught_by_the_second_check():
    provider = Scripted(
        plan({"id": 10, "text": "Led a migration that saved $2 million a year"}),
        {"problems": [{"key": "b10", "problem": "supported became led"}, {"key": "b999", "problem": "not ours"}]},
    )
    result = tailor("posting", CONTENT, provider=provider)
    assert result.plan.jobs[0].bullets[0].text == ""
    assert "supported became led" in review_markdown(result, CONTENT, [])


def test_if_the_check_fails_no_rewording_is_used():
    provider = Scripted(plan({"id": 11, "text": "Trained 40 analysts in SQL"}, summary="A lead."), RuntimeError("down"))
    result = tailor("posting", CONTENT, provider=provider)
    assert not result.checked_by_model
    assert result.plan.jobs[0].bullets[0].text == ""
    assert result.plan.summary == ""


def test_rejected_summary_is_written_again():
    provider = Scripted(
        plan(summary="Data lead with 30 years of SQL."), {"summary": "Data lead who teaches SQL."}, {"problems": []}
    )
    result = tailor("posting", CONTENT, provider=provider)
    assert result.plan.summary == "Data lead who teaches SQL."
    assert result.rejected == []


def test_second_summary_is_checked_too():
    provider = Scripted(plan(summary="Data lead with 30 years of SQL."), {"summary": "Data lead with 25 years of SQL."})
    result = tailor("posting", CONTENT, provider=provider)
    assert result.plan.summary == ""
    assert result.rejected[0]["key"] == "summary"


def test_invented_ids_titles_and_repeats_are_dropped():
    raw = plan({"id": 11}, {"id": 12}, {"id": 11}, {"id": 777})
    raw["jobs"][0]["title"] = "Chief Data Officer"
    raw["jobs"].append({"job_id": 55, "bullets": []})
    result = tailor("posting", CONTENT, provider=Scripted(raw))
    assert [b.id for b in result.plan.jobs[0].bullets] == [11]
    assert result.plan.jobs[0].title == "Lead"
    assert len(result.plan.jobs) == 2


def test_no_rewrite_uses_only_original_words():
    provider = Scripted(plan({"id": 11, "text": "Trained 40 analysts"}, headline="New", summary="New."))
    result = tailor("posting", CONTENT, rewrite=False, provider=provider)
    assert (result.plan.headline, result.plan.summary, result.plan.jobs[0].bullets[0].text) == ("", "", "")


def test_general_resume_needs_no_model_and_skips_repeats():
    assert [b.id for b in untailored(CONTENT).jobs[0].bullets] == [10, 11]


def test_numbers_and_names():
    assert numbers("$20 million") == numbers("20M") == {"20m"}
    assert numbers("two teams") == {"2"}
    assert numbers("1,500+ people") == {"1500"}
    assert additions("Ran RCSAs in ASP.NET", "RCSA work with ASP.NET tools") == []
    assert additions("Built it in Tableau", "Built it") == ["name not in your record: Tableau"]
    assert "Jane" not in json.dumps(for_model(CONTENT))
