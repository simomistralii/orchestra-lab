"""A small JSON-RPC client: the demo's and the bootstrap's only way to talk to anything.

It ignores ``HTTP(S)_PROXY`` (every address is on the compose network or the
cluster), never follows redirects, and caps answers at 16 MiB.
"""

from __future__ import annotations

import base64
import itertools
import json
import time
import urllib.error
import urllib.request
from collections.abc import Callable, Mapping
from typing import Any, TypeVar

MAX_ANSWER = 16 * 1024 * 1024
T = TypeVar("T")


class RpcError(Exception):
    """The endpoint could not be reached, or answered with an error."""


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args: Any, **kwargs: Any) -> None:
        return None


_OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}), _NoRedirect())
_IDS = itertools.count(1)


def _read(request: urllib.request.Request, timeout: float) -> bytes:
    try:
        with _OPENER.open(request, timeout=timeout) as answer:
            body: bytes = answer.read(MAX_ANSWER + 1)
    except urllib.error.HTTPError as exc:
        body = exc.read(MAX_ANSWER + 1)
        if not body:
            raise RpcError(f"{request.full_url} answered HTTP {exc.code}") from None
    except (urllib.error.URLError, OSError) as exc:
        raise RpcError(f"cannot reach {request.full_url}: {exc}") from None
    if len(body) > MAX_ANSWER:
        raise RpcError(f"{request.full_url} answered more than {MAX_ANSWER} bytes")
    return body


class Client:
    """JSON-RPC 2.0 over HTTP POST, with optional basic auth."""

    def __init__(self, url: str, *, auth: tuple[str, str] | None = None, timeout: float = 30.0) -> None:
        self.url = url
        self.timeout = timeout
        self._headers = {"Content-Type": "application/json"}
        if auth is not None:
            token = base64.b64encode(f"{auth[0]}:{auth[1]}".encode()).decode()
            self._headers["Authorization"] = f"Basic {token}"

    def call(self, method: str, *params: Any) -> Any:
        payload = {"jsonrpc": "2.0", "id": next(_IDS), "method": method, "params": list(params)}
        request = urllib.request.Request(self.url, json.dumps(payload).encode(), self._headers, method="POST")
        body = _read(request, self.timeout)
        try:
            answer = json.loads(body)
        except ValueError:
            raise RpcError(f"{self.url} answered {method} with something that is not JSON") from None
        if not isinstance(answer, Mapping):
            raise RpcError(f"{self.url} answered {method} with {type(answer).__name__}, not an object")
        if answer.get("error") is not None:
            error = answer["error"]
            message = error.get("message", error) if isinstance(error, Mapping) else error
            raise RpcError(f"{method}: {message}")
        return answer.get("result")


def get_json(url: str, *, timeout: float = 30.0) -> Any:
    """GET a JSON document (the indexer's read API, the mesh's /health)."""
    body = _read(urllib.request.Request(url, headers={"Accept": "application/json"}), timeout)
    try:
        return json.loads(body)
    except ValueError:
        raise RpcError(f"{url} answered something that is not JSON") from None


def wait_for(what: str, probe: Callable[[], T | None], *, timeout: float, every: float = 1.0) -> T:
    """Call ``probe`` until it returns something other than None; RpcError counts as not yet."""
    deadline = time.monotonic() + timeout
    last = "no answer yet"
    while True:
        try:
            result = probe()
            if result is not None:
                return result
        except RpcError as exc:
            last = str(exc)
        if time.monotonic() >= deadline:
            raise RpcError(f"gave up waiting for {what} after {timeout:.0f}s ({last})")
        time.sleep(every)
