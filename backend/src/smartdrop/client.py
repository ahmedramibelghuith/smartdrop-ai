"""Calling the local service, and starting it when it is not running.

Uses only the standard library so the native messaging host starts quickly.
"""

import json
import os
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

from .paths import data_dir

START_TIMEOUT = 45


class ServiceError(Exception):
    """The service refused a request or could not be reached."""


# Never send local requests through a system proxy.
_opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))


def launch(module: str) -> None:
    """Start a SmartDrop module that outlives this process."""
    executable = Path(sys.executable)
    options: dict = {"start_new_session": True}
    flags = [0]
    if os.name == "nt":
        windowless = executable.with_name("pythonw.exe")
        executable = windowless if windowless.exists() else executable
        base = subprocess.CREATE_NEW_PROCESS_GROUP | subprocess.DETACHED_PROCESS
        # Browsers may end a native host's whole job, so leave the job when that is allowed.
        flags = [base | subprocess.CREATE_BREAKAWAY_FROM_JOB, base]
        options = {}
    for attempt, flag in enumerate(flags):
        try:
            subprocess.Popen(
                [str(executable), "-m", module],
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                cwd=str(data_dir()),
                creationflags=flag,
                **options,
            )
            return
        except PermissionError:
            if attempt == len(flags) - 1:
                raise


def _send(method: str, route: str, body: object, timeout: float) -> object:
    state = json.loads((data_dir() / "service.json").read_text("utf-8"))
    request = urllib.request.Request(
        f"http://127.0.0.1:{state['port']}{route}",
        method=method,
        data=None if body is None else json.dumps(body).encode(),
        headers={"X-SmartDrop-Token": state["token"], "Content-Type": "application/json"},
    )
    with _opener.open(request, timeout=timeout) as response:
        return json.load(response)


def _not_running(error: Exception) -> bool:
    """True only when the request cannot have been processed, so repeating it is safe."""
    if isinstance(error, (FileNotFoundError, json.JSONDecodeError, KeyError)):
        return True
    if isinstance(error, urllib.error.HTTPError):
        return error.code == 401  # Another program now uses the port of a dead service.
    reason = getattr(error, "reason", error)
    return isinstance(reason, ConnectionRefusedError)


def _start_service() -> None:
    launch("smartdrop.service")
    deadline = time.monotonic() + START_TIMEOUT
    while time.monotonic() < deadline:
        try:
            _send("GET", "/health", None, 2)
            return
        except Exception:
            time.sleep(0.15)
    raise ServiceError(f"The SmartDrop service did not start. See {data_dir() / 'service.log'}.")


def call(method: str, route: str, body: object = None, *, timeout: float = 120) -> object:
    for attempt in range(2):
        try:
            return _send(method, route, body, timeout)
        except Exception as error:
            if attempt == 0 and _not_running(error):
                _start_service()
                continue
            raise ServiceError(_describe(error)) from error
    raise AssertionError("unreachable")


def stop_service() -> None:
    """Ask a running service to exit and wait for it. Does nothing when none is running."""
    try:
        _send("POST", "/shutdown", {}, 5)
    except Exception:
        return
    deadline = time.monotonic() + 15
    while (data_dir() / "service.json").exists() and time.monotonic() < deadline:
        time.sleep(0.1)


def _describe(error: Exception) -> str:
    if isinstance(error, urllib.error.HTTPError):
        try:
            detail = json.load(error)["detail"]
        except (ValueError, KeyError, TypeError):
            detail = None
        return detail if isinstance(detail, str) else f"The service returned error {error.code}."
    if isinstance(error, TimeoutError) or isinstance(getattr(error, "reason", None), TimeoutError):
        return "The SmartDrop service took too long to answer."
    return "The SmartDrop service could not be reached."
