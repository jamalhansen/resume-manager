"""Redraw the small pictures of each look and layout that the web page shows. The person in them is invented."""

import json
import tempfile
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import pypdfium2

from resume_manager.brand import load_brand, presets
from resume_manager.generate.make import LAYOUTS
from resume_manager.generate.tailor import untailored
from resume_manager.render.renderer import render
from resume_manager.render.view import build_view

PACKAGE = Path(__file__).parent.parent / "resume_manager"


def draw(job: tuple[str, str, str]) -> None:
    name, brand, layout = job
    content = json.loads((PACKAGE / "demo.json").read_text())
    with tempfile.TemporaryDirectory() as tmp:
        pdf = Path(tmp) / "r.pdf"
        render(layout, build_view(content, untailored(content)), load_brand(brand), pdf)
        picture = pypdfium2.PdfDocument(pdf)[0].render(scale=0.95).to_pil().convert("RGB")
        picture.save(PACKAGE / "web" / "static" / "looks" / f"{name}.jpg", quality=82, optimize=True)


if __name__ == "__main__":
    jobs = [(name, name, "brand") for name in presets()] + [(f"layout-{x}", "emerald", x) for x in LAYOUTS]
    with ProcessPoolExecutor(3) as pool:
        list(pool.map(draw, jobs))
