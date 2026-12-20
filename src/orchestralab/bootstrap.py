"""Before the mesh starts: check each node is the chain it should be, and write the configs.

``orchestra-lab bootstrap`` runs once, after the three nodes are healthy and
before rpc-mesh and indexer-lab start. It

1. loads registry-lab with orchestra-lab's overlay (the two local chains that
   no public registry can know: ``geth --dev``'s chain ID 1337, and this
   validator's genesis hash);
2. asks every node registry-lab's identity checks (``getblockhash 0`` and
   ``getblockchaininfo.chain`` for Bitcoin regtest, ``eth_chainId`` for geth,
   ``getGenesisHash`` for Solana), and refuses to go on if one fails;
3. exports that registry (``registry-lab export``'s format) to ``chains.json``,
   reloads it the way rpc-mesh does and refuses to go on unless rpc-mesh derives
   exactly registry-lab's checks from it, then writes ``mesh.json`` pointing
   rpc-mesh at that bundle, and ``indexer.json`` for indexer-lab (which takes its
   chain inline), so both keep asking the same checks on every reconnect.

A solana-test-validator makes a new genesis for every new ledger, so its hash
cannot be written down in advance. The first bootstrap records it (trust on
first use) next to the ledger's volume; every later one refuses a validator
whose genesis differs, unless ``--reset-solana`` says the ledger was wiped on
purpose. The Bitcoin regtest genesis and the chain ID are fixed and come from
registry-lab's data.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import os
import secrets
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import registrylab

from orchestralab.jsonrpc import Client, RpcError, wait_for

GETH_DEV_CHAIN_ID = 1337
PASSWORD_ENV = "ORCHESTRA_BITCOIN_PASSWORD"

#: The overlay chain files, minus the Solana genesis (filled in at run time).
GETH_DEV: dict[str, Any] = {
    "key": "geth-dev",
    "name": "geth --dev (orchestra-lab)",
    "family": "evm",
    "network": "devnet",
    "aliases": [],
    "caip2": f"eip155:{GETH_DEV_CHAIN_ID}",
    "chain_id": GETH_DEV_CHAIN_ID,
    "native": {"symbol": "ETH", "name": "Ether (dev)", "decimals": 18, "base_unit": "wei"},
    "rpc": [],
    "notes": ["geth --dev always uses chain ID 1337; its genesis depends on the dev key, so only the ID is checked."],
}


def solana_local(genesis: str) -> dict[str, Any]:
    return {
        "key": "solana-local",
        "name": "solana-test-validator (orchestra-lab)",
        "family": "solana",
        "network": "devnet",
        "aliases": [],
        "caip2": f"solana:{genesis[:32]}",
        "chain_id": None,
        "genesis": {"number": 0, "hash": genesis},
        "native": {"symbol": "SOL", "name": "Solana (local)", "decimals": 9, "base_unit": "lamport"},
        "rpc": [],
        "notes": ["Recorded from the validator on first start (trust on first use); checked on every later start."],
    }


@dataclass(frozen=True)
class Nodes:
    """Where the nodes are, as the containers or pods see them."""

    bitcoin: str = "http://bitcoind:18443"
    bitcoin_cookie: str = "/btc-cookie/.cookie"
    #: Kubernetes has no volume two pods can share by default, so there bitcoind
    #: takes ``-rpcauth`` from a Secret made at deploy time and this is its password.
    bitcoin_user: str = "orchestra"
    bitcoin_password: str | None = None
    geth: str = "http://geth:8545"
    solana: str = "http://solana:8899"
    mesh: str = "http://mesh:8645"

    @classmethod
    def from_env(cls, environ: Mapping[str, str] | None = None) -> Nodes:
        env = os.environ if environ is None else environ
        defaults = cls()
        return cls(
            bitcoin=env.get("ORCHESTRA_BITCOIN_URL", defaults.bitcoin),
            bitcoin_cookie=env.get("ORCHESTRA_BITCOIN_COOKIE", defaults.bitcoin_cookie),
            bitcoin_user=env.get("ORCHESTRA_BITCOIN_USER", defaults.bitcoin_user),
            bitcoin_password=env.get(PASSWORD_ENV) or None,
            geth=env.get("ORCHESTRA_GETH_URL", defaults.geth),
            solana=env.get("ORCHESTRA_SOLANA_URL", defaults.solana),
            mesh=env.get("ORCHESTRA_MESH_URL", defaults.mesh),
        )


def read_cookie(path: str) -> tuple[str, str]:
    text = Path(path).read_text(encoding="utf-8").strip()
    user, sep, password = text.partition(":")
    if not sep or not user or not password:
        raise RpcError(f"{path} is not a Bitcoin Core cookie (user:password)")
    return user, password


def bitcoin_client(nodes: Nodes, timeout: float = 30.0) -> Client:
    if nodes.bitcoin_password:
        return Client(nodes.bitcoin, auth=(nodes.bitcoin_user, nodes.bitcoin_password), timeout=timeout)
    return Client(nodes.bitcoin, auth=read_cookie(nodes.bitcoin_cookie), timeout=timeout)


def bitcoin_auth(nodes: Nodes) -> dict[str, str]:
    """How rpc-mesh logs in to bitcoind: the cookie file, or the user and the name of the password's variable."""
    if nodes.bitcoin_password:
        return {"username": nodes.bitcoin_user, "password_env": PASSWORD_ENV}
    return {"cookie_file": nodes.bitcoin_cookie}


@dataclass
class Report:
    lines: list[str] = field(default_factory=list)

    def ok(self, text: str) -> None:
        self.lines.append(f"ok    {text}")
        print(f"ok    {text}", flush=True)


def check_identity(client: Client, chain: registrylab.Chain, report: Report) -> None:
    for check in chain.identity_checks():
        answer = client.call(check.method, *check.params)
        if not check.matches(answer):
            got = answer.get(check.field) if check.field and isinstance(answer, Mapping) else answer
            raise RpcError(
                f"{client.url} is not {chain.key}: {check.method} answered {got!r}, expected {check.expect!r}"
            )
        report.ok(f"{chain.key}: {check.method} = {check.expect}")


def wait_for_nodes(nodes: Nodes, timeout: float) -> None:
    if not nodes.bitcoin_password:
        wait_for("the Bitcoin Core cookie", lambda: Path(nodes.bitcoin_cookie).is_file() or None, timeout=timeout)
    wait_for("bitcoind", lambda: bitcoin_client(nodes, 5).call("getblockchaininfo"), timeout=timeout)
    wait_for("geth", lambda: Client(nodes.geth, timeout=5).call("eth_chainId"), timeout=timeout)
    wait_for("the Solana validator", lambda: Client(nodes.solana, timeout=5).call("getHealth"), timeout=timeout)


def pin_solana_genesis(state: Path, genesis: str, *, reset: bool, report: Report) -> str:
    pinned = state / "solana-genesis"
    if pinned.is_file() and not reset:
        known = pinned.read_text(encoding="utf-8").strip()
        if known != genesis:
            raise RpcError(
                f"the Solana validator's genesis is {genesis}, but {known} was recorded on first start; "
                "if you wiped its ledger on purpose, run bootstrap with --reset-solana"
            )
        report.ok(f"solana-local: genesis {genesis} matches the one recorded on first start")
    else:
        pinned.write_text(genesis + "\n", encoding="utf-8")
        report.ok(f"solana-local: genesis {genesis} recorded (first start)")
    return genesis


def write_overlay(state: Path, genesis: str) -> Path:
    overlay = state / "registry"
    (overlay / "chains").mkdir(parents=True, exist_ok=True)
    for entry in (GETH_DEV, solana_local(genesis)):
        (overlay / "chains" / f"{entry['key']}.json").write_text(json.dumps(entry, indent=2) + "\n", encoding="utf-8")
    return overlay


def inline_chain(chain: registrylab.Chain) -> dict[str, Any]:
    """registry-lab's entry in the inline shape indexer-lab's ``chain_info`` takes, checks included."""
    out: dict[str, Any] = {"family": chain.family, "name": chain.name, "network": chain.network}
    if chain.chain_id is not None:
        out["chain_id"] = chain.chain_id
    if chain.genesis_hash:
        out["genesis_hash"] = chain.genesis_hash
    out["identity_checks"] = [
        {"method": c.method, "params": list(c.params), "expect": c.expect, **({"field": c.field} if c.field else {})}
        for c in chain.identity_checks()
    ]
    return out


CHAINS = ("bitcoin-regtest", "geth-dev", "solana-local")


def _checks(checks: Any) -> list[tuple[str, tuple[Any, ...], str, str | None]]:
    """Comparable form: a chain ID as a number (registry-lab writes 0x539, rpc-mesh 1337), hashes lower-case."""
    out = []
    for c in checks:
        expect = str(int(str(c.expect), 0)) if c.method == "eth_chainId" else str(c.expect)
        out.append((c.method, tuple(c.params), expect if c.method == "getGenesisHash" else expect.lower(), c.field))
    return out


def write_bundle(registry: registrylab.Registry, path: Path, report: Report) -> Path:
    """``registry-lab export`` of the registry, and proof that rpc-mesh reads the same checks from it."""
    from rpcmesh.chains import load_bundle

    _write_json(path, registry.export())
    loaded = load_bundle(path)
    for key in CHAINS:
        ours = _checks(registry.chain(key).identity_checks())
        theirs = _checks(loaded.get(key).identity_checks())
        if ours != theirs:
            raise RpcError(f"rpc-mesh reads other identity checks for {key} from {path}: {theirs} != {ours}")
    report.ok(f"wrote {path}: rpc-mesh reads registry-lab's own checks for {', '.join(CHAINS)}")
    return path


def mesh_config(bundle: Path, nodes: Nodes) -> dict[str, Any]:
    """Endpoints and auth only: every chain's identity comes from registry-lab's exported bundle."""
    endpoints = {"bitcoin-regtest": nodes.bitcoin, "geth-dev": nodes.geth, "solana-local": nodes.solana}
    chains: dict[str, Any] = {}
    for key in CHAINS:
        chains[key] = {"endpoints": [endpoints[key]], "allow_nonlocal": True, "timeout": 60}
    chains["bitcoin-regtest"].update(bitcoin_auth(nodes))
    return {"registry": str(bundle), "chains": chains}


def indexer_config(registry: registrylab.Registry, nodes: Nodes, database: str) -> dict[str, Any]:
    """indexer-lab reads geth through the mesh, which serves it at <mesh>/geth-dev."""
    return {
        "chain": "geth-dev",
        "chain_info": inline_chain(registry.chain("geth-dev")),
        "endpoints": [f"{nodes.mesh}/geth-dev"],
        "database": database,
        # geth will not trace block 0 ("genesis is not traceable"), and it holds no transactions.
        "start_block": 1,
        "confirmations": 0,
        "mesh": {"allow_nonlocal": True},
    }


def bootstrap(state: Path, nodes: Nodes, *, timeout: float = 180.0, reset_solana: bool = False) -> Report:
    report = Report()
    state.mkdir(parents=True, exist_ok=True)
    wait_for_nodes(nodes, timeout)
    report.ok("bitcoind, geth and the Solana validator answer")
    genesis = Client(nodes.solana).call("getGenesisHash")
    if not isinstance(genesis, str) or not genesis:
        raise RpcError(f"getGenesisHash answered {genesis!r}")
    pin_solana_genesis(state, genesis, reset=reset_solana, report=report)
    overlay = write_overlay(state, genesis)
    registry = registrylab.load(overlay)
    check_identity(bitcoin_client(nodes), registry.chain("bitcoin-regtest"), report)
    check_identity(Client(nodes.geth), registry.chain("geth-dev"), report)
    check_identity(Client(nodes.solana), registry.chain("solana-local"), report)
    bundle = write_bundle(registry, state / "chains.json", report)
    _write_json(state / "mesh.json", mesh_config(bundle, nodes))
    _write_json(state / "indexer.json", indexer_config(registry, nodes, "/index/geth-dev.sqlite"))
    report.ok(f"wrote {state / 'mesh.json'} and {state / 'indexer.json'}")
    return report


def write_indexer_config(state: Path, nodes: Nodes) -> Report:
    """Only indexer.json: the geth chain is fixed (chain ID 1337), so no node needs asking."""
    report = Report()
    state.mkdir(parents=True, exist_ok=True)
    overlay = state / "registry"
    (overlay / "chains").mkdir(parents=True, exist_ok=True)
    (overlay / "chains" / "geth-dev.json").write_text(json.dumps(GETH_DEV, indent=2) + "\n", encoding="utf-8")
    registry = registrylab.load(overlay)
    _write_json(state / "indexer.json", indexer_config(registry, nodes, "/index/geth-dev.sqlite"))
    report.ok(f"wrote {state / 'indexer.json'}")
    return report


def rpcauth(user: str, password: str, salt: str) -> str:
    """Bitcoin Core's ``-rpcauth`` value, as share/rpcauth/rpcauth.py makes it."""
    digest = hmac.new(salt.encode(), password.encode(), hashlib.sha256).hexdigest()
    return f"{user}:{salt}${digest}"


def k8s_secret(namespace: str = "orchestra-lab", user: str = "orchestra") -> str:
    """A Secret with a fresh random password and its ``-rpcauth`` line, made at deploy time, never committed."""
    password = secrets.token_hex(32)
    auth = rpcauth(user, password, secrets.token_hex(16))
    return (
        "apiVersion: v1\nkind: Secret\nmetadata:\n"
        f"  name: bitcoind-rpc\n  namespace: {namespace}\n"
        "type: Opaque\nstringData:\n"
        f"  user: {user}\n  password: {password}\n  rpcauth: {auth}\n"
    )


def _write_json(path: Path, data: Any) -> None:
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    tmp.replace(path)
