"""Chrome/Edge native messaging host: a thin, restricted bridge to the local service.

Messages are JSON prefixed with a 32-bit length in native byte order. Nothing else may be
written to stdout, or the browser closes the connection.
"""

import json
import struct
import sys
from typing import BinaryIO

from . import client

MAX_MESSAGE = 1024 * 1024


def read_message(stream: BinaryIO) -> dict | None:
    header = stream.read(4)
    if len(header) < 4:
        return None
    (length,) = struct.unpack("=I", header)
    if length > MAX_MESSAGE:
        raise ValueError("message too large")
    body = stream.read(length)
    if len(body) < length:
        return None
    return json.loads(body)


def write_message(stream: BinaryIO, message: dict) -> None:
    body = json.dumps(message).encode()
    stream.write(struct.pack("=I", len(body)) + body)
    stream.flush()


def handle(kind: str, payload: dict) -> object:
    """The complete list of things the browser may ask for."""
    if kind == "ping":
        return client.call("GET", "/health")
    if kind == "analyze":
        body = {"path": str(payload["path"]), "source": str(payload.get("source", ""))[:253]}
        return client.call("POST", "/analyze", body)
    if kind == "apply":
        item = {key: payload[key] for key in ("path", "new_name", "destination", "analysis_id")}
        return client.call("POST", "/apply", {"items": [item], "origin": "extension"})[0]
    if kind == "undo":
        body = {"op_id": payload["op_id"], "origin": "extension"}
        return client.call("POST", "/undo", body)
    if kind == "ignore":
        return {}  # Keeping the original teaches nothing, so there is nothing to store.
    if kind == "open_desktop":
        client.launch("smartdrop.desktop.app")
        return {}
    raise client.ServiceError("Unknown request.")


def main() -> None:
    source, sink = sys.stdin.buffer, sys.stdout.buffer
    sys.stdout = sys.stderr  # A stray print must not corrupt the message stream.
    while (message := read_message(source)) is not None:
        try:
            data = handle(message.get("type", ""), message.get("payload") or {})
            reply = {"ok": True, "data": data}
        except client.ServiceError as error:
            reply = {"ok": False, "error": str(error)}
        except Exception as error:
            reply = {"ok": False, "error": f"Unexpected problem: {type(error).__name__}."}
        write_message(sink, reply)


if __name__ == "__main__":
    main()
