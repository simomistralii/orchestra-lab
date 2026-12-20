# Changelog

## 0.1.0 (2026-12-20)

First release.

* `compose.yaml`: Bitcoin Core 32.1 (regtest), geth 1.17.11 (`--dev`, archive),
  Agave 3.1.14 (`solana-test-validator`) on an internal network; rpc-mesh in front
  of all three; indexer-lab indexing geth through the mesh, and its read API.
* A bootstrap that checks every node with registry-lab's identity checks and
  writes the mesh and indexer configs with those checks inline; the Solana genesis
  is recorded on first start and enforced afterwards.
* A demo that sends transactions on every chain through the mesh and makes 12
  checks, including indexer-lab's native, internal and ERC-20 transfers.
* Kubernetes manifests (`kubectl apply -k k8s/`) with the same images and flags,
  a NetworkPolicy, and a Secret generated at deploy time.
* `orchestra-lab lint`: pinned official images, local-only networks, no secrets,
  Compose and Kubernetes in step.
* `./orchestra demo | up | status | logs | down | reset`.
