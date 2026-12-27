import time
from pathlib import Path

import pytest
from PySide6.QtCore import Qt

from smartdrop import client
from smartdrop.desktop import app as app_module
from smartdrop.desktop.review import DESTINATION, NAME, NEW_NAME, STATUS
from smartdrop.engine import ApplyItem


@pytest.fixture(scope="module")
def application():
    return app_module.create_application(["test"])


@pytest.fixture
def window(application, engine, monkeypatch):
    """The real window, with service calls routed straight to a test engine."""

    def call(method, route, body=None, *, timeout=0):
        match method, route:
            case "GET", "/settings":
                return engine.settings.model_dump()
            case "GET", "/api-key":
                return {"configured": False, "from_environment": False}
            case "GET", "/health":
                return engine.status()
            case "GET", "/history":
                return [entry.model_dump() for entry in engine.history()]
            case "POST", "/files":
                files, truncated = engine.list_files(Path(body["folder"]), body["recursive"])
                return {"files": [str(f) for f in files], "truncated": truncated}
            case "POST", "/analyze":
                return engine.analyze(Path(body["path"])).model_dump()
            case "POST", "/apply":
                items = [ApplyItem(**item) for item in body["items"]]
                return [r.model_dump() for r in engine.apply(items, "desktop")]
            case "POST", "/undo-batch":
                return [r.model_dump() for r in engine.undo_batch(body["batch"])]
        raise AssertionError(f"unexpected call {method} {route}")

    monkeypatch.setattr(client, "call", call)
    window = app_module.MainWindow()
    window.show()
    yield window
    window.close()


def wait(application, condition, seconds=15):
    deadline = time.monotonic() + seconds
    while not condition():
        assert time.monotonic() < deadline, "timed out"
        application.processEvents()
        time.sleep(0.005)


def test_organize_edit_apply_and_undo(application, window, world):
    downloads = world / "Downloads"
    (downloads / "scan1.txt").write_text("Acme invoice for March")
    (downloads / "scan2.txt").write_text("Acme invoice for April")
    wait(application, lambda: window.organize.picker.path() == str(downloads))

    page, review = window.organize, window.organize.review
    page.load()
    wait(application, lambda: review.table.rowCount() == 2)
    review.analyze()
    wait(application, lambda: not review._outstanding and len(review._analyses) == 2)
    assert review.table.item(0, NEW_NAME).text() == "Acme invoice for March.txt"
    assert "Invoices" in review.table.cellWidget(0, DESTINATION).currentText()

    review.table.item(0, NEW_NAME).setText("March.txt")
    review.table.item(0, NAME).setCheckState(Qt.CheckState.Checked)
    review.table.item(1, NAME).setCheckState(Qt.CheckState.Unchecked)
    assert review.apply_button.text() == "Apply checked (1)"
    review.apply()
    wait(application, lambda: review.table.rowCount() == 1)
    assert (world / "Documents/Finance/Invoices/March.txt").exists()
    assert (downloads / "scan2.txt").exists()

    window.navigation.setCurrentRow(3)
    history = window.history
    wait(application, lambda: history.table.rowCount() == 1)
    history.table.selectRow(0)
    history.undo_batch()
    wait(application, lambda: (downloads / "scan1.txt").exists())


def test_failed_analysis_is_shown(application, window, world):
    review = window.organize.review
    review.add_files([str(world / "missing.txt")])
    review.analyze()
    wait(application, lambda: not review._outstanding)
    assert review.table.item(0, STATUS).text() == "Failed"
    assert not review.apply_button.isEnabled()


def test_new_download_appears(application, window, world):
    wait(application, lambda: window.downloads._watcher is not None)
    (world / "Downloads/new.txt").write_text("hello")
    wait(application, lambda: window.downloads.review.table.rowCount() == 1)
    assert window.navigation.item(1).text() == "Downloads (1)"
