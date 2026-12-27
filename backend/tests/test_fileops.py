import errno
import os
import sys
from pathlib import Path

import pytest

from smartdrop import fileops
from smartdrop.db import Database
from smartdrop.fileops import FileMover, MoveError


@pytest.fixture
def mover():
    return FileMover(Database(":memory:"))


def move(mover, source, directory, name):
    return mover.move(source, directory, name, batch="b", origin="desktop")


def test_move_and_undo(mover, tmp_path):
    source, target = tmp_path / "a.txt", tmp_path / "out"
    source.write_text("hello")
    target.mkdir()
    final, operation = move(mover, source, target, "b.txt")
    assert final == target / "b.txt" and final.read_text() == "hello" and not source.exists()
    assert mover.undo(operation) == source
    assert source.read_text() == "hello" and not final.exists()
    with pytest.raises(MoveError, match="already undone"):
        mover.undo(operation)


def test_never_overwrites(mover, tmp_path):
    (tmp_path / "out").mkdir()
    (tmp_path / "out/b.txt").write_text("precious")
    source = tmp_path / "a.txt"
    source.write_text("new")
    final, _ = move(mover, source, tmp_path / "out", "b.txt")
    assert final.name == "b (2).txt"
    assert (tmp_path / "out/b.txt").read_text() == "precious"


def test_target_appearing_during_the_move_is_kept(mover, tmp_path, monkeypatch):
    source = tmp_path / "a.txt"
    source.write_text("new")
    real, raced = fileops._relocate, []

    def racing(old: Path, new: Path):
        if not raced:
            raced.append(new)
            new.write_text("precious")
        real(old, new)

    monkeypatch.setattr(fileops, "_relocate", racing)
    final, _ = move(mover, source, tmp_path, "b.txt")
    assert final.name == "b (2).txt" and (tmp_path / "b.txt").read_text() == "precious"


def test_case_only_rename(mover, tmp_path):
    source = tmp_path / "report.txt"
    source.write_text("x")
    final, operation = move(mover, source, tmp_path, "Report.txt")
    assert [p.name for p in tmp_path.iterdir()] == ["Report.txt"] and operation
    mover.undo(operation)
    assert [p.name for p in tmp_path.iterdir()] == ["report.txt"]


def test_same_name_changes_nothing(mover, tmp_path):
    source = tmp_path / "a.txt"
    source.write_text("x")
    assert move(mover, source, tmp_path, "a.txt") == (source, None)


def test_undo_refuses_to_overwrite(mover, tmp_path):
    source = tmp_path / "a.txt"
    source.write_text("one")
    final, operation = move(mover, source, tmp_path, "b.txt")
    source.write_text("two")
    with pytest.raises(MoveError, match="original place"):
        mover.undo(operation)
    assert source.read_text() == "two" and final.read_text() == "one"


def cross_drive(monkeypatch):
    """Make direct renames fail as they do between drives, except for the final step."""
    real = fileops._rename

    def rename(source: Path, target: Path):
        if source.suffix != ".part":
            raise OSError(errno.EXDEV, "different drive")
        real(source, target)

    monkeypatch.setattr(fileops, "_rename", rename)


def test_move_between_drives(mover, tmp_path, monkeypatch):
    cross_drive(monkeypatch)
    (tmp_path / "out").mkdir()
    source = tmp_path / "a.txt"
    source.write_text("hello")
    final, operation = move(mover, source, tmp_path / "out", "b.txt")
    assert final.read_text() == "hello" and not source.exists()
    assert [p.name for p in (tmp_path / "out").iterdir()] == ["b.txt"]
    mover.undo(operation)
    assert source.read_text() == "hello"


def test_failed_copy_between_drives_leaves_the_original(mover, tmp_path, monkeypatch):
    cross_drive(monkeypatch)
    (tmp_path / "out").mkdir()
    source = tmp_path / "a.txt"
    source.write_text("hello")

    def full(_source, target):
        Path(target).write_text("he")
        raise OSError(errno.ENOSPC, "full")

    monkeypatch.setattr(fileops.shutil, "copy2", full)
    with pytest.raises(MoveError, match="full"):
        move(mover, source, tmp_path / "out", "b.txt")
    assert source.read_text() == "hello" and not list((tmp_path / "out").iterdir())


@pytest.mark.skipif(sys.platform != "win32", reason="Windows file locking")
def test_locked_source_is_not_duplicated(mover, tmp_path, monkeypatch):
    cross_drive(monkeypatch)
    (tmp_path / "out").mkdir()
    source = tmp_path / "a.txt"
    source.write_text("hello")
    with source.open(), pytest.raises(MoveError, match="open in another program"):
        move(mover, source, tmp_path / "out", "b.txt")
    assert source.exists() and not list((tmp_path / "out").iterdir())


@pytest.mark.skipif(sys.platform != "win32", reason="NTFS alternate streams")
def test_downloaded_mark_survives_a_drive_change(mover, tmp_path, monkeypatch):
    cross_drive(monkeypatch)
    source = tmp_path / "a.txt"
    source.write_text("hello")
    with open(f"{source}:Zone.Identifier", "w") as stream:
        stream.write("[ZoneTransfer]\nZoneId=3\n")
    final, _ = move(mover, source, tmp_path, "b.txt")
    with open(f"{final}:Zone.Identifier") as stream:
        assert "ZoneId=3" in stream.read()


def test_crash_during_a_move_is_settled_on_restart(tmp_path):
    database = Database(":memory:")
    mover = FileMover(database)
    (tmp_path / "moved.txt").write_text("x")
    (tmp_path / "still-here.txt").write_text("x")
    done = mover._begin("b", None, "desktop", tmp_path / "old.txt", tmp_path / "moved.txt")
    failed = mover._begin("b", None, "desktop", tmp_path / "still-here.txt", tmp_path / "no.txt")
    FileMover(database)
    status = {r["id"]: r["status"] for r in database.rows("SELECT * FROM operations")}
    assert status == {done: "done", failed: "failed"}


def test_missing_destination_and_source(mover, tmp_path):
    with pytest.raises(MoveError, match="no longer exists"):
        move(mover, tmp_path / "none.txt", tmp_path, "b.txt")
    source = tmp_path / "a.txt"
    source.write_text("x")
    with pytest.raises(MoveError, match="destination"):
        move(mover, source, tmp_path / "none", "b.txt")
    assert os.listdir(tmp_path) == ["a.txt"]
