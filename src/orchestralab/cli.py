"""``orchestra-lab bootstrap | demo | lint``."""

from __future__ import annotations

import argparse
import os
import sys
from collections.abc import Sequence
from pathlib import Path

from orchestralab import __version__
from orchestralab.jsonrpc import RpcError


def cmd_bootstrap(args: argparse.Namespace) -> int:
    from orchestralab.bootstrap import Nodes, bootstrap, write_indexer_config

    try:
        if args.indexer_only:
            write_indexer_config(Path(args.state), Nodes.from_env())
        else:
            bootstrap(Path(args.state), Nodes.from_env(), timeout=args.timeout, reset_solana=args.reset_solana)
    except RpcError as exc:
        print(f"bootstrap failed: {exc}", file=sys.stderr)
        return 1
    return 0


def cmd_k8s_secret(args: argparse.Namespace) -> int:
    from orchestralab.bootstrap import k8s_secret

    print(k8s_secret(args.namespace), end="")
    return 0


def cmd_demo(args: argparse.Namespace) -> int:
    from orchestralab.demo import CHECKS, run

    outcome = run(args.mesh, args.indexer, index_timeout=args.timeout)
    passed = sum(r.ok for r in outcome.results)
    print(f"\n{passed}/{len(CHECKS)} checks passed in {outcome.seeded.get('seconds')}s", flush=True)
    if args.json:
        Path(args.json).write_text(outcome.to_json() + "\n", encoding="utf-8")
    return 0 if outcome.ok else 1


def cmd_lint(args: argparse.Namespace) -> int:
    from orchestralab.layout import Layout

    problems = Layout.load(Path(args.root)).problems()
    for problem in problems:
        print(f"problem: {problem}", file=sys.stderr)
    if not problems:
        print("compose.yaml and k8s/ follow the rules: pinned official images, local-only networks, no secrets")
    return 1 if problems else 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="orchestra-lab", description="The lab repos' nodes, started together.")
    parser.add_argument("--version", action="version", version=f"orchestra-lab {__version__}")
    sub = parser.add_subparsers(dest="command", required=True)

    boot = sub.add_parser("bootstrap", help="check each node's identity and write the mesh and indexer configs")
    boot.add_argument("--state", default=os.environ.get("ORCHESTRA_STATE", "/state"))
    boot.add_argument("--timeout", type=float, default=180.0, help="seconds to wait for the nodes")
    boot.add_argument("--reset-solana", action="store_true", help="accept a new Solana genesis (wiped ledger)")
    boot.add_argument("--indexer-only", action="store_true", help="write only indexer.json (no node is asked)")
    boot.set_defaults(func=cmd_bootstrap)

    secret = sub.add_parser("k8s-secret", help="print a Secret with a fresh bitcoind RPC password (pipe to kubectl)")
    secret.add_argument("--namespace", default="orchestra-lab")
    secret.set_defaults(func=cmd_k8s_secret)

    demo = sub.add_parser("demo", help="seed transactions on every chain and check the mesh and indexer see them")
    demo.add_argument("--mesh", default=os.environ.get("ORCHESTRA_MESH_URL", "http://mesh:8645"))
    demo.add_argument("--indexer", default=os.environ.get("ORCHESTRA_INDEXER_URL", "http://indexer-api:8700"))
    demo.add_argument("--timeout", type=float, default=180.0, help="seconds to wait for the indexer")
    demo.add_argument("--json", help="also write the outcome here")
    demo.set_defaults(func=cmd_demo)

    lint = sub.add_parser("lint", help="check compose.yaml and k8s/ against the repo's rules (needs PyYAML)")
    lint.add_argument("--root", default=".")
    lint.set_defaults(func=cmd_lint)
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    code: int = args.func(args)
    return code


if __name__ == "__main__":
    raise SystemExit(main())
