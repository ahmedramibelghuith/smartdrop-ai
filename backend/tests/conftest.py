import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ["HF_HUB_OFFLINE"] = "1"  # Tests must never download the language model.

import pytest

from smartdrop import engine as engine_module
from smartdrop.config import Settings
from smartdrop.db import Database
from smartdrop.engine import Engine


@pytest.fixture(autouse=True)
def isolated(tmp_path_factory, monkeypatch):
    """Keep tests away from the real settings, database and saved API key."""
    monkeypatch.setenv("SMARTDROP_HOME", str(tmp_path_factory.mktemp("home")))
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    monkeypatch.setattr(engine_module, "get_api_key", lambda: None)


@pytest.fixture
def world(tmp_path):
    """A small documents tree and a downloads folder."""
    for folder in ("AI/Research", "AI/Agents", "University", "Finance/Invoices", "Recipes"):
        (tmp_path / "Documents" / folder).mkdir(parents=True)
    (tmp_path / "Documents/Finance/Invoices/Invoice Acme March.txt").write_text("x")
    (tmp_path / "Downloads").mkdir()
    return tmp_path


@pytest.fixture
def engine(world):
    settings = Settings(
        roots=[str(world / "Documents")], downloads_dir=str(world / "Downloads")
    )
    database = Database(":memory:")
    yield Engine(database, settings)
    database.close()
