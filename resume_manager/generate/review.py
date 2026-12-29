"""The review sheet: every change beside its original, plus how the resume fits the posting."""

from .tailor import Tailored


def review_markdown(tailored: Tailored, content: dict, notes: list[str]) -> str:
    plan = tailored.plan
    originals = {b["id"]: b["content"] for j in content["jobs"] for b in j["bullets"]}
    companies = {j["id"]: j["company"] for j in content["jobs"]}
    title = " at ".join(x for x in (plan.role, plan.company) if x) or "this posting"
    out = [f"# Review: {title}", "", plan.strategy, ""]
    out += ["Edit any wording in `plan.json`, then run `resume-manager render plan.json` to rebuild the PDF.", ""]

    out += ["## Written for this resume", ""]
    if plan.headline or plan.summary:
        out += [f"- **Headline:** {plan.headline or '(none)'}", f"- **Summary:** {plan.summary or '(none)'}", ""]
    else:
        out += ["Nothing. It uses only your own wording.", ""]

    changed = [(j, b) for j in plan.jobs for b in j.bullets if b.text]
    total = sum(len(j.bullets) for j in plan.jobs)
    out += [f"## Reworded bullets ({len(changed)} of {total})", ""]
    for job, bullet in changed:
        out += [
            f"**{companies[job.job_id]}**",
            f"- Yours: {originals[bullet.id]}",
            f"- New: {bullet.text}",
            f"- Why: {bullet.reason or 'not given'}",
            "",
        ]
    if tailored.rejected:
        out += ["## Rejected, so your original was kept", ""]
        for item in tailored.rejected:
            out += [f"- {item['new']}", f"  - {item['why']}"]
        out += [""]
    if notes:
        out += ["## Layout", "", *[f"- {n}" for n in notes], ""]
    if plan.matched:
        out += ["## The posting asks for, and you have", "", *[f"- {m}" for m in plan.matched], ""]
    if plan.missing:
        out += ["## The posting asks for, and your record doesn't show", ""]
        out += [*[f"- {m}" for m in plan.missing], "", "If you do have one of these, add it to your career file.", ""]
    if plan.questions:
        out += ["## Questions to prepare for", ""]
        for q in plan.questions:
            out += [f"- **{q.question}**", f"  - {q.answer_with}"]
        out += [""]
    return "\n".join(out)
