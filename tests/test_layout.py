"""The repo follows its own rules, and each rule catches the mistake it is for."""

from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest
import yaml

from orchestralab.layout import OFFICIAL, Layout

ROOT = Path(__file__).resolve().parent.parent


def test_the_repo_passes() -> None:
    assert Layout.load(ROOT).problems() == []


@pytest.fixture
def copy(tmp_path: Path) -> Path:
    for name in ("compose.yaml", "k8s", "docker"):
        src = ROOT / name
        (shutil.copytree if src.is_dir() else shutil.copy)(src, tmp_path / name)
    return tmp_path


def edit_compose(root: Path, change) -> None:
    data = yaml.safe_load((root / "compose.yaml").read_text())
    change(data)
    (root / "compose.yaml").write_text(yaml.safe_dump(data, sort_keys=False))


def edit_k8s(root: Path, name: str, change) -> None:
    path = root / "k8s" / name
    docs = list(yaml.safe_load_all(path.read_text()))
    change(docs)
    path.write_text(yaml.safe_dump_all(docs, sort_keys=False))


def problems(root: Path) -> str:
    return "\n".join(Layout.load(root).problems())


def test_an_unpinned_image_is_caught(copy: Path) -> None:
    edit_compose(copy, lambda d: d["services"]["geth"].update(image="ethereum/client-go:latest"))
    assert "compose:geth: ethereum/client-go:latest is not pinned" in problems(copy)


def test_an_unofficial_image_is_caught(copy: Path) -> None:
    edit_compose(copy, lambda d: d["services"]["geth"].update(image="someone/geth:1.0@sha256:" + "a" * 64))
    assert "someone/geth is not on the list of official publishers" in problems(copy)


def test_an_unpinned_dockerfile_base_is_caught(copy: Path) -> None:
    path = copy / "docker" / "tools" / "Dockerfile"
    path.write_text(path.read_text().replace("@sha256:", "-x@nodigest:", 1))
    assert "docker/tools/Dockerfile[0]" in problems(copy)


def test_a_port_on_every_interface_is_caught(copy: Path) -> None:
    edit_compose(copy, lambda d: d["services"]["mesh"].update(ports=["8645:8645"]))
    text = problems(copy)
    assert "compose:mesh: port 8645:8645 must be published on 127.0.0.1 only" in text


def test_a_node_with_a_route_out_is_caught(copy: Path) -> None:
    edit_compose(copy, lambda d: d["services"]["geth"].update(networks=["chain", "edge"]))
    assert "compose:geth: a node may only join internal networks" in problems(copy)


def test_an_open_chain_network_is_caught(copy: Path) -> None:
    edit_compose(copy, lambda d: d["networks"]["chain"].pop("internal"))
    assert "the chain network must be internal" in problems(copy)


def test_a_published_node_is_caught(copy: Path) -> None:
    edit_compose(copy, lambda d: d["services"]["bitcoind"].update(ports=["127.0.0.1:18443:18443"]))
    assert "compose:bitcoind: only mesh, indexer-api are published" in problems(copy)


def test_a_written_password_is_caught(copy: Path) -> None:
    edit_compose(copy, lambda d: d["services"]["bitcoind"]["command"].append("-rpc" + "password=hunter2"))
    text = problems(copy)
    assert "looks like a credential" in text


def test_an_env_secret_is_caught(copy: Path) -> None:
    edit_compose(copy, lambda d: d["services"]["mesh"].update(environment={"ORCHESTRA_BITCOIN_PASSWORD": "x"}))
    assert "ORCHESTRA_BITCOIN_PASSWORD has a value written in the file" in problems(copy)


def test_a_committed_k8s_secret_is_caught(copy: Path) -> None:
    (copy / "k8s" / "secret.yaml").write_text("apiVersion: v1\nkind: Secret\nmetadata: {name: bitcoind-rpc}\n")
    assert "k8s:bitcoind-rpc: no Secret is committed" in problems(copy)


def test_a_reachable_k8s_service_is_caught(copy: Path) -> None:
    edit_k8s(copy, "mesh.yaml", lambda docs: docs[0]["spec"].update(type="NodePort"))
    assert "k8s:mesh: Services stay ClusterIP" in problems(copy)


def test_k8s_and_compose_running_different_images_is_caught(copy: Path) -> None:
    def change(docs: list) -> None:
        docs[1]["spec"]["template"]["spec"]["containers"][0]["image"] = "ethereum/client-go:v1.17.10@sha256:" + "b" * 64

    edit_k8s(copy, "geth.yaml", change)
    assert "k8s:geth/geth: runs ethereum/client-go:v1.17.10" in problems(copy)


def test_k8s_and_compose_node_flags_differing_is_caught(copy: Path) -> None:
    edit_compose(copy, lambda d: d["services"]["geth"]["command"].append("--cache=4096"))
    assert "k8s:geth: flags differ from compose.yaml" in problems(copy)


def test_service_links_left_on_are_caught(copy: Path) -> None:
    edit_k8s(copy, "geth.yaml", lambda docs: docs[1]["spec"]["template"]["spec"].pop("enableServiceLinks"))
    assert "k8s:geth/geth: set enableServiceLinks: false" in problems(copy)


def test_no_networkpolicy_is_caught(copy: Path) -> None:
    (copy / "k8s" / "networkpolicy.yaml").unlink()
    assert "a NetworkPolicy must keep the namespace local-only" in problems(copy)


def test_host_paths_are_caught(copy: Path) -> None:
    def change(docs: list) -> None:
        docs[1]["spec"]["template"]["spec"]["volumes"] = [{"name": "x", "hostPath": {"path": "/"}}]

    edit_k8s(copy, "geth.yaml", change)
    assert "no hostPath volumes" in problems(copy)


def test_every_k8s_file_is_in_the_kustomization() -> None:
    listed = yaml.safe_load((ROOT / "k8s" / "kustomization.yaml").read_text())["resources"]
    present = sorted(p.name for p in (ROOT / "k8s").glob("*.yaml") if p.name != "kustomization.yaml")
    assert sorted(listed) == present


def test_the_publishers_are_named() -> None:
    assert set(OFFICIAL) == {"python", "debian", "ethereum/client-go", "anzaxyz/agave"}


def test_the_seccomp_profile_is_dockers_default_plus_io_uring_only() -> None:
    profile = json.loads((ROOT / "docker" / "agave" / "seccomp.json").read_text())
    assert profile["defaultAction"] == "SCMP_ACT_ERRNO"
    rules = profile["syscalls"]
    uring = [r for r in rules if any("io_uring" in n for n in r["names"])]
    assert uring == [{"names": ["io_uring_enter", "io_uring_register", "io_uring_setup"], "action": "SCMP_ACT_ALLOW"}]
    assert rules[-1] == uring[0]  # appended, nothing else touched
    # moby/profiles seccomp v0.3.0 default.json has 60 rules; the 61st is the one above.
    assert len(rules) == 61
