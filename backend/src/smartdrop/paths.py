"""Where SmartDrop keeps its own data."""

import os
from pathlib import Path

from platformdirs import user_data_path


def data_dir() -> Path:
    override = os.environ.get("SMARTDROP_HOME")
    path = Path(override) if override else user_data_path("SmartDrop", appauthor=False)
    path.mkdir(parents=True, exist_ok=True)
    return path
