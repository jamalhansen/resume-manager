import json
from pathlib import Path

import pytest
from pypdf import PdfReader

from resume_manager.brand import load_brand, presets
from resume_manager.generate.tailor import untailored
from resume_manager.render.renderer import render, to_html, unreadable
from resume_manager.render.view import build_view, nice_date, with_metrics

TEMPLATES = ["brand", "executive", "compact"]


@pytest.fixture
def view():
    content = json.loads((Path("resume_manager") / "demo.json").read_text())
    return build_view(content, untailored(content))


@pytest.mark.parametrize("template", TEMPLATES)
def test_pdf_is_one_letter_page_that_software_can_read(template, view, tmp_path):
    out = tmp_path / "r.pdf"
    assert render(template, view, load_brand(), out) == []
    pages = PdfReader(out).pages
    assert len(pages) == 1
    assert [round(x) for x in pages[0].mediabox[2:]] == [612, 792]
    assert unreadable(out, view) == []


def test_too_much_content_is_trimmed_and_reported(view, tmp_path):
    for job in view["jobs"]:
        job["bullets"] = [f"{b} number {i}" for i in range(8) for b in job["bullets"]]
    total = sum(len(j["bullets"]) for j in view["jobs"])
    notes = render("compact", view, load_brand(), tmp_path / "r.pdf")
    assert len(PdfReader(tmp_path / "r.pdf").pages) == 1
    assert notes and all(n.startswith("Left out to fit") for n in notes)
    assert sum(len(j["bullets"]) for j in view["jobs"]) == total  # the caller's data is untouched
    assert not any("Director" in n for n in notes[:3])  # oldest jobs give way first


def test_a_long_sidebar_gives_way_instead_of_the_jobs(view, tmp_path):
    bullets = [list(j["bullets"]) for j in view["jobs"]]
    view["certifications"] = [{"degree": f"Certificate {i}", "institution": "Org", "year": "2024"} for i in range(9)]
    notes = render("brand", view, load_brand(), tmp_path / "r.pdf")
    text = "".join(PdfReader(tmp_path / "r.pdf").pages[0].extract_text().split())
    assert len(PdfReader(tmp_path / "r.pdf").pages) == 1 and notes
    assert all("".join(b.split()) in text for job in bullets for b in job)


def test_brand_file_changes_colors_and_page(tmp_path, view):
    (tmp_path / "b.yaml").write_text('colors: {accent: "#ff0000"}\npage: A4\n')
    brand = load_brand(str(tmp_path / "b.yaml"))
    html = to_html("brand", view, brand)
    assert "#ff0000" in html and "#047857" in html  # the rest of the default brand is kept
    assert "size: A4" in html


@pytest.mark.parametrize("text", ["page: Legal", "fonts: {body: {family: X, file: nope.ttf}}"])
def test_bad_brand_file_is_reported(tmp_path, text):
    (tmp_path / "b.yaml").write_text(text)
    with pytest.raises(ValueError):
        load_brand(str(tmp_path / "b.yaml"))


def test_text_is_escaped_and_numbers_marked():
    assert with_metrics("<i> saved $2 million, 75% & 1,200") == (
        "&lt;i&gt; saved <b>$2 million</b>, <b>75%</b> &amp; <b>1,200</b>"
    )
    assert nice_date("2019-12") == "Dec 2019"
    assert nice_date(None) == "Present"


def _contrast(a: str, b: str) -> float:
    def light(color):
        parts = [int(color[i : i + 2], 16) / 255 for i in (1, 3, 5)]
        r, g, b = (c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4 for c in parts)
        return 0.2126 * r + 0.7152 * g + 0.0722 * b

    high, low = sorted((light(a), light(b)), reverse=True)
    return (high + 0.05) / (low + 0.05)


@pytest.mark.parametrize("name", presets())
def test_every_preset_is_legible_and_readable_by_software(name, view, tmp_path):
    brand = load_brand(name)
    for color in ("ink", "muted", "accent_text"):
        assert _contrast(brand["colors"][color], "#ffffff") >= 4.5, color
    assert render("brand", view, brand, tmp_path / "r.pdf") == []
    assert len(PdfReader(tmp_path / "r.pdf").pages) == 1


def test_brand_file_can_start_from_another_preset(tmp_path):
    (tmp_path / "b.yaml").write_text('base: ledger\ncolors: {accent: "#ff0000"}\n')
    brand = load_brand(str(tmp_path / "b.yaml"))
    assert brand["fonts"]["heading"]["family"] == "Source Serif 4"
    assert brand["colors"]["accent"] == "#ff0000"
