"""Turn a career and a plan into exactly what a template prints."""

import re

from markupsafe import Markup, escape

from ..generate.tailor import Plan

MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]
METRIC = re.compile(
    r"\$\d[\d,.]*\s*(?:million|billion|thousand|[KMB]\b)?\+?|\d[\d,.]*(?:%|\+)|\d{1,3}(?:,\d{3})+|\d[\d,.]*\s*(?:million|billion)|\b\d[\d,]*x\b"
)


def nice_date(text: str | None) -> str:
    if not text:
        return "Present"
    year, _, month = text.partition("-")
    return f"{MONTHS[int(month) - 1]} {year}" if month else year


def with_metrics(text: str) -> Markup:
    """The text with its numbers marked, so a skimming reader sees them first."""
    out, last = Markup(""), 0
    for match in METRIC.finditer(text):
        out += escape(text[last : match.start()]) + Markup("<b>") + escape(match.group()) + Markup("</b>")
        last = match.end()
    return out + escape(text[last:])


def keep_together(text: str) -> str:
    """No line break inside '$2 million'."""
    return re.sub(r"(\d) (million|billion|thousand)", "\\1\u00a0\\2", text)


def short_link(url: str) -> str:
    return re.sub(r"^(https?://)?(www\.)?", "", url).rstrip("/")


def build_view(content: dict, plan: Plan) -> dict:
    profile = content["profile"]
    contacts = [{"text": profile[f]} for f in ("location", "phone") if profile.get(f)]
    if profile.get("email"):
        contacts.append({"text": profile["email"], "href": f"mailto:{profile['email']}"})
    for field in ("linkedin", "github", "website"):
        if profile.get(field):
            text = short_link(profile[field])
            contacts.append({"text": text, "href": f"https://{text}"})

    records = {j["id"]: j for j in content["jobs"]}
    jobs = []
    for pick in plan.jobs:
        record = records[pick.job_id]
        originals = {b["id"]: b["content"] for b in record["bullets"]}
        jobs.append(
            {
                "title": pick.title or record["role"],
                "company": record["company"],
                "location": record.get("location") or "",
                "dates": f"{nice_date(record['start_date'])} – {nice_date(record['end_date'])}",
                "bullets": [keep_together((b.text or originals[b.id]).strip().rstrip(".")) for b in pick.bullets],
            }
        )
    by_id = {table: {r["id"]: r for r in content.get(table, [])} for table in ("skills", "volunteer", "extras")}
    return {
        "name": profile.get("name") or "",
        "headline": plan.headline,
        "summary": keep_together(plan.summary),
        "contacts": contacts,
        "jobs": jobs,
        "skills": [by_id["skills"][i] for i in plan.skill_ids],
        "tools": [by_id["skills"][i]["name"] for i in plan.tool_ids],
        "education": [e for e in content["education"] if not e["is_certification"]],
        "certifications": [e for e in content["education"] if e["is_certification"]],
        "volunteer": [by_id["volunteer"][i] for i in plan.volunteer_ids],
        "extras": [by_id["extras"][i] for i in plan.extra_ids],
    }


def lines_to_find(view: dict) -> list[str]:
    """Text that hiring software has to be able to read back out of the PDF."""
    lines = [view["name"], view["headline"], view["summary"], *(c["text"] for c in view["contacts"])]
    for job in view["jobs"]:
        lines += [job["title"], job["company"], job["dates"], *job["bullets"]]
    lines += [s["name"] for s in view["skills"]]
    lines += view["tools"]
    lines += [e["institution"] for e in view["education"] + view["certifications"]]
    lines += [v["organization"] for v in view["volunteer"]]
    lines += [x["title"] for x in view["extras"]]
    return [line for line in lines if line]
