"""The repo's rules for compose.yaml, k8s/ and the Dockerfiles, checked in code.

``orchestra-lab lint`` and the tests run :meth:`Layout.problems`; CI fails on any.

* Every image is pinned by digest and comes from its project's own publisher,
  or is built here (``orchestra-lab/*``) from such images.
* The nodes sit only on networks with no route out; only rpc-mesh and
  indexer-lab's API are published, and only on 127.0.0.1.
* No password, key or token is written in the repo.
* Kubernetes runs the same images, the same node flags, and nothing that can
  be reached from outside the cluster or reach out of the namespace.
"""

from __future__ import annotations

import re
from collections.abc import Iterator, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

#: Who publishes each image, and why it counts as official.
OFFICIAL: dict[str, str] = {
    "python": "Docker Official Image",
    "debian": "Docker Official Image",
    "ethereum/client-go": "published by the go-ethereum team",
    "anzaxyz/agave": "published by Anza, the Agave validator's maintainers",
}
BUILT_HERE = "orchestra-lab/"
NODES = ("bitcoind", "geth", "solana")
PUBLISHED = {"mesh": 8645, "indexer-api": 8700}
DIGEST = re.compile(r"^(?P<name>[a-z0-9./_-]+):(?P<tag>[\w.-]+)@sha256:[0-9a-f]{64}$")
SECRET_WORDS = re.compile(r"-rpcpassword=|-rpcuser=|BEGIN [A-Z ]*PRIVATE KEY|ghp_[A-Za-z0-9]{20,}|AKIA[0-9A-Z]{16}")


def _yaml() -> Any:
    try:
        import yaml
    except ImportError:  # pragma: no cover - the dev extra has it
        raise SystemExit("orchestra-lab lint needs PyYAML: pip install 'orchestra-lab[dev]'") from None
    return yaml


def _resolve(ref: str, args: Mapping[str, str]) -> str:
    return re.sub(r"\$\{(\w+)\}", lambda v: args.get(v.group(1), v.group(0)), ref)


def image_name(image: str) -> str:
    name = image.split("@", 1)[0].rsplit(":", 1)[0]
    return name.removeprefix("docker.io/").removeprefix("library/")


@dataclass
class Layout:
    root: Path
    compose: Mapping[str, Any]
    k8s: list[Mapping[str, Any]]

    @classmethod
    def load(cls, root: Path) -> Layout:
        yaml = _yaml()
        compose = yaml.safe_load((root / "compose.yaml").read_text(encoding="utf-8"))
        docs: list[Mapping[str, Any]] = []
        for path in sorted((root / "k8s").glob("*.yaml")):
            if path.name == "kustomization.yaml":
                continue
            docs.extend(d for d in yaml.safe_load_all(path.read_text(encoding="utf-8")) if d)
        return cls(root, compose, docs)

    # -- views -----------------------------------------------------------------

    @property
    def services(self) -> Mapping[str, Mapping[str, Any]]:
        services: Mapping[str, Mapping[str, Any]] = self.compose.get("services", {})
        return services

    def dockerfile_bases(self) -> dict[str, list[str]]:
        """Each Dockerfile's base images, with ARG defaults resolved."""
        out: dict[str, list[str]] = {}
        for path in sorted((self.root / "docker").glob("*/Dockerfile")):
            args: dict[str, str] = {}
            bases: list[str] = []
            for line in path.read_text(encoding="utf-8").splitlines():
                if m := re.match(r"^ARG (\w+)=(\S+)$", line):
                    args.setdefault(m.group(1), m.group(2))
                elif m := re.match(r"^FROM (\S+)", line):
                    bases.append(_resolve(m.group(1), args))
            out[str(path.relative_to(self.root))] = bases
        return out

    def k8s_containers(self) -> Iterator[tuple[str, Mapping[str, Any], Mapping[str, Any]]]:
        """(workload name, pod spec, container) for every container and init container."""
        for doc in self.k8s:
            spec = doc.get("spec", {})
            pod = spec.get("template", {}).get("spec")
            if not pod:
                continue
            for container in [*pod.get("initContainers", []), *pod.get("containers", [])]:
                yield doc["metadata"]["name"], pod, container

    def images(self) -> dict[str, str]:
        """Every image reference, keyed by where it is used."""
        out = {f"compose:{name}": svc["image"] for name, svc in self.services.items() if "image" in svc}
        for path, bases in self.dockerfile_bases().items():
            for i, base in enumerate(bases):
                if base in {"fetch", "wheels"}:  # earlier build stages
                    continue
                out[f"{path}[{i}]"] = base
        for workload, _, container in self.k8s_containers():
            out[f"k8s:{workload}/{container['name']}"] = container["image"]
        return out

    # -- rules -----------------------------------------------------------------

    def problems(self) -> list[str]:
        return [
            *self._image_problems(),
            *self._network_problems(),
            *self._secret_problems(),
            *self._k8s_problems(),
        ]

    def _image_problems(self) -> Iterator[str]:
        for where, image in self.images().items():
            if image.startswith(BUILT_HERE):
                if where.startswith("compose:") and "build" not in self.services[where.split(":", 1)[1]]:
                    yield f"{where}: {image} is meant to be built here, but has no build section"
                if image.endswith(":latest") or ":" not in image:
                    yield f"{where}: {image} needs a version tag"
                continue
            if not DIGEST.match(image):
                yield f"{where}: {image} is not pinned as name:tag@sha256:digest"
            elif image_name(image) not in OFFICIAL:
                yield f"{where}: {image_name(image)} is not on the list of official publishers"

    def _network_problems(self) -> Iterator[str]:
        networks = self.compose.get("networks", {})
        internal = {name for name, net in networks.items() if (net or {}).get("internal") is True}
        if "chain" not in internal:
            yield "compose: the chain network must be internal (no route out)"
        for name, svc in self.services.items():
            nets = svc.get("networks", [])
            if name in NODES and set(nets) - internal:
                yield f"compose:{name}: a node may only join internal networks, not {sorted(set(nets) - internal)}"
            for port in svc.get("ports", []):
                if not str(port).startswith("127.0.0.1:"):
                    yield f"compose:{name}: port {port} must be published on 127.0.0.1 only"
            if svc.get("ports") and name not in PUBLISHED:
                yield f"compose:{name}: only {', '.join(PUBLISHED)} are published"
            if svc.get("network_mode") == "host" or svc.get("privileged"):
                yield f"compose:{name}: no host networking, no privileged containers"
        for name, port in PUBLISHED.items():
            if f"127.0.0.1:{port}:{port}" not in self.services.get(name, {}).get("ports", []):
                yield f"compose:{name}: expected to publish 127.0.0.1:{port}"

    def _secret_problems(self) -> Iterator[str]:
        for path in sorted(self.root.rglob("*")):
            parts = path.relative_to(self.root).parts
            if not path.is_file() or parts[0] in {".git", ".venv", "build", "dist"} or "__pycache__" in parts:
                continue
            if path.suffix not in {".yaml", ".yml", ".json", ".py", ".sh", ".toml", ".md", ""}:
                continue
            text = path.read_text(encoding="utf-8", errors="replace")
            for match in SECRET_WORDS.finditer(text):
                line = text.count("\n", 0, match.start()) + 1
                if path.name == "layout.py":  # the pattern itself
                    continue
                yield f"{path.relative_to(self.root)}:{line}: looks like a credential ({match.group(0)[:20]}…)"
        for name, svc in self.services.items():
            env = svc.get("environment") or {}
            items = env.items() if isinstance(env, Mapping) else (e.split("=", 1) + [""] for e in env)
            for key, value in items:
                if re.search(r"PASS|SECRET|TOKEN|KEY", str(key)) and value:
                    yield f"compose:{name}: {key} has a value written in the file"

    def _k8s_problems(self) -> Iterator[str]:
        compose_images = {name: svc.get("image") for name, svc in self.services.items()}
        k8s_node_args: dict[str, list[str]] = {}
        for doc in self.k8s:
            kind = doc.get("kind")
            name = doc.get("metadata", {}).get("name")
            if kind == "Service" and doc.get("spec", {}).get("type", "ClusterIP") != "ClusterIP":
                yield f"k8s:{name}: Services stay ClusterIP (nothing reachable from outside the cluster)"
            if kind == "Secret":
                yield f"k8s:{name}: no Secret is committed; `orchestra-lab k8s-secret` makes one at deploy time"
        for workload, pod, container in self.k8s_containers():
            where = f"k8s:{workload}/{container['name']}"
            if pod.get("enableServiceLinks") is not False:
                yield f"{where}: set enableServiceLinks: false (geth reads GETH_PORT=tcp://... as a flag)"
            if pod.get("hostNetwork") or pod.get("hostPID"):
                yield f"{where}: no host networking"
            if any("hostPath" in v for v in pod.get("volumes", [])):
                yield f"{where}: no hostPath volumes"
            if (container.get("securityContext") or {}).get("privileged"):
                yield f"{where}: no privileged containers"
            for var in container.get("env", []):
                if "value" in var and re.search(r"PASS|SECRET|TOKEN|KEY", var["name"]):
                    yield f"{where}: {var['name']} has a value written in the manifest"
            if workload in NODES:
                k8s_node_args[workload] = [*container.get("command", []), *container.get("args", [])]
                if container["image"] != compose_images.get(workload):
                    yield f"{where}: runs {container['image']}, compose runs {compose_images.get(workload)}"
            elif container["image"] != compose_images.get("mesh"):
                yield f"{where}: runs {container['image']}, the tools image is {compose_images.get('mesh')}"
        for node in NODES:
            if node not in k8s_node_args:
                yield f"k8s: no workload named {node}"
        if not any(d.get("kind") == "NetworkPolicy" for d in self.k8s):
            yield "k8s: a NetworkPolicy must keep the namespace local-only"
        # Same node flags on both sides, except where Kubernetes must differ (auth, allowed IPs).
        for node in ("geth",):
            compose_args = [str(a) for a in self.services[node].get("command", [])]
            if compose_args != k8s_node_args.get(node):
                yield f"k8s:{node}: flags differ from compose.yaml"
        compose_btc = [a for a in self.services["bitcoind"].get("command", []) if not a.startswith(("-rpc",))]
        k8s_btc = [a for a in k8s_node_args.get("bitcoind", []) if not a.startswith(("-rpc",))]
        if compose_btc != k8s_btc:
            yield "k8s:bitcoind: flags differ from compose.yaml (other than -rpc* auth and allowed IPs)"
