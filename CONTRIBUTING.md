# Contributing

Thank you for helping.

1. `pip install -e ".[dev]"`
2. Write a test that fails without your change.
3. `python -m pytest`, `ruff check src tests tools`, `ruff format src tests tools`, `mypy`,
   `orchestra-lab lint`.
4. If your change alters `compose.yaml`, `k8s/` or the demo's checks, run
   `python tools/figures.py` and commit the result; CI checks they match the code.
5. If it changes how the stack runs, run `./orchestra demo` (CI runs it too, on
   Compose and on kind).

Ground rules:

* Official images only, pinned by digest. Compose and Kubernetes run the same
  images and the same node flags; the lint fails when they drift.
* Nothing leaves the machine: no hosted RPC, no explorer, no route out for the nodes.
* No credentials in the repo, not even for regtest.
* Claim in the README only what was run, and say where.
