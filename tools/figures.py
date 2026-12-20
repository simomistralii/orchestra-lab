"""Draw the README's figures and tables from the repo itself.

Nothing in these pictures is typed by hand:

* ``banner.svg``   the three nodes, the mesh and the indexer, with the versions
                   and digests read from compose.yaml and the Dockerfiles;
* ``topology.svg`` every service on its network, what is published where, and
                   which way the calls go, read from compose.yaml;
* ``startup.svg``  the order ``docker compose up`` starts things in, computed
                   from the ``depends_on`` graph.

The README blocks between ``<!-- name:start -->`` and ``<!-- name:end -->``
markers (services, startup, checks, k8s) come from the same sources and from
``orchestralab.demo.CHECKS``.

    python tools/figures.py           # rewrite docs/assets/*.svg and the README blocks
    python tools/figures.py --check   # exit 1 if anything committed is stale

``tests/test_figures.py`` runs the check, so a change that would change a
picture or a table fails CI until they are redrawn.
"""

from __future__ import annotations

import argparse
import re
import sys
from collections.abc import Mapping
from html import escape
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

import yaml  # noqa: E402

from orchestralab import __version__  # noqa: E402
from orchestralab.demo import CHECKS  # noqa: E402
from orchestralab.layout import NODES, OFFICIAL, Layout, image_name  # noqa: E402

ASSETS = ROOT / "docs" / "assets"
README = ROOT / "README.md"

BG_0, BG_1 = "#060a14", "#0e1730"
GRID = "#15213b"
INK, INK_2, INK_3 = "#eef2ff", "#97a3c2", "#5d6a8c"
CYAN, VIOLET, GREEN, RED, AMBER, ORANGE = "#22d3ee", "#a78bfa", "#34d399", "#fb7185", "#fbbf24", "#fb923c"
MONO = "ui-monospace, SFMono-Regular, Menlo, Consolas, 'Liberation Mono', monospace"
SANS = "-apple-system, 'Segoe UI', Inter, Helvetica, Arial, sans-serif"
ACCENT = ORANGE

NODE_INFO: dict[str, tuple[str, str]] = {
    "bitcoind": ("Bitcoin Core", "regtest"),
    "geth": ("geth", "--dev · chain 1337"),
    "solana": ("Agave", "test validator"),
}
NODE_COLOR = {"bitcoind": AMBER, "geth": VIOLET, "solana": GREEN}
ROLE: dict[str, str] = {
    "bitcoind": "Bitcoin Core, regtest",
    "geth": "geth --dev, chain ID 1337, archive",
    "solana": "Agave's solana-test-validator",
    "bootstrap": "checks each node with registry-lab, writes the configs, exits",
    "mesh": "rpc-mesh: one URL per chain, identity and health checks",
    "indexer": "indexer-lab sync, reading geth through the mesh",
    "indexer-api": "indexer-lab's read-only HTTP API",
    "demo": "seeds transactions, checks everyone saw them (profile demo)",
}

STYLE = """<style>
@keyframes dash{to{stroke-dashoffset:-56}}
@keyframes pulse{0%,100%{opacity:.35}50%{opacity:1}}
@keyframes rise{from{opacity:0;transform:translateY(6px)}to{opacity:1;transform:none}}
@keyframes blink{0%,100%{opacity:1}50%{opacity:.25}}
.wire{stroke-dasharray:8 20;animation:dash 1.8s linear infinite}
.pulse{animation:pulse 2.6s ease-in-out infinite}
.rise{animation:rise .6s ease-out both}
.blink{animation:blink 1.4s steps(2) infinite}
@media (prefers-reduced-motion: reduce){.wire,.pulse,.blink,.rise{animation:none}}
</style>"""


def _defs() -> str:
    return (
        "<defs>"
        f'<linearGradient id="bg" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stop-color="{BG_0}"/>'
        f'<stop offset="1" stop-color="{BG_1}"/></linearGradient>'
        f'<pattern id="grid" width="26" height="26" patternUnits="userSpaceOnUse"><path d="M26 0H0V26" fill="none" '
        f'stroke="{GRID}" stroke-width="1"/></pattern>'
        f'<linearGradient id="beam" x1="0" x2="1"><stop offset="0" stop-color="{ACCENT}"/>'
        f'<stop offset="1" stop-color="{CYAN}"/></linearGradient>'
        '<filter id="glow" x="-50%" y="-50%" width="200%" height="200%"><feGaussianBlur stdDeviation="4" result="b"/>'
        '<feMerge><feMergeNode in="b"/><feMergeNode in="SourceGraphic"/></feMerge></filter>'
        '<marker id="arrow" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto">'
        f'<path d="M0 0L10 5L0 10z" fill="{INK_2}"/></marker>'
        "</defs>"
    )


def _svg(width: int, height: int, label: str, body: list[str]) -> str:
    head = (
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" viewBox="0 0 {width} {height}" '
        f'role="img" aria-label="{escape(label)}">\n<title>{escape(label)}</title>\n{_defs()}\n{STYLE}\n'
        f'<rect width="{width}" height="{height}" rx="18" fill="url(#bg)"/>\n'
        f'<rect width="{width}" height="{height}" rx="18" fill="url(#grid)" opacity=".55"/>\n'
    )
    return head + "\n".join(body) + "\n</svg>\n"


def _text(x: float, y: float, text: str, *, size: int = 14, color: str = INK, font: str = SANS, **kw: Any) -> str:
    attrs = " ".join(f'{k.replace("_", "-")}="{v}"' for k, v in kw.items())
    return (
        f'<text x="{x:g}" y="{y:g}" font-family="{font}" font-size="{size}" fill="{color}" {attrs}>'
        f"{escape(text)}</text>"
    )


def _chip(x: float, y: float, w: float, h: float, color: str, title: str, sub: str, *, delay: float = 0) -> str:
    return (
        f'<g class="rise" style="animation-delay:{delay:.2f}s">'
        f'<rect x="{x:g}" y="{y:g}" width="{w:g}" height="{h:g}" rx="12" fill="{BG_0}" stroke="{color}" '
        f'stroke-width="1.6"/>'
        f'<circle class="pulse" cx="{x + 16:g}" cy="{y + 18:g}" r="4" fill="{color}" filter="url(#glow)"/>'
        + _text(x + 28, y + 23, title, size=15, weight="600", font_weight="600")
        + _text(x + 16, y + h - 14, sub, size=12, color=INK_2, font=MONO)
        + "</g>"
    )


def _wire(x1: float, y1: float, x2: float, y2: float, color: str, *, arrow: bool = False) -> str:
    mid = (x1 + x2) / 2
    marker = ' marker-end="url(#arrow)"' if arrow else ""
    return (
        f'<path d="M{x1:g} {y1:g} C{mid:g} {y1:g} {mid:g} {y2:g} {x2:g} {y2:g}" fill="none" stroke="{color}" '
        f'stroke-opacity=".35" stroke-width="1.4"{marker}/>'
        f'<path class="wire" d="M{x1:g} {y1:g} C{mid:g} {y1:g} {mid:g} {y2:g} {x2:g} {y2:g}" fill="none" '
        f'stroke="{color}" stroke-width="2"/>'
    )


# --- facts read from the repo --------------------------------------------------


class Facts:
    def __init__(self) -> None:
        self.layout = Layout.load(ROOT)
        self.compose = self.layout.compose
        self.services: Mapping[str, Mapping[str, Any]] = self.layout.services

    def version(self, service: str) -> str:
        image = self.services[service]["image"]
        if service == "bitcoind":
            text = (ROOT / "docker" / "bitcoind" / "Dockerfile").read_text()
            m = re.search(r"^ARG BITCOIN_VERSION=(\S+)$", text, re.M)
            assert m, "no BITCOIN_VERSION"
            return m.group(1)
        return image.split("@")[0].rsplit(":", 1)[1].lstrip("v")

    def digest(self, service: str) -> str:
        image = self.services[service]["image"]
        return image.split("@sha256:")[1][:12] if "@sha256:" in image else ""

    def published(self) -> dict[str, str]:
        return {name: svc["ports"][0] for name, svc in self.services.items() if svc.get("ports")}

    def networks(self, service: str) -> list[str]:
        nets: list[str] = list(self.services[service].get("networks", []))
        return nets

    def subnet(self) -> str:
        subnet: str = self.compose["networks"]["chain"]["ipam"]["config"][0]["subnet"]
        return subnet

    def stages(self) -> list[list[str]]:
        """Services grouped by when compose can start them (longest depends_on chain)."""
        depth: dict[str, int] = {}

        def level(name: str) -> int:
            if name not in depth:
                deps = self.services[name].get("depends_on", {})
                depth[name] = 1 + max((level(d) for d in deps), default=-1)
            return depth[name]

        for name in self.services:
            level(name)
        out: list[list[str]] = [[] for _ in range(max(depth.values()) + 1)]
        for name in self.services:
            out[depth[name]].append(name)
        return out

    def condition(self, service: str) -> str:
        deps = self.services[service].get("depends_on", {})
        conds = sorted({str(v.get("condition", "")).replace("service_", "") for v in deps.values()})
        return ", ".join(conds)


# --- figures -------------------------------------------------------------------


def banner(f: Facts) -> str:
    w, h = 1200, 400
    body = [
        '<g class="rise">',
        _text(56, 84, "orchestra-lab", size=46, weight="700", font_weight="700"),
        _text(58, 116, "one command · three chains · one mesh · one index", size=18, color=INK_2),
        "</g>",
    ]
    y0 = 146
    for i, node in enumerate(NODES):
        name, sub = NODE_INFO[node]
        y = y0 + i * 66
        body.append(_chip(56, y, 300, 56, NODE_COLOR[node], f"{name} {f.version(node)}", sub, delay=0.15 * i))
        body.append(_wire(356, y + 28, 520, 240, NODE_COLOR[node]))
    body.append(_chip(520, 208, 220, 64, CYAN, "rpc-mesh", "identity · health · quorum", delay=0.5))
    body.append(_wire(740, 240, 860, 186, ACCENT, arrow=True))
    body.append(_chip(860, 154, 284, 64, ACCENT, "indexer-lab", "geth history, hash-checked", delay=0.7))
    body.append(_wire(740, 240, 860, 290, GREEN, arrow=True))
    body.append(
        _chip(860, 258, 284, 64, GREEN, f"demo · {len(CHECKS)} checks", "seed → read back → verify", delay=0.85)
    )
    pins = sum(1 for img in f.layout.images().values() if "@sha256:" in img)
    body.append(
        _text(
            56,
            h - 34,
            f"{pins} image references pinned by digest · nodes on a network with no route out · "
            f"published on 127.0.0.1 only · v{__version__}",
            size=13,
            color=INK_3,
            font=MONO,
        )
    )
    body.append(f'<circle class="blink" cx="{w - 48}" cy="48" r="5" fill="{ACCENT}" filter="url(#glow)"/>')
    return _svg(w, h, "orchestra-lab: Bitcoin Core, geth and Agave behind rpc-mesh, indexed by indexer-lab", body)


def _vwire(x1: float, y1: float, x2: float, y2: float, color: str, *, bulge: float = 0, faint: bool = False) -> str:
    """A wire that leaves and arrives vertically; ``bulge`` pushes both ends' tangents down."""
    my = (y1 + y2) / 2
    c1, c2 = (y1 + bulge, y2 + bulge) if bulge else (my, my)
    d = f"M{x1:g} {y1:g} C{x1:g} {c1:g} {x2:g} {c2:g} {x2:g} {y2:g}"
    opacity = ".25" if faint else ".35"
    dash = ' stroke-dasharray="3 5"' if faint else ""
    base = (
        f'<path d="{d}" fill="none" stroke="{color}" stroke-opacity="{opacity}" stroke-width="1.4"{dash} '
        'marker-end="url(#arrow)"/>'
    )
    if faint:
        return base
    return base + f'<path class="wire" d="{d}" fill="none" stroke="{color}" stroke-width="2"/>'


def topology(f: Facts) -> str:
    w, h = 1200, 640
    cw, ch = 220, 64
    rows = {1: 130, 2: 300, 3: 470}
    cols = {1: 70, 2: 320, 3: 570}
    pos = {
        "bitcoind": (cols[1], rows[1]),
        "geth": (cols[2], rows[1]),
        "solana": (cols[3], rows[1]),
        "bootstrap": (cols[1], rows[2]),
        "mesh": (cols[2], rows[2]),
        "demo": (cols[1], rows[3]),
        "indexer": (cols[2], rows[3]),
        "indexer-api": (cols[3], rows[3]),
    }

    def top(n: str) -> tuple[float, float]:
        return pos[n][0] + cw / 2, pos[n][1]

    def bottom(n: str) -> tuple[float, float]:
        return pos[n][0] + cw / 2, pos[n][1] + ch

    body: list[str] = [
        _text(40, 44, "What runs where, and which way the calls go", size=20, weight="600", font_weight="600"),
        f'<rect x="40" y="70" width="780" height="{h - 100}" rx="16" fill="none" stroke="{CYAN}" '
        'stroke-opacity=".5" stroke-dasharray="6 6"/>',
        _text(60, 100, f"network chain · internal · {f.subnet()} · no route out", size=14, color=CYAN, font=MONO),
        f'<rect x="850" y="70" width="310" height="{h - 100}" rx="16" fill="none" stroke="{INK_3}" '
        'stroke-dasharray="6 6"/>',
        _text(870, 100, "this machine, 127.0.0.1 only", size=14, color=INK_2, font=MONO),
    ]
    # wires first, so the chips sit on top of them
    for node in NODES:
        body.append(_vwire(*top("bootstrap"), *bottom(node), INK_2, faint=True))
    for node in NODES:
        body.append(_vwire(*top("mesh"), *bottom(node), NODE_COLOR[node]))
    body.append(_vwire(*top("demo"), *bottom("mesh"), GREEN))
    body.append(_vwire(*top("indexer"), *bottom("mesh"), ACCENT))
    body.append(_vwire(*bottom("demo"), *bottom("indexer-api"), GREEN, bulge=70))
    body.append(_wire(cols[2] + cw, rows[3] + 40, cols[3], rows[3] + 40, ACCENT, arrow=True))
    published = f.published()
    for i, name in enumerate(("mesh", "indexer-api")):
        py = (rows[2], rows[3])[i]
        body.append(_wire(870, py + 32, pos[name][0] + cw + 4, py + 32, INK_2, arrow=True))
        body.append(_chip(870 + 20, py, 250, 64, INK_2, published[name].rsplit(":", 1)[0], f"→ {name}", delay=0.6))
    body.append(_text(870, h - 46, "nothing else is published", size=12, color=INK_3, font=MONO))
    subs = {
        "bootstrap": "registry-lab identity checks",
        "mesh": "rpc-mesh serve",
        "demo": "seed, then check",
        "indexer": "indexer-lab sync",
        "indexer-api": "indexer-lab serve",
    }
    colors = {"bootstrap": INK_2, "mesh": CYAN, "demo": GREEN, "indexer": ACCENT, "indexer-api": ACCENT}
    for i, node in enumerate(NODES):
        name, _ = NODE_INFO[node]
        body.append(_chip(*pos[node], cw, ch, NODE_COLOR[node], node, f"{name} {f.version(node)}", delay=0.1 * i))
    for name, sub in subs.items():
        body.append(_chip(*pos[name], cw, ch, colors[name], name, sub, delay=0.4))
    return _svg(w, h, "orchestra-lab topology: nodes on an internal network, rpc-mesh in front, indexer behind", body)


def startup(f: Facts) -> str:
    stages = f.stages()
    w = 1200
    h = 120 + 70 * max(len(s) for s in stages)
    body = [_text(40, 44, "docker compose up: what waits for what", size=20, weight="600", font_weight="600")]
    col = (w - 80) / len(stages)
    for i, stage in enumerate(stages):
        x = 40 + i * col
        for j, name in enumerate(sorted(stage)):
            color = NODE_COLOR.get(name, ACCENT if name.startswith("indexer") else CYAN if name == "mesh" else INK_2)
            sub = (
                "starts first"
                if i == 0
                else "after: " + f.condition(name).replace("completed_successfully", "it exits 0")
            )
            body.append(_chip(x + 6, 80 + j * 70, col - 24, 56, color, name, sub, delay=0.25 * i))
        if i:
            body.append(_wire(x - 18, 108, x + 4, 108, INK_2, arrow=True))
    return _svg(w, h, "orchestra-lab start order, from the depends_on graph in compose.yaml", body)


# --- README blocks ---------------------------------------------------------------


def services_table(f: Facts) -> str:
    rows = ["| service | what it is | image | network | published |", "| --- | --- | --- | --- | --- |"]
    for name, svc in f.services.items():
        image = svc["image"]
        if "@sha256:" in image:
            who = OFFICIAL[image_name(image)]
            shown = f"`{image.split('@')[0]}` @ `{f.digest(name)}…` ({who})"
        elif name == "bitcoind":
            shown = f"built here: Bitcoin Core {f.version(name)} release, SHA-256 checked, on Debian"
        else:
            shown = "built here: the labs on Python's official image"
        ports = ", ".join("`" + p.rsplit(":", 1)[0] + "`" for p in svc.get("ports", [])) or "–"
        rows.append(f"| `{name}` | {ROLE[name]} | {shown} | {', '.join(f.networks(name))} | {ports} |")
    return "\n".join(rows)


def startup_list(f: Facts) -> str:
    lines = []
    for i, stage in enumerate(f.stages()):
        names = sorted(stage)
        deps = {d: v for n in names for d, v in f.services[n].get("depends_on", {}).items()}
        after = ", ".join(
            f"`{d}` is {str(v.get('condition', '')).removeprefix('service_').replace('_', ' ')}"
            for d, v in deps.items()
        )
        after = after.replace("is completed", "has completed")
        lines.append(f"{i + 1}. {', '.join(f'`{n}`' for n in names)}" + (f", once {after}" if after else ", together"))
    return "\n".join(lines)


def checks_table() -> str:
    rows = ["| # | where | the demo checks that |", "| --- | --- | --- |"]
    rows += [f"| {i + 1} | {chain} | {check} |" for i, (chain, check) in enumerate(CHECKS)]
    return "\n".join(rows)


def k8s_table(f: Facts) -> str:
    rows = ["| file | objects |", "| --- | --- |"]
    for path in sorted((ROOT / "k8s").glob("*.yaml")):
        if path.name == "kustomization.yaml":
            continue
        docs = [d for d in yaml.safe_load_all(path.read_text(encoding="utf-8")) if d]
        rows.append(
            f"| [`k8s/{path.name}`](k8s/{path.name}) | {', '.join(d['kind'] + ' ' + d['metadata']['name'] for d in docs)} |"
        )
    return "\n".join(rows)


# --- writing --------------------------------------------------------------------


def outputs() -> tuple[dict[Path, str], dict[str, str]]:
    f = Facts()
    files = {
        ASSETS / "banner.svg": banner(f),
        ASSETS / "topology.svg": topology(f),
        ASSETS / "startup.svg": startup(f),
    }
    blocks = {
        "services": services_table(f),
        "startup": startup_list(f),
        "checks": checks_table(),
        "k8s": k8s_table(f),
    }
    return files, blocks


def render_readme(text: str, blocks: Mapping[str, str]) -> str:
    for name, block in blocks.items():
        pattern = re.compile(rf"(<!-- {name}:start -->\n)(?:.*?\n)?(<!-- {name}:end -->)", re.S)
        if not pattern.search(text):
            raise SystemExit(f"README has no {name} markers")
        text = pattern.sub(lambda m, b=block: m.group(1) + b + "\n" + m.group(2), text)
    return text


def main() -> int:
    parser = argparse.ArgumentParser(description="Draw the README's figures from the repo.")
    parser.add_argument("--check", action="store_true", help="exit 1 if anything committed is stale")
    args = parser.parse_args()
    files, blocks = outputs()
    readme = README.read_text(encoding="utf-8")
    files[README] = render_readme(readme, blocks)
    stale = [p for p, content in files.items() if not p.exists() or p.read_text(encoding="utf-8") != content]
    if args.check:
        for p in stale:
            print(f"stale: {p.relative_to(ROOT)} (run python tools/figures.py)", file=sys.stderr)
        if not stale:
            print("figures and README blocks match the code")
        return 1 if stale else 0
    ASSETS.mkdir(parents=True, exist_ok=True)
    for p, content in files.items():
        p.write_text(content, encoding="utf-8")
    print(f"wrote {len(files) - 1} figures and the README blocks")
    return 0


if __name__ == "__main__":
    sys.exit(main())
