"""The local HTTP service. One process owns the engine; the app and browser both call it.

It listens on 127.0.0.1 only, on a random port, and every request needs the token that is
written to service.json in the user's own data folder. Web pages cannot read that file.
"""

import json
import logging
import os
import secrets
import socket
import threading
import time
import uuid
from contextlib import suppress
from logging.handlers import RotatingFileHandler
from pathlib import Path
from typing import Annotated

import uvicorn
from fastapi import Depends, FastAPI, Header, HTTPException, Request
from fastapi.middleware.trustedhost import TrustedHostMiddleware
from fastapi.responses import JSONResponse
from pydantic import BaseModel, SecretStr

from . import __version__, ai
from .config import Settings, get_api_key, set_api_key
from .engine import Analysis, ApplyItem, ApplyResult, Engine, HistoryEntry, Origin
from .fileops import MoveError
from .paths import data_dir

IDLE_SHUTDOWN = 30 * 60


class AnalyzeRequest(BaseModel):
    path: str
    source: str = ""


class ApplyRequest(BaseModel):
    items: list[ApplyItem]
    origin: Origin = "desktop"


class UndoRequest(BaseModel):
    op_id: int
    origin: Origin = "desktop"


class BatchRequest(BaseModel):
    batch: str


class ScanRequest(BaseModel):
    folder: str
    recursive: bool = False


class DuplicateGroup(BaseModel):
    keep: str
    extras: list[str]


class SetAsideRequest(BaseModel):
    folder: str
    groups: list[DuplicateGroup]


class KeyRequest(BaseModel):
    key: SecretStr


def _folder(path: str) -> Path:
    folder = Path(path)
    if not folder.is_absolute() or not folder.is_dir():
        raise MoveError("That folder does not exist.")
    return folder


def create_app(engine: Engine, token: str, on_shutdown=lambda: None) -> FastAPI:
    def authorise(x_smartdrop_token: Annotated[str, Header()] = "") -> None:
        if not secrets.compare_digest(x_smartdrop_token.encode(), token.encode()):
            raise HTTPException(401, "Missing or wrong token.")

    app = FastAPI(
        title="SmartDrop AI",
        version=__version__,
        dependencies=[Depends(authorise)],
        docs_url=None,
        redoc_url=None,
        openapi_url=None,
    )
    # Rejects DNS rebinding, where a web page points its own domain at 127.0.0.1.
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=["127.0.0.1"])
    app.state.last_request = time.monotonic()
    app.state.active = 0

    @app.middleware("http")
    async def track_activity(request: Request, call_next):
        app.state.active += 1
        try:
            return await call_next(request)
        finally:
            app.state.active -= 1
            app.state.last_request = time.monotonic()

    @app.exception_handler(MoveError)
    async def refused(_request: Request, error: MoveError):
        return JSONResponse({"detail": str(error)}, 409)

    @app.get("/health")
    def health() -> dict:
        return {"version": __version__, **engine.status()}

    @app.post("/analyze")
    def analyze(request: AnalyzeRequest) -> Analysis:
        return engine.analyze(Path(request.path), request.source)

    @app.post("/apply")
    def apply(request: ApplyRequest) -> list[ApplyResult]:
        return engine.apply(request.items, request.origin)

    @app.get("/history")
    def history() -> list[HistoryEntry]:
        return engine.history()

    @app.post("/undo")
    def undo(request: UndoRequest) -> dict:
        return {"path": str(engine.undo(request.op_id, request.origin))}

    @app.post("/undo-batch")
    def undo_batch(request: BatchRequest) -> list[ApplyResult]:
        return engine.undo_batch(request.batch)

    @app.post("/files")
    def files(request: ScanRequest) -> dict:
        found, truncated = engine.list_files(_folder(request.folder), request.recursive)
        return {"files": [str(path) for path in found], "truncated": truncated}

    @app.post("/duplicates")
    def duplicates(request: ScanRequest) -> dict:
        groups, truncated = engine.duplicates(_folder(request.folder))
        return {"groups": [[str(p) for p in group] for group in groups], "truncated": truncated}

    @app.post("/duplicates/set-aside")
    def set_aside(request: SetAsideRequest) -> list[ApplyResult]:
        folder, batch = _folder(request.folder), uuid.uuid4().hex
        return [
            result
            for group in request.groups
            for result in engine.set_aside(
                folder, Path(group.keep), [Path(extra) for extra in group.extras], batch
            )
        ]

    @app.get("/settings")
    def read_settings() -> Settings:
        return engine.settings

    @app.put("/settings")
    def write_settings(settings: Settings) -> dict:
        engine.update_settings(settings)
        return engine.status()

    @app.get("/api-key")
    def key_status() -> dict:
        return {
            "configured": bool(get_api_key()),
            "from_environment": bool(os.environ.get("OPENAI_API_KEY")),
        }

    @app.put("/api-key")
    def write_key(request: KeyRequest) -> dict:
        set_api_key(request.key.get_secret_value().strip())
        return key_status()

    @app.post("/api-key/test")
    def test_key() -> dict:
        key = get_api_key()
        if not key:
            return {"ok": False, "error": "No API key is saved."}
        try:
            ai.check_connection(engine.settings, key)
        except ai.AIError as error:
            return {"ok": False, "error": str(error)}
        return {"ok": True, "error": None}

    @app.post("/folders/refresh")
    def refresh_folders() -> dict:
        engine.refresh_index()
        return engine.status()

    @app.post("/learning/forget")
    def forget_learning() -> dict:
        engine.forget_learning()
        return {"ok": True}

    @app.post("/shutdown")
    def shutdown() -> dict:
        on_shutdown()
        return {"ok": True}

    return app


def _single_instance():
    """Hold an exclusive lock for the life of the process, or return None if it is taken."""
    file = (data_dir() / "service.lock").open("a+b")
    try:
        if os.name == "nt":
            import msvcrt

            file.seek(0)
            msvcrt.locking(file.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl

            fcntl.flock(file, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        file.close()
        return None
    return file


def _write_state(port: int, token: str) -> Path:
    state = data_dir() / "service.json"
    temporary = state.with_suffix(".tmp")
    temporary.unlink(missing_ok=True)
    descriptor = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(descriptor, "w") as file:
        json.dump({"port": port, "token": token, "pid": os.getpid()}, file)
    os.replace(temporary, state)
    return state


def main() -> None:
    handler = RotatingFileHandler(
        data_dir() / "service.log", maxBytes=1_000_000, backupCount=2, encoding="utf-8"
    )
    logging.basicConfig(
        level=logging.INFO, handlers=[handler], format="%(asctime)s %(levelname)s %(message)s"
    )
    for noisy in ("httpx", "sentence_transformers", "huggingface_hub"):
        logging.getLogger(noisy).setLevel(logging.WARNING)

    lock = _single_instance()
    if lock is None:
        return

    token = secrets.token_urlsafe(32)
    engine = Engine()
    listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    listener.bind(("127.0.0.1", 0))

    def stop() -> None:
        server.should_exit = True

    app = create_app(engine, token, stop)
    server = uvicorn.Server(uvicorn.Config(app, log_config=None, access_log=False))

    def stop_when_idle() -> None:
        while not server.should_exit:
            time.sleep(30)
            idle = time.monotonic() - app.state.last_request
            if app.state.active == 0 and idle > IDLE_SHUTDOWN:
                stop()

    threading.Thread(target=stop_when_idle, daemon=True, name="idle").start()
    engine.start()
    state = _write_state(listener.getsockname()[1], token)
    try:
        server.run(sockets=[listener])
    finally:
        with suppress(OSError):
            state.unlink()
        engine.db.close()
        lock.close()


if __name__ == "__main__":
    main()
