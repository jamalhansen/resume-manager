"""Fit the career database to one job posting: choose, order and lightly reword."""

import json
from pathlib import Path

from local_first_common.cli import resolve_provider
from local_first_common.providers import PROVIDERS
from local_first_common.providers.base import BaseProvider
from pydantic import BaseModel, Field

from ..intake.merge import similarity
from .facts import additions

PROMPTS = Path(__file__).parent / "prompts"
DEFAULT_MODELS = {"anthropic": "claude-opus-5-6", "claude-code": "opus"}
SAME_ACHIEVEMENT = 0.72


class Bullet(BaseModel):
    id: int
    text: str = Field("", description="New wording, or empty to keep the original")
    reason: str = ""


class Job(BaseModel):
    job_id: int
    title: str = ""
    bullets: list[Bullet] = []


class Question(BaseModel):
    question: str
    answer_with: str = ""


class Plan(BaseModel):
    company: str = ""
    role: str = ""
    strategy: str = ""
    headline: str = ""
    summary: str = ""
    jobs: list[Job] = []
    skill_ids: list[int] = []
    tool_ids: list[int] = []
    volunteer_ids: list[int] = []
    extra_ids: list[int] = []
    questions: list[Question] = []
    matched: list[str] = []
    missing: list[str] = []


class Opening(BaseModel):
    headline: str = ""
    summary: str = ""


class Problem(BaseModel):
    key: str
    problem: str


class Check(BaseModel):
    problems: list[Problem] = []


class Tailored(BaseModel):
    """A checked plan, with a note of everything that was put back."""

    plan: Plan
    rejected: list[dict] = []
    checked_by_model: bool = True


def is_tool(skill: dict) -> bool:
    """Languages and software are printed as one line of names, apart from the strengths."""
    return skill.get("category") == "technical"


def for_model(content: dict) -> dict:
    """What the model is allowed to see: the career, never name, email, phone, address or links."""
    return {
        "headline": content["profile"].get("headline") or "",
        "summary": content["profile"].get("summary") or "",
        "jobs": [
            {
                "job_id": j["id"],
                "company": j["company"],
                "titles": [j["role"], *j.get("alt_roles", [])],
                "from": j["start_date"],
                "to": j["end_date"] or "present",
                "bullets": [
                    {k: v for k, v in b.items() if k in ("id", "content", "strength", "interview_questions") and v}
                    for b in j["bullets"]
                ],
            }
            for j in content["jobs"]
        ],
        "skills": [
            {"id": s["id"], "name": s["name"], "description": s["description"]}
            for s in content["skills"]
            if not is_tool(s)
        ],
        "tools": [{"id": s["id"], "name": s["name"]} for s in content["skills"] if is_tool(s)],
        "education": [{k: e.get(k) for k in ("institution", "degree", "field", "year")} for e in content["education"]],
        "volunteer": [
            {k: v.get(k) for k in ("id", "organization", "role", "description")} for v in content["volunteer"]
        ],
        "extras": [
            {k: x.get(k) for k in ("id", "kind", "title", "detail", "venue", "year")} for x in content.get("extras", [])
        ],
    }


def tailor(
    posting: str,
    content: dict,
    questions: list[str] | None = None,
    pages: int = 1,
    rewrite: bool = True,
    provider_name: str = "anthropic",
    model: str | None = None,
    provider: BaseProvider | None = None,
) -> Tailored:
    if provider is None:
        model = model or DEFAULT_MODELS.get(provider_name)
        provider = resolve_provider(PROVIDERS, provider_name, model=model, tool_name="resume-manager")
    career = for_model(content)
    request = {
        "career": career,
        "job_posting": posting,
        "interview_questions_they_want": questions or [],
        "pages": pages,
        "bullet_budget": 15 if pages == 1 else 28,
        "rewording_allowed": rewrite,
    }
    plan = provider.complete(
        (PROMPTS / "tailor.txt").read_text(), json.dumps(request, ensure_ascii=False), response_model=Plan
    )
    tailored = check(_complete(plan, content, rewrite), content, provider)
    for _ in range(2):
        tailored = _try_again(tailored, content, provider)
    return tailored


def _try_again(tailored: Tailored, content: dict, provider: BaseProvider) -> Tailored:
    """A resume without its summary is weak, so a rejected headline or summary is written again."""
    failed = [r for r in tailored.rejected if r["key"] in ("headline", "summary")]
    if not failed or not tailored.checked_by_model:
        return tailored
    request = {
        "career": for_model(content),
        "target_role": tailored.plan.role,
        "rejected": [{"field": r["key"], "text": r["new"], "problem": r["why"]} for r in failed],
    }
    try:
        opening = provider.complete(
            (PROMPTS / "revise.txt").read_text(), json.dumps(request, ensure_ascii=False), response_model=Opening
        )
    except Exception:  # noqa: BLE001 - the first result is already safe to use, so a failed extra attempt is ignored
        return tailored
    wanted = {r["key"] for r in failed}
    trial = Plan(**{k: v.strip() for k, v in opening.model_dump().items() if k in wanted})
    second = check(trial, content, provider)
    for name in wanted - {r["key"] for r in second.rejected}:
        if text := getattr(second.plan, name):
            setattr(tailored.plan, name, text)
            tailored.rejected = [r for r in tailored.rejected if r["key"] != name]
    return tailored


def _complete(plan: Plan, content: dict, rewrite: bool) -> Plan:
    """Make the plan match the database: real ids only, every job present, newest first, no repeats."""
    chosen = {j.job_id: j for j in plan.jobs}
    jobs = []
    for job in content["jobs"]:
        pick = chosen.get(job["id"], Job(job_id=job["id"]))
        originals = {b["id"]: b["content"] for b in job["bullets"]}
        titles = [job["role"], *job.get("alt_roles", [])]
        if pick.title not in titles:
            pick.title = job["role"]
        kept: list[Bullet] = []
        for bullet in pick.bullets:
            original = originals.get(bullet.id)
            if original is None or any(
                similarity(original, originals[k.id]) > SAME_ACHIEVEMENT or k.id == bullet.id for k in kept
            ):
                continue
            if not rewrite or bullet.text.strip() == original:
                bullet.text = ""
            bullet.text = bullet.text.strip()
            kept.append(bullet)
        pick.bullets = kept
        jobs.append(pick)
    plan.jobs = jobs
    skills = {s["id"] for s in content["skills"] if not is_tool(s)}
    tools = {s["id"] for s in content["skills"] if is_tool(s)}
    volunteer = {v["id"] for v in content["volunteer"]}
    plan.skill_ids = [i for i in dict.fromkeys(plan.skill_ids) if i in skills]
    plan.tool_ids = [i for i in dict.fromkeys(plan.tool_ids) if i in tools]
    plan.volunteer_ids = [i for i in dict.fromkeys(plan.volunteer_ids) if i in volunteer]
    extras = {x["id"] for x in content.get("extras", [])}
    plan.extra_ids = [i for i in dict.fromkeys(plan.extra_ids) if i in extras]
    if not rewrite:
        plan.headline = plan.summary = ""
    return plan


def check(plan: Plan, content: dict, provider: BaseProvider) -> Tailored:
    """Put back the original wording wherever the new wording claims more than the record."""
    career = json.dumps(for_model(content), ensure_ascii=False)
    originals = {b["id"]: b["content"] for j in content["jobs"] for b in j["bullets"]}
    # key -> (new text, what it must be supported by, a function that undoes it)
    claims: dict = {}
    for job, record in zip(plan.jobs, content["jobs"]):
        context = " ".join([record["company"], record["role"], *(b["content"] for b in record["bullets"])])
        for bullet in job.bullets:
            if bullet.text:
                claims[f"b{bullet.id}"] = (bullet.text, originals[bullet.id], context, bullet, "text")
    for field in ("headline", "summary"):
        if getattr(plan, field):
            claims[field] = (getattr(plan, field), "the whole career record", career, plan, field)

    problems: dict[str, list[str]] = {}
    for name, (text, original, context, _, _) in claims.items():
        # numbers must come from this very bullet; names may come from anywhere in the same job
        found = additions(text, context)
        if name == "headline":  # often in title case, so only acronyms count as names there
            found = [p for p in found if p.startswith("number") or sum(c.isupper() for c in p.split(": ")[1]) >= 2]
        if name.startswith("b"):
            found = [p for p in found if p.startswith("name")]
            found += [p for p in additions(text, original) if p.startswith("number")]
        if found:
            problems[name] = found

    to_review = {n: c for n, c in claims.items() if n not in problems}
    checked = True
    if to_review:
        request = {
            "career": json.loads(career),
            "claims": [{"key": n, "original": c[1], "new": c[0]} for n, c in to_review.items()],
        }
        try:
            verdict = provider.complete(
                (PROMPTS / "check.txt").read_text(), json.dumps(request, ensure_ascii=False), response_model=Check
            )
            for item in verdict.problems:
                if item.key in to_review:
                    problems.setdefault(item.key, []).append(item.problem)
        except Exception as e:  # noqa: BLE001 - any failure means the wording is unchecked, so none of it is used
            checked = False
            for name in to_review:
                problems[name] = [f"could not be checked ({type(e).__name__})"]

    rejected = []
    for name, why in problems.items():
        text, original, _, target, field = claims[name]
        fallback = "" if name.startswith("b") else content["profile"].get(name) or ""
        setattr(target, field, fallback)
        rejected.append({"key": name, "new": text, "original": original, "why": "; ".join(why)})
    return Tailored(plan=plan, rejected=rejected, checked_by_model=checked)


def untailored(content: dict) -> Plan:
    """A general resume: everything visible, strongest first, original wording."""
    plan = Plan(
        role="General",
        headline=content["profile"].get("headline") or "",
        summary=content["profile"].get("summary") or "",
        jobs=[Job(job_id=j["id"], bullets=[Bullet(id=b["id"]) for b in j["bullets"]]) for j in content["jobs"]],
        skill_ids=[s["id"] for s in content["skills"]],
        tool_ids=[s["id"] for s in content["skills"]],
        volunteer_ids=[v["id"] for v in content["volunteer"]],
        extra_ids=[x["id"] for x in content.get("extras", [])],
    )
    return _complete(plan, content, rewrite=True)
