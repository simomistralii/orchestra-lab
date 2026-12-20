"""The demo's checks against scripted answers: they pass on the right ones and fail on wrong ones."""

from __future__ import annotations

from typing import Any

import pytest

from orchestralab import demo, evm
from orchestralab.jsonrpc import RpcError


class Script:
    """A client whose answers come from a dict of method -> value or callable."""

    def __init__(self, answers: dict[str, Any]) -> None:
        self.answers = answers
        self.url = "fake"
        self.sent: list[tuple[str, tuple[Any, ...]]] = []

    def call(self, method: str, *params: Any) -> Any:
        self.sent.append((method, params))
        answer = self.answers[method]
        if isinstance(answer, Exception):
            raise answer
        return answer(*params) if callable(answer) else answer


def bitcoin(received: str = "1.5", confirmations: int = 1) -> Script:
    return Script(
        {
            "createwallet": RpcError("createwallet: Database already exists."),
            "loadwallet": RpcError("loadwallet: Wallet is already loaded."),
            "getnewaddress": "bcrt1qexample",
            "generatetoaddress": lambda n, a: ["b" * 64] * n,
            "sendtoaddress": "a" * 64,
            "gettransaction": {"confirmations": confirmations, "blockhash": "b" * 64},
            "getreceivedbyaddress": received,
        }
    )


def ethereum(forward_to: str | None = None, status: str = "0x1", code: str | None = None) -> Script:
    hashes = iter(["0x" + c * 64 for c in "123"])
    sent: dict[str, Any] = {}

    def send(tx: dict[str, Any]) -> str:
        h = next(hashes)
        sent[h] = tx
        return h

    def trace(h: str, _opts: Any) -> Any:
        to = forward_to or sent[h]["data"][2:66][-40:]
        return {"calls": [{"type": "CALL", "to": "0x" + to[-40:], "value": hex(demo.ETH_FORWARDED)}]}

    return Script(
        {
            "eth_accounts": ["0x" + "de" * 20],
            "eth_sendTransaction": send,
            "eth_getTransactionReceipt": lambda h: {
                "status": status,
                "blockNumber": "0x10",
                "contractAddress": "0x" + "cc" * 20,
            },
            "eth_getCode": code if code is not None else "0x" + evm.DEMO_RUNTIME.hex(),
            "debug_traceTransaction": trace,
        }
    )


def solana(balance: int = demo.SOL_AIRDROP) -> Script:
    return Script(
        {
            "requestAirdrop": "sig1",
            "getSignatureStatuses": {"value": [{"err": None, "confirmationStatus": "confirmed", "slot": 9}]},
            "getBalance": {"value": balance},
            "getSignaturesForAddress": [{"signature": "sig1"}],
        }
    )


def indexer_answers(seeded: dict[str, Any], *, internal: bool = True, unchecked: int = 0) -> dict[str, Any]:
    history = {
        seeded["alice"]: [{"kind": "native", "tx_hash": seeded["plain"], "value": str(demo.ETH_PLAIN)}],
        seeded["bob"]: [
            {"kind": "erc20", "tx_hash": seeded["call"], "value": str(demo.TOKEN_AMOUNT), "token": seeded["contract"]}
        ]
        + ([{"kind": "internal", "tx_hash": seeded["call"], "value": str(demo.ETH_FORWARDED)}] if internal else []),
    }
    return {
        "health": {"tip": {"number": 20}},
        "history": history,
        "coverage": {
            "first_block": 1,
            "last_block": 20,
            "blocks": 20,
            "blocks_with_unchecked_parts": unchecked,
            "traces": [{"from": 1, "to": 20, "value": "callTracer"}],
            "checks": [{"from": 1, "to": 20, "value": "header, receipts, senders, transactions, withdrawals"}],
        },
    }


def fake_get_json(answers: dict[str, Any]):
    def get(url: str, timeout: float = 30.0) -> Any:
        if url.endswith("/v1/health"):
            return answers["health"]
        if url.endswith("/v1/coverage"):
            return answers["coverage"]
        if "/history" in url:
            address = url.split("/v1/address/")[1].split("/")[0]
            return {"entries": answers["history"].get(address, [])}
        raise AssertionError(url)

    return get


def results(out: demo.Outcome) -> dict[int, bool]:
    return {demo.CHECKS.index((r.chain, r.check)): r.ok for r in out.results}


def test_bitcoin_checks_pass_on_a_confirmed_payment_and_survive_a_rerun() -> None:
    out = demo.Outcome()
    btc = bitcoin()
    demo.seed_bitcoin(btc, out)
    assert results(out) == {1: True, 2: True}
    assert ("loadwallet", ("orchestra-demo",)) in btc.sent  # a second run reuses the wallet


@pytest.mark.parametrize(("kwargs", "failed"), [({"received": "1.49999999"}, 2), ({"confirmations": 0}, 1)])
def test_bitcoin_checks_fail_on_wrong_answers(kwargs: dict[str, Any], failed: int) -> None:
    out = demo.Outcome()
    demo.seed_bitcoin(bitcoin(**kwargs), out)
    assert results(out)[failed] is False


def test_evm_and_indexer_checks_pass(monkeypatch: pytest.MonkeyPatch) -> None:
    out = demo.Outcome()
    seeded = demo.seed_evm(ethereum(), out)
    assert results(out) == {3: True, 4: True, 5: True}
    monkeypatch.setattr(demo, "get_json", fake_get_json(indexer_answers(seeded)))
    demo.check_indexer("http://indexer", seeded, out, timeout=5)
    assert all(results(out).values()) and set(results(out)) == {3, 4, 5, 6, 7, 8, 9}


@pytest.mark.parametrize(
    ("kwargs", "failed"),
    [({"status": "0x0"}, 3), ({"code": "0x00"}, 4), ({"forward_to": "0x" + "11" * 20}, 5)],
)
def test_evm_checks_fail_on_wrong_answers(kwargs: dict[str, Any], failed: int) -> None:
    out = demo.Outcome()
    demo.seed_evm(ethereum(**kwargs), out)
    assert results(out)[failed] is False


@pytest.mark.parametrize(("kwargs", "failed"), [({"internal": False}, 7), ({"unchecked": 1}, 9)])
def test_indexer_checks_fail_when_something_is_missing(
    monkeypatch: pytest.MonkeyPatch, kwargs: dict[str, Any], failed: int
) -> None:
    out = demo.Outcome()
    seeded = demo.seed_evm(ethereum(), out)
    monkeypatch.setattr(demo, "get_json", fake_get_json(indexer_answers(seeded, **kwargs)))
    demo.check_indexer("http://indexer", seeded, out, timeout=5)
    assert results(out)[failed] is False


def test_indexer_wait_gives_up(monkeypatch: pytest.MonkeyPatch) -> None:
    answers = indexer_answers({"alice": "a", "bob": "b", "plain": "p", "call": "c", "contract": "k"})
    answers["health"] = {"tip": {"number": 3}}
    monkeypatch.setattr(demo, "get_json", fake_get_json(answers))
    with pytest.raises(RpcError, match="gave up waiting for indexer-lab"):
        demo.check_indexer("http://indexer", {"last_block": 20}, demo.Outcome(), timeout=0.5)


def test_solana_checks() -> None:
    out = demo.Outcome()
    demo.seed_solana(solana(), out)
    assert results(out) == {10: True, 11: True}
    out = demo.Outcome()
    demo.seed_solana(solana(balance=1), out)
    assert results(out)[10] is False


def test_mesh_check(monkeypatch: pytest.MonkeyPatch) -> None:
    def table(identity: str = "ok") -> dict[str, Any]:
        return {
            "healthy": True,
            "chains": {c: [{"state": "healthy", "identity": identity}] for c in demo.CHAINS},
        }

    for health, ok in ((table(), True), (table("wrong chain"), False), ({"healthy": False, "chains": {}}, False)):
        out = demo.Outcome()
        monkeypatch.setattr(demo, "get_json", lambda url, timeout=30.0, h=health: h)
        demo.check_mesh("http://mesh", out)
        assert results(out) == {0: ok}


def test_outcome_needs_every_check() -> None:
    out = demo.Outcome()
    out.record(0, True)
    assert not out.ok
    for i in range(1, len(demo.CHECKS)):
        out.record(i, True)
    assert out.ok and '"ok": true' in out.to_json()


@pytest.mark.parametrize(
    ("data", "text"),
    [
        (b"", ""),
        (b"\0\0\x01", "112"),
        (bytes(32), "1" * 32),
        (bytes(30) + b"\xff", "1" * 30 + "5Q"),
    ],
)
def test_base58(data: bytes, text: str) -> None:
    assert demo.b58encode(data) == text


def test_the_system_program_address_round_trips() -> None:
    assert demo.b58encode(bytes(31) + b"\x01") == "11111111111111111111111111111112"
