"""Tests never leave this machine: any socket to a host other than 127.0.0.1 fails."""

from __future__ import annotations

import json
import socket
import threading
from collections.abc import Callable, Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

import pytest

_real_connect = socket.socket.connect


def _local_only(self: socket.socket, address: Any) -> Any:
    host = address[0] if isinstance(address, tuple) else address
    if host not in ("127.0.0.1", "::1", "localhost"):
        raise OSError(f"tests may not connect to {host!r}")
    return _real_connect(self, address)


@pytest.fixture(autouse=True)
def _no_network(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(socket.socket, "connect", _local_only)


Handler = Callable[[str, list[Any], dict[str, str]], Any]


class FakeNode:
    """A JSON-RPC server on 127.0.0.1 that answers with ``handler(method, params, headers)``.

    The handler returns a result, or raises ``FakeError`` for a JSON-RPC error.
    """

    def __init__(self, handler: Handler) -> None:
        node = self

        class _H(BaseHTTPRequestHandler):
            def log_message(self, *args: Any) -> None:
                pass

            def do_POST(self) -> None:
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                node.calls.append(body["method"])
                try:
                    answer = {
                        "jsonrpc": "2.0",
                        "id": body["id"],
                        "result": handler(body["method"], body["params"], dict(self.headers)),
                    }
                except FakeError as exc:
                    answer = {"jsonrpc": "2.0", "id": body["id"], "error": {"code": -1, "message": str(exc)}}
                data = json.dumps(answer).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

        self.calls: list[str] = []
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), _H)
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def close(self) -> None:
        self.server.shutdown()
        self.server.server_close()


class FakeError(Exception):
    pass


@pytest.fixture
def fake_node() -> Iterator[Callable[[Handler], FakeNode]]:
    nodes: list[FakeNode] = []

    def make(handler: Handler) -> FakeNode:
        node = FakeNode(handler)
        nodes.append(node)
        return node

    yield make
    for node in nodes:
        node.close()
