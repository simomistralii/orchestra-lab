from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

import pytest
from conftest import FakeError

from orchestralab import jsonrpc
from orchestralab.jsonrpc import Client, RpcError, get_json, wait_for


def test_results_errors_and_auth(fake_node: Any) -> None:
    seen: list[str] = []

    def handler(method: str, params: list[Any], headers: dict[str, str]) -> Any:
        seen.append(headers.get("Authorization", ""))
        if method == "boom":
            raise FakeError("no such thing")
        return {"echo": params}

    node = fake_node(handler)
    client = Client(node.url, auth=("u", "p"))
    assert client.call("x", 1, "two") == {"echo": [1, "two"]}
    with pytest.raises(RpcError, match="boom: no such thing"):
        client.call("boom")
    assert seen[0] == "Basic dTpw"


def test_proxies_are_ignored(fake_node: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("HTTP_PROXY", "http://127.0.0.1:9")
    monkeypatch.setenv("http_proxy", "http://127.0.0.1:9")
    node = fake_node(lambda m, p, h: "direct")
    assert Client(node.url).call("x") == "direct"


class _Answers(BaseHTTPRequestHandler):
    routes: dict[str, tuple[int, dict[str, str], bytes]] = {}

    def log_message(self, *args: Any) -> None:
        pass

    def _answer(self) -> None:
        status, headers, body = self.routes[self.path]
        self.send_response(status)
        for k, v in headers.items():
            self.send_header(k, v)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    do_GET = do_POST = _answer


@pytest.fixture
def server():
    srv = ThreadingHTTPServer(("127.0.0.1", 0), _Answers)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{srv.server_address[1]}"
    srv.shutdown()
    srv.server_close()


def test_redirects_are_not_followed(server: str) -> None:
    _Answers.routes = {"/r": (302, {"Location": "/ok"}, b""), "/ok": (200, {}, b'{"ok": 1}')}
    with pytest.raises(RpcError, match="HTTP 302"):
        get_json(f"{server}/r")
    assert get_json(f"{server}/ok") == {"ok": 1}


def test_bad_answers(server: str, monkeypatch: pytest.MonkeyPatch) -> None:
    _Answers.routes = {
        "/html": (200, {}, b"<html>"),
        "/list": (200, {}, b"[1]"),
        "/big": (200, {}, b"x" * 64),
        "/err": (500, {}, json.dumps({"jsonrpc": "2.0", "id": 1, "error": {"message": "nope"}}).encode()),
    }
    with pytest.raises(RpcError, match="not JSON"):
        Client(f"{server}/html").call("m")
    with pytest.raises(RpcError, match="list, not an object"):
        Client(f"{server}/list").call("m")
    with pytest.raises(RpcError, match="m: nope"):
        Client(f"{server}/err").call("m")
    monkeypatch.setattr(jsonrpc, "MAX_ANSWER", 10)
    with pytest.raises(RpcError, match="more than 10 bytes"):
        get_json(f"{server}/big")


def test_unreachable() -> None:
    with pytest.raises(RpcError, match="cannot reach"):
        Client("http://127.0.0.1:9", timeout=1).call("m")


def test_wait_for() -> None:
    answers = iter([None, RpcError("not yet"), 5])

    def probe() -> Any:
        value = next(answers)
        if isinstance(value, Exception):
            raise value
        return value

    assert wait_for("x", probe, timeout=5, every=0.01) == 5
    with pytest.raises(RpcError, match="gave up waiting for y after 0s \\(not yet\\)"):
        wait_for("y", lambda: (_ for _ in ()).throw(RpcError("not yet")), timeout=0.05, every=0.01)
