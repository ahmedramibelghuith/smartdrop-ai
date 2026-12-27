"""Extraction, folder scanning, duplicates and the download watcher."""

import time
import zipfile

import docx
import openpyxl
import pptx
import pymupdf
import pytest

from smartdrop import extract as extract_module
from smartdrop.duplicates import find_duplicates
from smartdrop.extract import extract
from smartdrop.folders import list_files, scan_folders
from smartdrop.watcher import DownloadWatcher


def make_pdf(path, text, title=""):
    document = pymupdf.open()
    document.new_page().insert_text((72, 72), text)
    document.set_metadata({"title": title})
    document.save(path)
    document.close()


def test_extracts_each_format(tmp_path):
    make_pdf(tmp_path / "a.pdf", "Planning with agents", "Agent Paper")
    document = docx.Document()
    document.add_paragraph("Rental agreement")
    document.save(tmp_path / "a.docx")
    deck = pptx.Presentation()
    deck.slides.add_slide(deck.slide_layouts[0]).shapes.title.text = "Launch plan"
    deck.save(tmp_path / "a.pptx")
    book = openpyxl.Workbook()
    book.active.append(["Month", "Revenue"])
    book.save(tmp_path / "a.xlsx")
    (tmp_path / "a.html").write_text(
        "<title>Soup</title><script>var hidden</script><p>Boil water</p>"
    )
    (tmp_path / "a.txt").write_text("plain", "utf-16")
    with zipfile.ZipFile(tmp_path / "a.zip", "w") as archive:
        archive.writestr("photos/beach.jpg", "x")

    pdf, page = extract(tmp_path / "a.pdf"), extract(tmp_path / "a.html")
    assert "Planning with agents" in pdf.text and pdf.title == "Agent Paper"
    assert page.text == "Boil water" and page.title == "Soup"
    assert "Rental agreement" in extract(tmp_path / "a.docx").text
    assert "Launch plan" in extract(tmp_path / "a.pptx").text
    assert "Month | Revenue" in extract(tmp_path / "a.xlsx").text
    assert extract(tmp_path / "a.txt").text == "plain"
    assert "photos/beach.jpg" in extract(tmp_path / "a.zip").text


@pytest.mark.parametrize("name", ["a.pdf", "a.docx", "a.xlsx", "a.pptx", "a.zip", "a.bin"])
def test_damaged_files_give_no_text(tmp_path, name):
    (tmp_path / name).write_bytes(b"\x00garbage" * 50)
    assert extract(tmp_path / name).text == ""


def test_oversized_office_archive_is_refused(tmp_path, monkeypatch):
    document = docx.Document()
    document.add_paragraph("text")
    document.save(tmp_path / "a.docx")
    monkeypatch.setattr(extract_module, "MAX_UNPACKED", 100)
    assert extract(tmp_path / "a.docx").text == ""


def test_folder_scan_skips_projects_and_hidden(tmp_path):
    for folder in ("Docs/Deep/Deeper", "app/src", ".secret", "node_modules/x"):
        (tmp_path / folder).mkdir(parents=True)
    (tmp_path / "app/package.json").write_text("{}")
    labels = {f.label.removeprefix(tmp_path.name).strip("/") for f in scan_folders([str(tmp_path)], 2)}
    assert labels == {"Docs", "Docs/Deep"}
    # A root without subfolders is itself a possible destination.
    assert [f.path for f in scan_folders([str(tmp_path / "Docs/Deep/Deeper")], 2)] == [
        str(tmp_path / "Docs/Deep/Deeper")
    ]


def test_list_files(tmp_path):
    (tmp_path / "project/.git").mkdir(parents=True)
    (tmp_path / "sub").mkdir()
    for name in ("a.txt", "b.crdownload", ".hidden", "~$open.docx", "sub/c.txt", "project/d.txt"):
        (tmp_path / name).write_text("x")
    names = lambda recursive, limit=99: [p.name for p in list_files(tmp_path, recursive=recursive, limit=limit)[0]]
    assert names(False) == ["a.txt"]
    assert names(True) == ["a.txt", "c.txt"]
    assert list_files(tmp_path, recursive=True, limit=1)[1] is True


def test_duplicates_compare_whole_content(tmp_path):
    head = b"x" * (64 * 1024)
    files = {"a": head + b"1", "b": head + b"1", "c": head + b"2", "e1": b"", "e2": b""}
    for name, content in files.items():
        (tmp_path / name).write_bytes(content)
    groups = find_duplicates(tmp_path.iterdir())
    assert [sorted(p.name for p in group) for group in groups] == [["a", "b"]]


def test_watcher_reports_finished_downloads_once(tmp_path):
    seen = []
    watcher = DownloadWatcher(tmp_path, lambda path: seen.append(path.name), settle=0.3)
    watcher.start()
    try:
        partial = tmp_path / "paper.pdf.crdownload"
        partial.write_text("half")
        time.sleep(0.6)
        assert seen == []
        partial.write_text("whole")
        partial.rename(tmp_path / "paper.pdf")
        (tmp_path / "direct.txt").write_text("x")
        deadline = time.monotonic() + 8
        while len(seen) < 2 and time.monotonic() < deadline:
            time.sleep(0.05)
        time.sleep(0.6)
    finally:
        watcher.stop()
    assert sorted(seen) == ["direct.txt", "paper.pdf"]
