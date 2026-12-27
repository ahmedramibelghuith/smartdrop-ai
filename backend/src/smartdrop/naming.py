"""Turning a title into a filename that is valid, safe and in the user's style."""

import re
import unicodedata
from pathlib import Path

COMPOUND_EXTENSIONS = (".tar.gz", ".tar.bz2", ".tar.xz", ".tar.zst")
RESERVED = {"con", "prn", "aux", "nul"} | {f"{p}{n}" for p in ("com", "lpt") for n in range(1, 10)}
MAX_STEM = 120

_ILLEGAL = re.compile(r'[<>:"/\\|?*]')


def split_name(name: str) -> tuple[str, str]:
    """Split into stem and extension, treating .tar.gz and friends as one extension."""
    lower = name.lower()
    for compound in COMPOUND_EXTENSIONS:
        if lower.endswith(compound) and len(name) > len(compound):
            return name[: -len(compound)], name[-len(compound) :]
    path = Path(name)
    return path.stem, path.suffix


def clean_stem(stem: str) -> str:
    """Remove everything Windows rejects, plus invisible characters.

    Category C covers control characters and the bidirectional overrides that can
    make "exe.pdf" display as something else.
    """
    text = unicodedata.normalize("NFC", stem)
    text = "".join(" " if c.isspace() else c for c in text)
    text = "".join(c for c in text if not unicodedata.category(c).startswith("C"))
    text = _ILLEGAL.sub(" ", text)
    text = re.sub(r"\s+", " ", text).strip(" .")
    text = text[:MAX_STEM].rstrip(" .")
    if text.split(".")[0].strip().lower() in RESERVED:
        text = f"_{text}"
    return text


def build_name(title: str, extension: str, *, style: str, date: str | None = None) -> str:
    """Format a title in the chosen style. Returns "" when nothing usable is left."""
    stem = clean_stem(title)
    if not stem:
        return ""
    if style in ("snake", "kebab"):
        separator = "_" if style == "snake" else "-"
        words = re.findall(r"\w+", stem.lower().replace("_", " "))
        stem = separator.join(words)
        if not stem:
            return ""
    else:
        separator = " "
    if date and not stem.startswith(date):
        stem = f"{date}{separator}{stem}"
    return clean_stem(stem) + extension


def enforce_extension(requested: str, original: str) -> str:
    """Clean a name typed by the user and keep the file's real extension."""
    extension = split_name(original)[1]
    stem = requested.strip()
    if extension and stem.lower().endswith(extension.lower()):
        stem = stem[: -len(extension)]
    stem = clean_stem(stem)
    if not stem:
        raise ValueError("The filename is empty.")
    return stem + extension


def readable(name: str) -> str:
    """Turn a filename into words: "Q3_budget-final.xlsx" becomes "Q3 budget final"."""
    stem = split_name(name)[0]
    stem = re.sub(r"[_\-.+]+", " ", stem)
    stem = re.sub(r"\s*\(\d+\)$", "", stem)
    return re.sub(r"\s+", " ", stem).strip()
