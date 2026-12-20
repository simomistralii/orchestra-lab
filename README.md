<p align="center">
  <img src="docs/assets/banner.svg" alt="orchestra-lab: Bitcoin Core, geth and Agave behind rpc-mesh, indexed by indexer-lab" width="100%">
</p>

<p align="center">
  <a href="https://github.com/simomistralii/orchestra-lab/actions/workflows/ci.yml"><img alt="CI" src="https://github.com/simomistralii/orchestra-lab/actions/workflows/ci.yml/badge.svg"></a>
  <a href="https://github.com/simomistralii/orchestra-lab/actions/workflows/codeql.yml"><img alt="CodeQL" src="https://github.com/simomistralii/orchestra-lab/actions/workflows/codeql.yml/badge.svg"></a>
  <img alt="Images pinned by digest" src="https://img.shields.io/badge/images-pinned%20by%20digest-fb923c">
  <img alt="Nodes: no route out" src="https://img.shields.io/badge/nodes-no%20route%20out-22d3ee">
  <img alt="Hosted APIs: none" src="https://img.shields.io/badge/hosted%20APIs-none-34d399">
  <a href="LICENSE"><img alt="License: MIT" src="https://img.shields.io/badge/license-MIT-blue"></a>
</p>

<p align="center">
  <a href="#quick-start">Quick start</a> ·
  <a href="#what-runs">What runs</a> ·
  <a href="#the-demo">The demo</a> ·
  <a href="#how-the-labs-fit">How the labs fit</a> ·
  <a href="#kubernetes">Kubernetes</a> ·
  <a href="#the-rules-checked-in-code">Rules</a> ·
  <a href="#honest-limits">Limits</a>
</p>

# orchestra-lab

The [lab repos](https://github.com/simomistralii) each do one job against
nodes you run yourself. Trying them together used to mean starting Bitcoin
Core, an EVM node, a Solana validator and an indexer by hand, in the right
order, with the right flags. **orchestra-lab** does it with one command, on
Docker Compose or Kubernetes, and then proves it worked: a demo sends a few
transactions on every chain and checks that the nodes, the mesh and the index
all agree on them.

| | |
| --- | --- |
| **Starts** | Bitcoin Core 32.1 (regtest), geth 1.17.11 (`--dev`), Agave 3.1.14 (`solana-test-validator`), [rpc-mesh](https://github.com/simomistralii/rpc-mesh) in front of all three, and [indexer-lab](https://github.com/simomistralii/indexer-lab) indexing geth |
| **Checks** | each node's identity with [registry-lab](https://github.com/simomistralii/registry-lab) before anything talks to it; then 12 end-to-end checks after real transactions |
| **Images** | official ones only, pinned by digest; Bitcoin Core built from its release tarball, its SHA-256 the one 14 builders signed |
| **Network** | the nodes have no route out of the machine; only rpc-mesh and the index API are published, on 127.0.0.1 |
| **Secrets** | none in the repo: bitcoind makes a fresh RPC cookie each start (Compose), or a Secret is generated at deploy time (Kubernetes) |
| **Tested by** | 78 tests, a CI job that runs the whole stack and the demo, and a CI job that runs it on a kind cluster |

## Quick start

You need Docker with Compose v2 on an x86-64 machine (the Agave image is
published for linux/amd64 only).

```console
$ git clone https://github.com/simomistralii/orchestra-lab && cd orchestra-lab
$ ./orchestra demo
```

That builds two images, starts everything, waits until every service is
healthy, and runs the demo. It is the same as:

```console
$ docker compose up --detach --build --wait     # nodes, bootstrap, mesh, indexer
$ docker compose run --rm demo                  # seed, then check
```

Afterwards the stack keeps running:

```console
$ curl -s http://127.0.0.1:8645/health                    # rpc-mesh: every node, its identity and height
$ curl -s http://127.0.0.1:8645/geth-dev -H 'Content-Type: application/json' \
    -d '{"jsonrpc":"2.0","id":1,"method":"eth_blockNumber","params":[]}'
$ curl -s http://127.0.0.1:8700/v1/coverage               # indexer-lab: what is indexed and how it was checked
$ ./orchestra status | logs | down | reset
```

`./orchestra down` keeps the chains; `./orchestra reset` asks, then deletes
them, the index, and the Solana genesis recorded on first start.

## What runs

<p align="center">
  <img src="docs/assets/topology.svg" alt="The nodes on an internal network, rpc-mesh in front of them, indexer-lab reading geth through the mesh, two ports published on 127.0.0.1" width="100%">
</p>

<!-- services:start -->
| service | what it is | image | network | published |
| --- | --- | --- | --- | --- |
| `bitcoind` | Bitcoin Core, regtest | built here: Bitcoin Core 32.1 release, SHA-256 checked, on Debian | chain | – |
| `geth` | geth --dev, chain ID 1337, archive | `ethereum/client-go:v1.17.11` @ `737481a9112b…` (published by the go-ethereum team) | chain | – |
| `solana` | Agave's solana-test-validator | `anzaxyz/agave:v3.1.14` @ `79009453984a…` (published by Anza, the Agave validator's maintainers) | chain | – |
| `bootstrap` | checks each node with registry-lab, writes the configs, exits | built here: the labs on Python's official image | chain | – |
| `mesh` | rpc-mesh: one URL per chain, identity and health checks | built here: the labs on Python's official image | chain, edge | `127.0.0.1:8645` |
| `indexer` | indexer-lab sync, reading geth through the mesh | built here: the labs on Python's official image | chain | – |
| `indexer-api` | indexer-lab's read-only HTTP API | built here: the labs on Python's official image | chain, edge | `127.0.0.1:8700` |
| `demo` | seeds transactions, checks everyone saw them (profile demo) | built here: the labs on Python's official image | chain | – |
<!-- services:end -->

`chain` is an internal Docker network: containers on it reach each other and
nothing else. `edge` exists only so that two ports can be published on
127.0.0.1. The table above, like every figure here, is generated from
`compose.yaml` by `tools/figures.py`, and a test fails if they drift apart.

### Start order

<p align="center">
  <img src="docs/assets/startup.svg" alt="Start order computed from depends_on" width="100%">
</p>

<!-- startup:start -->
1. `bitcoind`, `geth`, `solana`, together
2. `bootstrap`, once `bitcoind` is healthy, `geth` is healthy, `solana` is healthy
3. `mesh`, once `bootstrap` has completed successfully
4. `indexer`, once `mesh` is healthy
5. `indexer-api`, once `indexer` is healthy
6. `demo`, once `mesh` is healthy, `indexer-api` is healthy
<!-- startup:end -->

The **bootstrap** is the step that makes the rest trustworthy. It loads
registry-lab with two local chains added (geth's dev chain, ID 1337, and this
validator's genesis), asks every node registry-lab's identity checks
(`getblockhash 0` and `getblockchaininfo.chain` for Bitcoin, `eth_chainId` for
geth, `getGenesisHash` for Solana), and stops everything if one answers wrong.
Then it exports that registry exactly as `registry-lab export` does, to
`chains.json`, reads it back the way rpc-mesh will, and stops unless rpc-mesh
derives the very same checks from it. rpc-mesh's config only points at that
bundle (`"registry": "/state/chains.json"`) and lists endpoints; indexer-lab
gets the geth chain inline. Both keep asking the checks every time they
reconnect.

A test validator makes a new genesis for every new ledger, so its hash cannot
be known in advance. The first bootstrap records it (trust on first use); every
later start refuses a validator whose genesis differs, unless you say the
ledger was wiped on purpose (`orchestra-lab bootstrap --reset-solana`).

## The demo

Every call goes through rpc-mesh (`/bitcoin-regtest`, `/geth-dev`,
`/solana-local`), so its identity checks, health checks and send path are part
of the test; transactions go through `Mesh.send`, which never re-sends. The EVM
checks then read indexer-lab's API, which indexed geth through the same mesh.

What it sends:

* **Bitcoin**: a wallet, 101 blocks mined to it, 1.5 BTC to a second address, one block to confirm it.
* **geth**: a plain transfer of 1 ETH, a contract deployment, and one call that makes the contract
  forward 0.25 ETH (an internal transfer only traces show) and emit an ERC-20 `Transfer` event.
  The contract is 69 bytes assembled from opcodes in [`src/orchestralab/evm.py`](src/orchestralab/evm.py),
  so no compiler is needed; the tests run it on a small interpreter of exactly those opcodes.
* **Solana**: an airdrop of 2 SOL to a fresh account, from the validator's faucet.

What it checks (it exits non-zero if any fails):

<!-- checks:start -->
| # | where | the demo checks that |
| --- | --- | --- |
| 1 | rpc-mesh | every node is healthy and passed its registry-lab identity check |
| 2 | bitcoin-regtest | the payment is in a block, with 1 confirmation, read back through the mesh |
| 3 | bitcoin-regtest | the receiving address's balance is exactly the amount sent |
| 4 | geth-dev | all three transactions succeeded (receipt status 1) |
| 5 | geth-dev | the contract's code on chain is the assembled code |
| 6 | geth-dev | the call's trace shows the contract forwarding the ether |
| 7 | indexer-lab | the plain transfer is in the first recipient's history |
| 8 | indexer-lab | the internal transfer is in the second recipient's history |
| 9 | indexer-lab | the ERC-20 transfer is in the second recipient's history |
| 10 | indexer-lab | every block from 1 to the last transaction is indexed, traced and checked against its hashes |
| 11 | solana-local | the airdrop is confirmed and the account holds exactly the lamports sent |
| 12 | solana-local | the airdrop shows in the account's signature list |
<!-- checks:end -->

Run it as often as you like against the same stack: it reuses the wallet and
picks fresh addresses each time. `orchestra-lab demo --json out.json` also
writes what it sent and what it found.

## How the labs fit

| lab | its job here |
| --- | --- |
| [registry-lab](https://github.com/simomistralii/registry-lab) | the identity checks the bootstrap asks and hands to the mesh and the indexer; its overlay format holds the two local chains |
| [rpc-mesh](https://github.com/simomistralii/rpc-mesh) | the one door to every node: identity re-checks, health, circuit breaker, the single-shot send path; `GET /health` is the stack's health page |
| [indexer-lab](https://github.com/simomistralii/indexer-lab) | indexes geth through the mesh from block 1, checking every block against its hashes; its API serves the address histories the demo reads |

Two things turned up while wiring them together, and both are fixed upstream:

* rpc-mesh used to drop the genesis hash and the Bitcoin network name from a
  `registry-lab export` bundle, so Bitcoin and Solana chains loaded that way had
  no identity check. It now reads them
  ([rpc-mesh#3](https://github.com/simomistralii/rpc-mesh/pull/3)), and the
  mesh here takes its chains from that bundle; indexer-lab pins the same rpc-mesh
  ([indexer-lab#7](https://github.com/simomistralii/indexer-lab/pull/7)).
* indexer-lab's API answered only to `localhost`, so other containers could not
  reach it by name. It now has `serve --allow-host`
  ([indexer-lab#1](https://github.com/simomistralii/indexer-lab/pull/1)).

geth will not trace block 0 ("genesis is not traceable"), so the index starts
at block 1; block 0 holds no transactions. geth runs as an archive node so that
indexer-lab can still trace a block after it falls more than 128 blocks behind.

[explorerlab](https://github.com/simomistralii/explorerlab),
[watchlab](https://github.com/simomistralii/watchlab) and
[chainlab](https://github.com/simomistralii/chainlab) are not started here yet.
The mesh URLs above are where they would point.

## Kubernetes

The same images and node flags, as plain manifests for `kubectl apply -k`:

```console
$ docker build -t orchestra-lab/tools:0.1.0 -f docker/tools/Dockerfile .
$ docker build -t orchestra-lab/bitcoind:32.1 docker/bitcoind
$ # load both into your cluster (kind load docker-image ..., or push to your registry)
$ kubectl apply -f k8s/namespace.yaml
$ orchestra-lab k8s-secret | kubectl apply -f -      # a fresh bitcoind password, never written to disk
$ kubectl apply -k k8s/
$ kubectl -n orchestra-lab wait --for=condition=complete job/demo --timeout=15m
$ kubectl -n orchestra-lab logs job/demo
```

<!-- k8s:start -->
| file | objects |
| --- | --- |
| [`k8s/bitcoind.yaml`](k8s/bitcoind.yaml) | Service bitcoind, StatefulSet bitcoind |
| [`k8s/demo.yaml`](k8s/demo.yaml) | Job demo |
| [`k8s/geth.yaml`](k8s/geth.yaml) | Service geth, StatefulSet geth |
| [`k8s/indexer.yaml`](k8s/indexer.yaml) | Service indexer-api, StatefulSet indexer |
| [`k8s/mesh.yaml`](k8s/mesh.yaml) | Service mesh, StatefulSet mesh |
| [`k8s/namespace.yaml`](k8s/namespace.yaml) | Namespace orchestra-lab |
| [`k8s/networkpolicy.yaml`](k8s/networkpolicy.yaml) | NetworkPolicy local-only |
| [`k8s/solana.yaml`](k8s/solana.yaml) | Service solana, StatefulSet solana |
<!-- k8s:end -->

What differs from Compose, and why:

* **Bitcoin RPC auth.** Two pods cannot share a cookie file without a shared
  volume, so bitcoind takes `-rpcauth` from the `bitcoind-rpc` Secret that
  `orchestra-lab k8s-secret` generates (a random 32-byte password and its
  Bitcoin Core HMAC). Since the pod network's range is not known in advance,
  bitcoind accepts RPC from any address and the NetworkPolicy keeps everything
  outside the namespace away.
* **The bootstrap** is the mesh pod's init container, and indexer-lab's sync
  and API share one pod so that they share one volume.
* **Solana's seccomp.** Compose runs the validator under Docker's default
  profile plus the three `io_uring` calls Agave needs
  ([`docker/agave/seccomp.json`](docker/agave/seccomp.json)). A custom profile
  in Kubernetes has to be a file on every node, so there the validator's
  container alone runs `Unconfined`.
* **No service links.** Kubernetes would hand every pod a `GETH_PORT=tcp://…`
  variable for the geth Service, and geth reads `GETH_*` variables as flags, so
  it refused to start; every pod sets `enableServiceLinks: false`, and the lint
  checks it.
* **Local-only** is a NetworkPolicy (in and out only within the namespace, plus
  cluster DNS), which needs a network plugin that enforces NetworkPolicy. All
  Services are ClusterIP.

## The rules, checked in code

`orchestra-lab lint` (and a test, and CI) fails on any of these:

* an image that is not pinned as `name:tag@sha256:…`, or not from the project's own
  publisher (Docker Official Images for Python and Debian, the go-ethereum team, Anza);
* a node on a network with a route out, or a port published anywhere but 127.0.0.1,
  or a published service other than the mesh and the index API;
* anything that looks like a credential in the repo, or a password written into the
  Compose file or a manifest, or a committed Kubernetes Secret;
* a Kubernetes Service that is not ClusterIP, host networking, `hostPath`, privileged
  containers, or no NetworkPolicy;
* Kubernetes running a different image, or different node flags, than Compose.

`tools/pins.py --guix <checkout of bitcoin-core/guix.sigs>` checks the Bitcoin
Core hashes in [`docker/bitcoind/Dockerfile`](docker/bitcoind/Dockerfile)
against every builder's signed `all.SHA256SUMS`; CI runs it.

## What was verified, and what was not

Verified by CI on every push:

* unit tests on Python 3.10 to 3.14, ruff, mypy, and the lint above;
* **the whole stack on Docker Compose**: both images built from their
  Dockerfiles (Bitcoin Core downloaded from bitcoincore.org and checked against
  the pinned SHA-256), every service healthy, the demo's 12 checks passing, then
  a restart with the same volumes to check that the bootstrap accepts its own
  recorded Solana genesis and the demo passes again;
* **the same on Kubernetes** (kind): the manifests applied as they are, with the
  Secret generated in the job, and the demo Job completing;
* the manifests against the Kubernetes API schemas (kubeconform, strict);
* the pinned Bitcoin Core hashes against bitcoin-core/guix.sigs.

Not verified: the `guix.sigs` PGP signatures themselves (the check compares the
hashes all builders published; it does not verify their keys), arm64 hosts, and
clusters other than kind. The Bitcoin Core image has only been built in CI: the
machine this was developed on could not reach bitcoincore.org, so its local runs
used the same 32.1 binaries from another image.

## Honest limits

* **One node per chain.** rpc-mesh can check identity and health, but with a
  single node it cannot outvote a lying one. Add nodes to `mesh.json` for that.
* **Trust on first use for Solana.** The first genesis the validator reports is
  the one recorded. geth's dev genesis depends on its dev key, so only the chain
  ID is checked there.
* **The mesh accepts transactions** (`--allow-send`), because the demo sends
  them through it. It is published on 127.0.0.1 only; drop the flag if you only
  read.
* **The Bitcoin cookie** is readable by every container that mounts its volume
  (only the bootstrap and the mesh do).
* **Agave images are frozen.** Anza has said it will not publish new Docker
  images; 3.1.14 is the last one. A later version would need building from source.
* **geth in archive mode grows** with every block (one a second, mostly empty).
  `./orchestra reset` starts over.
* **Kubernetes needs your images.** The two built images are not pushed
  anywhere; load or push them yourself.

## Development

```console
$ pip install -e ".[dev]"
$ python -m pytest                 # sockets beyond 127.0.0.1 are blocked
$ ruff check src tests tools && mypy
$ orchestra-lab lint
$ python tools/figures.py          # redraw docs/assets/*.svg and the README tables
```

## Licence

MIT, see [LICENSE](LICENSE).
