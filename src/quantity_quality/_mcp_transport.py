"""Line and Content-Length framing for the Physics MCP server."""

from __future__ import annotations

import json
import sys
from typing import Any


def _read_content_length(stream: Any, first_line: bytes) -> int:
    length = 0
    line: bytes | None = first_line
    while line and line not in (b"\r\n", b"\n"):
        text = line.decode("ascii", "replace").strip()
        if not text:
            break
        key, _, value = text.partition(":")
        if key.strip().lower() == "content-length":
            try:
                length = int(value.strip())
            except ValueError as exc:
                raise ValueError(f"Invalid Content-Length: {value.strip()}") from exc
        line = stream.readline()
    if length <= 0:
        raise ValueError("Missing Content-Length header")
    return length


def serve_stdio(server: Any, stdin: Any = None, stdout: Any = None) -> int:
    """Serve one server over stdio until EOF and return a process exit code."""
    in_stream = stdin if stdin is not None else sys.stdin.buffer
    out_stream = stdout if stdout is not None else sys.stdout.buffer
    while True:
        line = in_stream.readline()
        if not line:
            return 0
        stripped = line.strip()
        if not stripped:
            continue
        header_framed = stripped.lower().startswith(b"content-length:")
        request_id: Any = None
        try:
            raw = (
                in_stream.read(_read_content_length(in_stream, stripped))
                if header_framed
                else stripped
            )
            message = json.loads(
                raw.decode("utf-8") if isinstance(raw, (bytes, bytearray)) else raw
            )
            if not isinstance(message, dict):
                raise ValueError("JSON-RPC message must be an object")
            request_id = message.get("id")
            response = server.handle_message(message)
        except json.JSONDecodeError as exc:
            response = {
                "jsonrpc": "2.0",
                "id": None,
                "error": {"code": -32700, "message": f"Invalid JSON: {exc.msg}"},
            }
        except Exception as exc:
            if getattr(exc, "code", None) is None:
                raise
            response = {
                "jsonrpc": "2.0",
                "id": request_id,
                "error": {"code": exc.code, "message": str(getattr(exc, "message", exc))},
            }
        if response is None:
            continue
        body = json.dumps(response, default=str).encode("utf-8")
        if header_framed:
            out_stream.write(f"Content-Length: {len(body)}\r\n\r\n".encode("ascii") + body)
        else:
            out_stream.write(body + b"\n")
        out_stream.flush()
