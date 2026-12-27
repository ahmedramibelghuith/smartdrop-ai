"""User settings (JSON file) and the OpenAI key (operating system credential store)."""

import os
from pathlib import Path
from typing import Literal

import keyring
from keyring.errors import KeyringError
from platformdirs import user_documents_path, user_downloads_path
from pydantic import BaseModel, Field

from .paths import data_dir

KEYRING_SERVICE = "SmartDrop AI"
KEYRING_USER = "openai-api-key"


class Settings(BaseModel):
    ai_enabled: bool = True
    model: str = "gpt-5.4-mini"
    roots: list[str] = Field(default_factory=lambda: [str(user_documents_path())])
    downloads_dir: str = Field(default_factory=lambda: str(user_downloads_path()))
    max_depth: int = Field(default=5, ge=1, le=10)
    naming_style: Literal["spaces", "snake", "kebab"] = "spaces"
    date_prefix: bool = False
    language: str = "same as the document"
    instructions: str = Field(default="", max_length=1000)
    watch_downloads: bool = True


def _settings_file() -> Path:
    return data_dir() / "settings.json"


def load_settings() -> Settings:
    file = _settings_file()
    if not file.exists():
        return Settings()
    return Settings.model_validate_json(file.read_text("utf-8"))


def save_settings(settings: Settings) -> None:
    file = _settings_file()
    temporary = file.with_suffix(".tmp")
    temporary.write_text(settings.model_dump_json(indent=2), "utf-8")
    os.replace(temporary, file)


def get_api_key() -> str | None:
    if key := os.environ.get("OPENAI_API_KEY"):
        return key
    try:
        return keyring.get_password(KEYRING_SERVICE, KEYRING_USER)
    except KeyringError:
        return None


def set_api_key(key: str) -> None:
    """Store the key, or delete it when given an empty string."""
    if key:
        keyring.set_password(KEYRING_SERVICE, KEYRING_USER, key)
    elif keyring.get_password(KEYRING_SERVICE, KEYRING_USER):
        keyring.delete_password(KEYRING_SERVICE, KEYRING_USER)
