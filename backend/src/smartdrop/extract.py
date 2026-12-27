"""Reading a short text excerpt from a file. Never raises for unreadable content."""

import logging
import zipfile
from dataclasses import dataclass
from html.parser import HTMLParser
from pathlib import Path

from .naming import split_name

log = logging.getLogger(__name__)

EXCERPT = 6000
MAX_UNPACKED = 200 * 1024 * 1024

TEXT = {
    ".txt", ".md", ".rst", ".csv", ".tsv", ".json", ".xml", ".yaml", ".yml", ".toml", ".ini",
    ".log", ".tex", ".bib", ".srt", ".py", ".js", ".ts", ".java", ".c", ".cpp", ".cs", ".go",
    ".rs", ".sql", ".sh", ".ps1", ".ipynb", ".eml", ".ics",
}  # fmt: skip

CATEGORIES = {
    "Image": {".png", ".jpg", ".jpeg", ".gif", ".webp", ".bmp", ".svg", ".heic", ".tiff"},
    "Video": {".mp4", ".mkv", ".mov", ".avi", ".webm"},
    "Audio": {".mp3", ".wav", ".flac", ".m4a", ".ogg"},
    "Archive": {".zip", ".rar", ".7z", ".gz", ".tar", ".tar.gz", ".tar.bz2", ".tar.xz"},
    "Installer": {".exe", ".msi", ".dmg", ".deb", ".rpm", ".apk", ".msix"},
    "Spreadsheet": {".xlsx", ".xlsm", ".xls", ".csv", ".tsv", ".ods"},
    "Presentation": {".pptx", ".ppt", ".odp"},
    "Document": {".pdf", ".docx", ".doc", ".odt", ".rtf", ".txt", ".md", ".epub", ".html"},
    "Code": {".py", ".js", ".ts", ".java", ".c", ".cpp", ".cs", ".go", ".rs", ".sql", ".ipynb"},
}


@dataclass(frozen=True)
class Content:
    text: str = ""
    title: str = ""


def category_of(name: str) -> str:
    extension = split_name(name)[1].lower()
    return next((label for label, group in CATEGORIES.items() if extension in group), "Other")


def extract(path: Path) -> Content:
    extension = split_name(path.name)[1].lower()
    reader = _READERS.get(extension) or (_read_text if extension in TEXT else None)
    if reader is None:
        return Content()
    try:
        content = reader(path)
    except Exception as error:  # Parsers raise anything on damaged or encrypted files.
        log.info("No text from %s file: %s", extension, type(error).__name__)
        return Content()
    return Content(content.text[:EXCERPT].strip(), " ".join(content.title.split())[:200])


def _read_text(path: Path) -> Content:
    with path.open("rb") as file:
        raw = file.read(EXCERPT * 4)
    if raw.startswith((b"\xff\xfe", b"\xfe\xff")):
        return Content(raw.decode("utf-16", "replace"))
    return Content(raw.decode("utf-8-sig", "replace"))


class _HtmlText(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.title = ""
        self.parts: list[str] = []
        self._stack: list[str] = []

    def handle_starttag(self, tag: str, attrs: list) -> None:
        if tag in ("title", "script", "style"):
            self._stack.append(tag)

    def handle_endtag(self, tag: str) -> None:
        if self._stack and self._stack[-1] == tag:
            self._stack.pop()

    def handle_data(self, data: str) -> None:
        if not self._stack:
            if data.strip():
                self.parts.append(data.strip())
        elif self._stack[-1] == "title":
            self.title += data


def _read_html(path: Path) -> Content:
    with path.open("rb") as file:
        markup = file.read(512 * 1024).decode("utf-8", "replace")
    parser = _HtmlText()
    parser.feed(markup)
    return Content("\n".join(parser.parts), parser.title)


def _read_pdf(path: Path) -> Content:
    import pymupdf

    with pymupdf.open(path) as document:
        if document.needs_pass:
            return Content()
        text = "\n".join(document[i].get_text() for i in range(min(3, document.page_count)))
        return Content(text, (document.metadata or {}).get("title") or "")


def _check_archive(path: Path) -> None:
    """Refuse Office files that unpack to an unreasonable size."""
    with zipfile.ZipFile(path) as archive:
        if sum(entry.file_size for entry in archive.infolist()) > MAX_UNPACKED:
            raise ValueError("archive too large")


def _read_docx(path: Path) -> Content:
    import docx

    _check_archive(path)
    document = docx.Document(str(path))
    parts = [p.text for p in document.paragraphs[:200] if p.text.strip()]
    for table in document.tables[:3]:
        parts += [" | ".join(cell.text for cell in row.cells) for row in table.rows[:10]]
    return Content("\n".join(parts), document.core_properties.title or "")


def _read_pptx(path: Path) -> Content:
    from pptx import Presentation

    _check_archive(path)
    deck = Presentation(str(path))
    parts = [
        shape.text_frame.text
        for slide in list(deck.slides)[:8]
        for shape in slide.shapes
        if shape.has_text_frame and shape.text_frame.text.strip()
    ]
    return Content("\n".join(parts), deck.core_properties.title or "")


def _read_xlsx(path: Path) -> Content:
    from openpyxl import load_workbook

    _check_archive(path)
    book = load_workbook(path, read_only=True, data_only=True)
    try:
        parts = []
        for sheet in book.worksheets[:4]:
            parts.append(f"Sheet: {sheet.title}")
            for row in sheet.iter_rows(max_row=15, max_col=15, values_only=True):
                if cells := [str(value) for value in row if value is not None]:
                    parts.append(" | ".join(cells))
        return Content("\n".join(parts), book.properties.title or "")
    finally:
        book.close()


def _read_zip(path: Path) -> Content:
    with zipfile.ZipFile(path) as archive:
        return Content("Archive contents:\n" + "\n".join(archive.namelist()[:80]))


_READERS = {
    ".pdf": _read_pdf,
    ".docx": _read_docx,
    ".pptx": _read_pptx,
    ".xlsx": _read_xlsx,
    ".xlsm": _read_xlsx,
    ".html": _read_html,
    ".htm": _read_html,
    ".zip": _read_zip,
}
