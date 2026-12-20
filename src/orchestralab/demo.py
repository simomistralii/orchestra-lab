"""The end-to-end demo: a few transactions on each chain, then proof that everyone saw them.

Every call goes through rpc-mesh (``<mesh>/bitcoin-regtest``,
``<mesh>/geth-dev``, ``<mesh>/solana-local``), so the mesh's identity checks,
health checks and send path are in the loop; transactions go through
``Mesh.send`` because the compose file starts the mesh with ``--allow-send``.
The EVM checks then read indexer-lab's API, which indexed geth through the
same mesh.

What gets seeded:

* **Bitcoin regtest**: a wallet, 101 blocks mined to it, one payment of
  1.5 BTC to a second address, one block to confirm it.
* **geth --dev**: a plain transfer, a contract deployment, and one call that
  makes the contract forward ether (an internal transfer) and emit an ERC-20
  ``Transfer`` event (see :mod:`orchestralab.evm`).
* **Solana**: an airdrop to a fresh account from the validator's faucet.

What gets checked, chain by chain, is listed in :data:`CHECKS`; the demo exits
non-zero if any of them fails.
"""

from __future__ import annotations

import json
import os
import time
from collections.abc import Callable, Mapping
from dataclasses import asdict, dataclass, field
from decimal import Decimal
from typing import Any

from orchestralab import evm
from orchestralab.jsonrpc import Client, RpcError, get_json, wait_for

#: Every check the demo makes, in order; the README's table is generated from it.
CHECKS: tuple[tuple[str, str], ...] = (
    ("rpc-mesh", "every node is healthy and passed its registry-lab identity check"),
    ("bitcoin-regtest", "the payment is in a block, with 1 confirmation, read back through the mesh"),
    ("bitcoin-regtest", "the receiving address's balance is exactly the amount sent"),
    ("geth-dev", "all three transactions succeeded (receipt status 1)"),
    ("geth-dev", "the contract's code on chain is the assembled code"),
    ("geth-dev", "the call's trace shows the contract forwarding the ether"),
    ("indexer-lab", "the plain transfer is in the first recipient's history"),
    ("indexer-lab", "the internal transfer is in the second recipient's history"),
    ("indexer-lab", "the ERC-20 transfer is in the second recipient's history"),
    ("indexer-lab", "every block from 1 to the last transaction is indexed, traced and checked against its hashes"),
    ("solana-local", "the airdrop is confirmed and the account holds exactly the lamports sent"),
    ("solana-local", "the airdrop shows in the account's signature list"),
)

CHAINS = ("bitcoin-regtest", "geth-dev", "solana-local")
BTC_PAYMENT = Decimal("1.5")
ETH_PLAIN = 10**18  # 1 ether
ETH_FORWARDED = 25 * 10**16  # 0.25 ether
TOKEN_AMOUNT = 1000
SOL_AIRDROP = 2 * 10**9  # 2 SOL in lamports

_B58 = "123456789ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz"


def b58encode(data: bytes) -> str:
    number = int.from_bytes(data, "big")
    out = ""
    while number:
        number, rest = divmod(number, 58)
        out = _B58[rest] + out
    return "1" * (len(data) - len(data.lstrip(b"\0"))) + out


@dataclass
class Result:
    chain: str
    check: str
    ok: bool
    detail: str = ""


@dataclass
class Outcome:
    results: list[Result] = field(default_factory=list)
    seeded: dict[str, Any] = field(default_factory=dict)

    @property
    def ok(self) -> bool:
        return bool(self.results) and all(r.ok for r in self.results) and len(self.results) == len(CHECKS)

    def record(self, index: int, ok: bool, detail: str = "") -> None:
        chain, check = CHECKS[index]
        self.results.append(Result(chain, check, ok, detail))
        print(f"{'ok  ' if ok else 'FAIL'}  {chain:<16} {check}" + (f"  ({detail})" if detail else ""), flush=True)

    def to_json(self) -> str:
        return json.dumps(
            {"ok": self.ok, "seeded": self.seeded, "results": [asdict(r) for r in self.results]}, indent=2
        )


def _poll(what: str, probe: Callable[[], Any], timeout: float = 90.0) -> Any:
    return wait_for(what, probe, timeout=timeout, every=1.0)


# --- Bitcoin -----------------------------------------------------------------


def seed_bitcoin(btc: Client, out: Outcome) -> None:
    try:
        btc.call("createwallet", "orchestra-demo")
    except RpcError as exc:
        if "already exists" in str(exc):
            try:
                btc.call("loadwallet", "orchestra-demo")
            except RpcError as again:
                if "already loaded" not in str(again):
                    raise
        elif "already loaded" not in str(exc):
            raise
    miner = btc.call("getnewaddress", "miner", "bech32")
    payee = btc.call("getnewaddress", "payee", "bech32")
    btc.call("generatetoaddress", 101, miner)
    txid = btc.call("sendtoaddress", payee, str(BTC_PAYMENT))
    block = btc.call("generatetoaddress", 1, miner)[0]
    out.seeded["bitcoin"] = {"payment": txid, "to": payee, "block": block}

    tx = btc.call("gettransaction", txid)
    out.record(
        1,
        tx.get("confirmations") == 1 and tx.get("blockhash") == block,
        f"{txid[:16]}… in block {str(tx.get('blockhash'))[:16]}…, {tx.get('confirmations')} confirmation(s)",
    )
    received = Decimal(str(btc.call("getreceivedbyaddress", payee, 1)))
    out.record(2, received == BTC_PAYMENT, f"{received} BTC")


# --- EVM ---------------------------------------------------------------------


def _receipt(eth: Client, tx_hash: str) -> Mapping[str, Any]:
    receipt: Mapping[str, Any] = _poll(f"receipt {tx_hash}", lambda: eth.call("eth_getTransactionReceipt", tx_hash))
    return receipt


def seed_evm(eth: Client, out: Outcome) -> dict[str, Any]:
    dev = eth.call("eth_accounts")[0]
    alice, bob = evm.random_address(), evm.random_address()
    plain = eth.call("eth_sendTransaction", {"from": dev, "to": alice, "value": hex(ETH_PLAIN)})
    deploy = eth.call("eth_sendTransaction", {"from": dev, "data": "0x" + evm.deployment(evm.DEMO_RUNTIME).hex()})
    deployed = _receipt(eth, deploy)
    contract = deployed["contractAddress"]
    call = eth.call(
        "eth_sendTransaction",
        {
            "from": dev,
            "to": contract,
            "value": hex(ETH_FORWARDED),
            "data": evm.demo_call_data(bob, TOKEN_AMOUNT),
        },
    )
    receipts = [_receipt(eth, h) for h in (plain, deploy, call)]
    seeded = {
        "dev": dev,
        "alice": alice,
        "bob": bob,
        "contract": contract,
        "plain": plain,
        "deploy": deploy,
        "call": call,
        "last_block": max(int(r["blockNumber"], 16) for r in receipts),
    }
    out.seeded["geth"] = seeded

    statuses = [r.get("status") for r in receipts]
    out.record(3, statuses == ["0x1"] * 3, f"blocks {', '.join(str(int(r['blockNumber'], 16)) for r in receipts)}")
    code = eth.call("eth_getCode", contract, "latest")
    out.record(4, code == "0x" + evm.DEMO_RUNTIME.hex(), f"{len(evm.DEMO_RUNTIME)} bytes at {contract}")
    trace = eth.call("debug_traceTransaction", call, {"tracer": "callTracer"})
    inner = [c for c in trace.get("calls", []) if c.get("type") == "CALL"]
    forwarded = any(
        c.get("to", "").lower() == bob.lower() and int(c.get("value", "0x0"), 16) == ETH_FORWARDED for c in inner
    )
    out.record(5, forwarded, f"{contract} → {bob}: {ETH_FORWARDED} wei")
    return seeded


# --- indexer-lab -------------------------------------------------------------


def check_indexer(api: str, seeded: Mapping[str, Any], out: Outcome, timeout: float) -> None:
    last = int(seeded["last_block"])

    def caught_up() -> Any:
        health = get_json(f"{api}/v1/health", timeout=10)
        tip = health.get("tip") or {}
        return health if tip.get("number", -1) >= last else None

    _poll(f"indexer-lab to reach block {last}", caught_up, timeout)

    def history(address: str) -> list[Mapping[str, Any]]:
        page = get_json(f"{api}/v1/address/{address}/history?limit=50", timeout=10)
        entries: list[Mapping[str, Any]] = page.get("entries", [])
        return entries

    def has(entries: list[Mapping[str, Any]], kind: str, tx: str, **want: Any) -> bool:
        for entry in entries:
            if entry.get("kind") != kind or str(entry.get("tx_hash", "")).lower() != tx.lower():
                continue
            if all(str(entry.get(k, "")).lower() == str(v).lower() for k, v in want.items()):
                return True
        return False

    alice = history(seeded["alice"])
    out.record(
        6,
        has(alice, "native", seeded["plain"], value=ETH_PLAIN),
        f"{len(alice)} entr{'y' if len(alice) == 1 else 'ies'} for {seeded['alice']}",
    )
    bob = history(seeded["bob"])
    out.record(7, has(bob, "internal", seeded["call"], value=ETH_FORWARDED), f"{seeded['contract']} → {seeded['bob']}")
    out.record(
        8,
        has(bob, "erc20", seeded["call"], token=seeded["contract"], value=TOKEN_AMOUNT),
        f"{TOKEN_AMOUNT} units of {seeded['contract']}",
    )
    coverage = get_json(f"{api}/v1/coverage", timeout=10)
    out.record(9, _covered(coverage, last), _coverage_detail(coverage))


def _covered(coverage: Mapping[str, Any], last: int) -> bool:
    first, top = coverage.get("first_block"), coverage.get("last_block")
    if first != 1 or not isinstance(top, int) or top < last or coverage.get("blocks") != top:
        return False
    whole = [{"from": 1, "to": top, "value": v} for v in ("callTracer",)]
    return (
        coverage.get("blocks_with_unchecked_parts") == 0
        and coverage.get("traces") == whole
        and len(coverage.get("checks", [])) == 1
        and coverage["checks"][0].get("from") == 1
        and coverage["checks"][0].get("to") == top
    )


def _coverage_detail(coverage: Mapping[str, Any]) -> str:
    checks = coverage.get("checks") or [{}]
    return (
        f"blocks {coverage.get('first_block')}–{coverage.get('last_block')}: {checks[0].get('value', '?')} checked, "
        f"{coverage.get('blocks_with_unchecked_parts')} with unchecked parts"
    )


# --- rpc-mesh ----------------------------------------------------------------


def check_mesh(mesh: str, out: Outcome) -> None:
    health = get_json(f"{mesh}/health", timeout=10)
    nodes = [(chain, node) for chain, table in health.get("chains", {}).items() for node in table]
    good = [n for _, n in nodes if n.get("state") == "healthy" and n.get("identity") == "ok"]
    chains = sorted({chain for chain, _ in nodes})
    out.record(
        0,
        bool(health.get("healthy")) and len(good) == len(nodes) and chains == sorted(CHAINS),
        f"{len(good)}/{len(nodes)} nodes healthy: {', '.join(chains)}",
    )


# --- Solana ------------------------------------------------------------------


def seed_solana(sol: Client, out: Outcome) -> None:
    account = b58encode(os.urandom(32))
    signature = sol.call("requestAirdrop", account, SOL_AIRDROP, {"commitment": "confirmed"})
    out.seeded["solana"] = {"account": account, "airdrop": signature}

    def confirmed() -> Any:
        status = sol.call("getSignatureStatuses", [signature])["value"][0]
        if status and status.get("err") is None and status.get("confirmationStatus") in ("confirmed", "finalized"):
            return status
        return None

    status = _poll("the airdrop to be confirmed", confirmed)
    balance = sol.call("getBalance", account, {"commitment": "confirmed"})["value"]
    out.record(10, balance == SOL_AIRDROP, f"slot {status.get('slot')}, {balance} lamports")
    sigs = _poll(
        "the airdrop in the signature list",
        lambda: sol.call("getSignaturesForAddress", account, {"commitment": "confirmed"}) or None,
    )
    out.record(11, any(s.get("signature") == signature for s in sigs), f"{signature[:16]}…")


def run(mesh: str, indexer_api: str, *, index_timeout: float = 180.0) -> Outcome:
    out = Outcome()
    started = time.monotonic()
    btc = Client(f"{mesh}/bitcoin-regtest", timeout=60)
    eth = Client(f"{mesh}/geth-dev", timeout=60)
    sol = Client(f"{mesh}/solana-local", timeout=60)
    steps: list[tuple[str, Callable[[], Any]]] = [
        ("mesh", lambda: check_mesh(mesh, out)),
        ("bitcoin", lambda: seed_bitcoin(btc, out)),
        ("geth", lambda: seed_evm(eth, out)),
        ("indexer", lambda: check_indexer(indexer_api, out.seeded["geth"], out, index_timeout)),
        ("solana", lambda: seed_solana(sol, out)),
    ]
    for name, step in steps:
        try:
            step()
        except (RpcError, KeyError, TypeError, ValueError, IndexError) as exc:
            print(f"FAIL  {name}: {exc}", flush=True)
            out.seeded.setdefault("errors", []).append(f"{name}: {exc}")
    out.seeded["seconds"] = round(time.monotonic() - started, 1)
    return out
