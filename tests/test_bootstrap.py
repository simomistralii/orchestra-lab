"""The bootstrap against fake nodes: identity checks, trust on first use, the configs it writes."""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
from pathlib import Path
from typing import Any

import pytest
import yaml
from conftest import FakeError

from orchestralab import bootstrap as boot
from orchestralab.jsonrpc import RpcError

REGTEST = "0f9188f13cb7b2c71f2a335e3a4fc328bf5beb436012afca590b1a11466e2206"
GENESIS_A = "4gjv9phbZQTqjPbb4tpb5YjLxzdDbwLkKu3jMcKToShc"
GENESIS_B = "2iqSJWdP69MnYyk92WowYt8dyvkC5Kw5sgXrH29Xa9Yz"


def bitcoin(cookie: str, chain: str = "regtest", genesis: str = REGTEST):
    expected = "Basic " + base64.b64encode(cookie.encode()).decode()

    def handler(method: str, params: list[Any], headers: dict[str, str]) -> Any:
        if headers.get("Authorization") != expected:
            raise FakeError("unauthorized")
        if method == "getblockchaininfo":
            return {"chain": chain, "blocks": 0}
        if method == "getblockhash":
            assert params == [0]
            return genesis
        raise FakeError(f"unexpected {method}")

    return handler


def geth(chain_id: int = 1337):
    def handler(method: str, params: list[Any], headers: dict[str, str]) -> Any:
        if method == "eth_chainId":
            return hex(chain_id)
        raise FakeError(f"unexpected {method}")

    return handler


def solana(genesis: str):
    def handler(method: str, params: list[Any], headers: dict[str, str]) -> Any:
        return {"getHealth": "ok", "getGenesisHash": genesis}[method]

    return handler


@pytest.fixture
def world(tmp_path: Path, fake_node: Any):
    cookie = "__cookie__:" + "ab" * 32
    (tmp_path / "cookie").write_text(cookie)

    def make(*, btc: Any = None, eth: Any = None, sol: Any = None) -> boot.Nodes:
        return boot.Nodes(
            bitcoin=fake_node(btc or bitcoin(cookie)).url,
            bitcoin_cookie=str(tmp_path / "cookie"),
            geth=fake_node(eth or geth()).url,
            solana=fake_node(sol or solana(GENESIS_A)).url,
            mesh="http://mesh:8645",
        )

    make.cookie = cookie  # type: ignore[attr-defined]
    return make


def test_bootstrap_checks_every_node_and_writes_configs_rpc_mesh_and_indexer_lab_accept(
    tmp_path: Path, world: Any
) -> None:
    state = tmp_path / "state"
    report = boot.bootstrap(state, world(), timeout=5)
    text = "\n".join(report.lines)
    for line in (
        f"bitcoin-regtest: getblockhash = {REGTEST}",
        "bitcoin-regtest: getblockchaininfo = regtest",
        "geth-dev: eth_chainId = 0x539",
        f"solana-local: getGenesisHash = {GENESIS_A}",
        f"solana-local: genesis {GENESIS_A} recorded (first start)",
    ):
        assert line in text

    from indexerlab.config import load as load_indexer_config
    from rpcmesh.config import load_config as load_mesh_config

    raw = json.loads((state / "mesh.json").read_text())
    assert raw["registry"] == str(state / "chains.json")  # identities come from the bundle, none inline
    assert all(set(c) <= {"endpoints", "allow_nonlocal", "timeout", "cookie_file"} for c in raw["chains"].values())
    assert json.loads((state / "chains.json").read_text())["format"] == "registry-lab/1"
    mesh = load_mesh_config(state / "mesh.json")
    assert sorted(mesh.chains) == ["bitcoin-regtest", "geth-dev", "solana-local"]
    sol = mesh.chains["solana-local"].info
    assert [(c.method, c.expect) for c in sol.identity_checks()] == [("getGenesisHash", GENESIS_A)]
    btc = [(c.method, c.expect) for c in mesh.chains["bitcoin-regtest"].info.identity_checks()]
    assert btc == [("getblockhash", REGTEST), ("getblockchaininfo", "regtest")]
    assert mesh.chains["geth-dev"].info.chain_id == 1337
    assert "wrote" in text and "rpc-mesh reads registry-lab's own checks" in text
    assert mesh.chains["bitcoin-regtest"].cookie_file == str(tmp_path / "cookie")

    indexer = json.loads((state / "indexer.json").read_text())
    assert indexer["endpoints"] == ["http://mesh:8645/geth-dev"] and indexer["start_block"] == 1
    load_indexer_config(state / "indexer.json")  # indexer-lab's own validation


def test_a_new_solana_genesis_is_refused_unless_reset(tmp_path: Path, world: Any) -> None:
    state = tmp_path / "state"
    boot.bootstrap(state, world(), timeout=5)
    with pytest.raises(RpcError, match="recorded on first start"):
        boot.bootstrap(state, world(sol=solana(GENESIS_B)), timeout=5)
    report = boot.bootstrap(state, world(sol=solana(GENESIS_B)), timeout=5, reset_solana=True)
    assert any(f"genesis {GENESIS_B} recorded" in line for line in report.lines)
    report = boot.bootstrap(state, world(sol=solana(GENESIS_B)), timeout=5)
    assert any("matches the one recorded" in line for line in report.lines)


@pytest.mark.parametrize(
    ("node", "message"),
    [
        ("eth", "eth_chainId answered '0x1'"),
        ("btc-chain", "getblockchaininfo answered 'main'"),
        ("btc-genesis", "getblockhash answered '00000000"),
    ],
)
def test_a_node_on_the_wrong_chain_stops_the_bootstrap(tmp_path: Path, world: Any, node: str, message: str) -> None:
    cookie = world.cookie
    nodes = {
        "eth": lambda: world(eth=geth(1)),
        "btc-chain": lambda: world(btc=bitcoin(cookie, chain="main")),
        "btc-genesis": lambda: world(btc=bitcoin(cookie, genesis="00000000" + "0" * 56)),
    }[node]()
    with pytest.raises(RpcError, match=message):
        boot.bootstrap(tmp_path / "state", nodes, timeout=5)
    assert not (tmp_path / "state" / "mesh.json").exists()


def test_with_a_password_the_mesh_gets_the_variable_name_not_the_password(tmp_path: Path, fake_node: Any) -> None:
    password = "p" * 64
    nodes = boot.Nodes(
        bitcoin=fake_node(bitcoin(f"orchestra:{password}")).url,
        bitcoin_cookie="/nonexistent",
        geth=fake_node(geth()).url,
        solana=fake_node(solana(GENESIS_A)).url,
        bitcoin_password=password,
    )
    boot.bootstrap(tmp_path, nodes, timeout=5)
    text = (tmp_path / "mesh.json").read_text()
    assert password not in text
    btc = json.loads(text)["chains"]["bitcoin-regtest"]
    assert btc["username"] == "orchestra" and btc["password_env"] == boot.PASSWORD_ENV and "cookie_file" not in btc


def test_the_bundle_check_catches_rpc_mesh_reading_other_checks(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import registrylab
    from rpcmesh import chains

    overlay = boot.write_overlay(tmp_path, GENESIS_A)
    registry = registrylab.load(overlay)
    real = chains.load_bundle

    def drop_solana_genesis(path: Any) -> Any:
        data = json.loads(Path(path).read_text())
        for entry in data["chains"]:
            if entry["key"] == "solana-local":
                entry["genesis"] = None
        Path(path).write_text(json.dumps(data))
        return real(path)

    monkeypatch.setattr(chains, "load_bundle", drop_solana_genesis)
    with pytest.raises(RpcError, match="rpc-mesh reads other identity checks for solana-local"):
        boot.write_bundle(registry, tmp_path / "chains.json", boot.Report())


def test_nodes_from_env() -> None:
    nodes = boot.Nodes.from_env({"ORCHESTRA_GETH_URL": "http://g:1", "ORCHESTRA_BITCOIN_PASSWORD": "x"})
    assert nodes.geth == "http://g:1" and nodes.bitcoin_password == "x" and nodes.solana == "http://solana:8899"


def test_indexer_only_needs_no_node(tmp_path: Path) -> None:
    boot.write_indexer_config(tmp_path, boot.Nodes())
    from indexerlab.config import load as load_config

    load_config(tmp_path / "indexer.json")
    assert not (tmp_path / "mesh.json").exists()


def test_rpcauth_is_bitcoin_cores_hmac() -> None:
    line = boot.rpcauth("orchestra", "secret", "00ff")
    user, rest = line.split(":")
    salt, digest = rest.split("$")
    assert user == "orchestra" and salt == "00ff"
    assert digest == hmac.new(b"00ff", b"secret", hashlib.sha256).hexdigest()


def test_k8s_secret_is_fresh_each_time_and_consistent() -> None:
    first, second = yaml.safe_load(boot.k8s_secret()), yaml.safe_load(boot.k8s_secret())
    assert first["kind"] == "Secret" and first["metadata"] == {"name": "bitcoind-rpc", "namespace": "orchestra-lab"}
    data = first["stringData"]
    assert data["password"] != second["stringData"]["password"] and len(data["password"]) == 64
    salt = data["rpcauth"].split(":")[1].split("$")[0]
    assert data["rpcauth"] == boot.rpcauth(data["user"], data["password"], salt)


def test_a_bad_cookie_file_is_reported(tmp_path: Path) -> None:
    (tmp_path / "c").write_text("nocolon")
    with pytest.raises(RpcError, match="not a Bitcoin Core cookie"):
        boot.read_cookie(str(tmp_path / "c"))
