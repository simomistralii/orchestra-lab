"""Check the Bitcoin Core hashes pinned in docker/bitcoind/Dockerfile against guix.sigs.

    git clone --depth 1 --filter=blob:none --sparse https://github.com/bitcoin-core/guix.sigs
    git -C guix.sigs sparse-checkout set 32.1
    python tools/pins.py --guix guix.sigs

Every builder who signed the release lists the SHA-256 of each tarball in
<version>/<builder>/all.SHA256SUMS. The pinned hash must be the one they all
list, and at least --min-signers of them must have signed it.
"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DOCKERFILE = ROOT / "docker" / "bitcoind" / "Dockerfile"
TRIPLES = {"AMD64": "x86_64-linux-gnu", "ARM64": "aarch64-linux-gnu"}


def pinned(dockerfile: Path = DOCKERFILE) -> tuple[str, dict[str, str]]:
    text = dockerfile.read_text(encoding="utf-8")
    version = re.search(r"^ARG BITCOIN_VERSION=(\S+)$", text, re.M)
    if not version:
        raise SystemExit("no BITCOIN_VERSION in the Dockerfile")
    sums = {
        arch: m.group(1) for arch in TRIPLES if (m := re.search(rf"^ARG SHA256_{arch}=([0-9a-f]{{64}})$", text, re.M))
    }
    return version.group(1), sums


def signed(guix: Path, version: str) -> dict[str, dict[str, str]]:
    """file name -> {builder: sha256} from every all.SHA256SUMS of that version."""
    out: dict[str, dict[str, str]] = {}
    for sums in sorted((guix / version).glob("*/all.SHA256SUMS")):
        for line in sums.read_text(encoding="utf-8").splitlines():
            digest, _, name = line.partition("  ")
            out.setdefault(name.strip(), {})[sums.parent.name] = digest.strip()
    return out


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--guix", type=Path, required=True, help="a checkout of bitcoin-core/guix.sigs")
    parser.add_argument("--min-signers", type=int, default=6)
    args = parser.parse_args()
    version, sums = pinned()
    table = signed(args.guix, version)
    problems = []
    for arch, triple in TRIPLES.items():
        name = f"bitcoin-{version}-{triple}.tar.gz"
        builders = table.get(name, {})
        agreeing = sorted(b for b, d in builders.items() if d == sums.get(arch))
        others = sorted(b for b, d in builders.items() if d != sums.get(arch))
        print(f"{name}: {len(agreeing)} builders signed the pinned hash, {len(others)} signed another")
        if others or len(agreeing) < args.min_signers:
            problems.append(name)
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
