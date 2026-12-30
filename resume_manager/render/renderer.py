"""HTML to PDF, sized so the content fills the pages asked for and never spills over."""

import copy
import re
import tempfile
from io import BytesIO
from pathlib import Path

import jinja2
from playwright.sync_api import Error as PlaywrightError
from playwright.sync_api import sync_playwright
from pypdf import PdfReader

from .view import lines_to_find, with_metrics

TEMPLATE_DIR = Path(__file__).parent / "templates"
# Root text size in points, largest that fits wins. Below 8.6 a printed page gets hard to read.
SIZES = [11.2, 11.0, 10.8, 10.6, 10.4, 10.2, 10.0, 9.8, 9.6, 9.4, 9.2, 9.0, 8.8, 8.6]

SIDEBAR_IS_LONGER = """() => {
  const bottom = (tag) => document.querySelector(`${tag} > :last-child`)?.getBoundingClientRect().bottom ?? 0;
  return bottom("aside") > bottom("main");
}"""


class RenderError(RuntimeError):
    pass


def to_html(template: str, view: dict, brand: dict, size: float = 10.0) -> str:
    env = jinja2.Environment(loader=jinja2.FileSystemLoader(TEMPLATE_DIR), autoescape=True, trim_blocks=True)
    env.filters["metrics"] = with_metrics
    env.filters["file_url"] = lambda path: Path(path).as_uri()
    return env.get_template(f"{template}.html.j2").render(**view, brand=brand, style=brand["style"], size=size)


def _trim(view: dict, sidebar_is_longer: bool = False) -> str | None:
    """Drop the least important line left: the last bullet of the oldest job that can spare one.

    When a sidebar is what runs over, dropping bullets would not help, so it gives way instead.
    """
    if sidebar_is_longer:
        for section, spare, name in (("skills", 3, "name"), ("volunteer", 0, "role"), ("extras", 0, "title")):
            if len(view[section]) > spare:
                return f"Left out to fit: {view[section].pop()[name]}"
        if view["skills"]:
            return f"Left out to fit: {view['skills'].pop()['name']}"
    for job in reversed(view["jobs"]):
        if len(job["bullets"]) > 1:
            return f"Left out to fit, from {job['company']}: {job['bullets'].pop()}"
    if view["extras"]:
        return f"Left out to fit: {view['extras'].pop()['title']}"
    if view["volunteer"]:
        return f"Left out to fit: {view['volunteer'].pop()['organization']}"
    for job in reversed(view["jobs"]):
        if job["bullets"]:
            return f"Left out to fit, from {job['company']}: {job['bullets'].pop()}"
    return None


def render(template: str, view: dict, brand: dict, output_path, pages: int = 1) -> list[str]:
    """Write the PDF. Returns notes about anything left out or unreadable by software."""
    view, notes = copy.deepcopy(view), []
    with sync_playwright() as p, tempfile.TemporaryDirectory() as tmp:
        try:
            browser = p.chromium.launch()
        except PlaywrightError as e:
            if "playwright install" in str(e):
                raise RenderError("The PDF browser isn't installed. Run: uv run playwright install chromium") from e
            raise
        page = browser.new_page(viewport={"width": 700, "height": 960})  # the printed width between margins
        page.emulate_media(media="print")

        def pdf_at(size: float) -> bytes:
            source = Path(tmp) / "resume.html"
            source.write_text(to_html(template, view, brand, size))
            page.goto(source.as_uri())
            page.evaluate("document.fonts.ready")
            return page.pdf(format=brand["page"], print_background=True, prefer_css_page_size=True, tagged=True)

        def page_count(pdf: bytes) -> int:
            return len(PdfReader(BytesIO(pdf)).pages)

        while page_count(pdf := pdf_at(SIZES[-1])) > pages:
            dropped = _trim(view, sidebar_is_longer=page.evaluate(SIDEBAR_IS_LONGER))
            if dropped is None:
                raise RenderError(f"This resume can't fit on {pages} page(s), even with every bullet removed.")
            notes.append(dropped)
        for size in SIZES[:-1]:
            if page_count(larger := pdf_at(size)) <= pages:
                pdf = larger
                break
        browser.close()
    Path(output_path).write_bytes(pdf)
    unread = unreadable(output_path, view)
    notes += [f"Hiring software may not read this line: {line}" for line in unread]
    return notes


def unreadable(pdf_path, view: dict) -> list[str]:
    """Lines that don't come back out of the PDF as plain text."""
    flat = lambda text: re.sub(r"\s+", "", text)
    text = flat(" ".join(page.extract_text() for page in PdfReader(pdf_path).pages))
    return [line for line in lines_to_find(view) if flat(line) not in text]
