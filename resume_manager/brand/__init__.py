"""Brand files: colors, fonts, header and heading styles, and page size for every template."""

import os
from pathlib import Path

import yaml

PRESETS = Path(__file__).parent / "presets"
DEFAULT = "emerald"
CHOICES = {
    "header": ("bar", "rule", "band"),
    "headings": ("caps", "plain"),
    "marker": ("square", "round", "dash"),
}


def presets() -> dict[str, str]:
    """Name and description of every ready-made brand, the default first."""
    names = sorted((p.stem for p in PRESETS.glob("*.yaml")), key=lambda n: (n != DEFAULT, n))
    return {n: yaml.safe_load((PRESETS / f"{n}.yaml").read_text())["description"] for n in names}


def load_brand(choice: str | None = None) -> dict:
    """A preset by name or a brand file by path; falls back to $RESUME_MANAGER_BRAND, then the default.

    A file only needs the values it changes. It starts from the default, or from `base: some-preset`.
    """
    choice = choice or os.getenv("RESUME_MANAGER_BRAND") or DEFAULT
    if (PRESETS / f"{choice}.yaml").exists():
        brand = _read(PRESETS / f"{choice}.yaml")
    elif (path := Path(choice).expanduser()).is_file():
        custom = _read(path)
        brand = load_brand(custom.pop("base", DEFAULT))
        for key, value in custom.items():
            brand[key] = {**brand[key], **value} if isinstance(brand.get(key), dict) else value
    else:
        raise ValueError(f"No brand called {choice!r}. Choose {', '.join(presets())}, or give the path to a file.")
    if brand["page"] not in ("Letter", "A4"):
        raise ValueError(f"page must be Letter or A4, not {brand['page']!r}")
    for key, allowed in CHOICES.items():
        if brand["style"][key] not in allowed:
            raise ValueError(f"{key} must be one of {', '.join(allowed)}, not {brand['style'][key]!r}")
    return brand


def _read(path: Path) -> dict:
    data = yaml.safe_load(path.read_text()) or {}
    for font in data.get("fonts", {}).values():
        if font.get("file"):
            font["file"] = (path.parent / Path(font["file"]).expanduser()).resolve()
            if not font["file"].exists():
                raise ValueError(f"Font file not found: {font['file']}")
    return data
