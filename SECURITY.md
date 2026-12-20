# Security

## Reporting

Please use GitHub's private vulnerability reporting on this repository
(Security → Report a vulnerability). That button is the only reporting channel: there is no
security email address. Do not open a public issue for a vulnerability. The
[shared security policy](https://github.com/simomistralii/.github/blob/main/SECURITY.md) says what happens next.

## What orchestra-lab promises

* The nodes run on a Docker network with no route out of the machine
  (`internal: true`); in Kubernetes, a NetworkPolicy allows traffic only within
  the namespace, plus cluster DNS. `orchestra-lab lint` fails otherwise.
* Only rpc-mesh (8645) and indexer-lab's read API (8700) are published, and only
  on 127.0.0.1. Kubernetes Services are ClusterIP.
* Every image is pinned by digest and comes from its project's own publisher, or
  is built here from such images. Bitcoin Core is downloaded from bitcoincore.org
  and checked against the SHA-256 its builders signed in bitcoin-core/guix.sigs.
* No password, key or token is in the repo. bitcoind's RPC cookie is made fresh on
  every start; the Kubernetes Secret is generated at deploy time.
* Before rpc-mesh or indexer-lab start, every node answers registry-lab's identity
  checks, and both keep asking them.

## What it does not promise

* That a node is honest. There is one node per chain, so a node on the right
  chain that lies cannot be outvoted.
* That the first Solana genesis is the right one: it is recorded on first start
  (trust on first use), then enforced.
* Isolation from the other containers that mount the Bitcoin cookie volume
  (the bootstrap and the mesh), which can read it.
* Kubernetes isolation on clusters whose network plugin does not enforce
  NetworkPolicy. On Kubernetes, the Solana validator's container runs without
  seccomp, because Agave needs io_uring.
* That `guix.sigs`' PGP signatures were verified: the check compares the hashes
  every builder published, not their keys.
* Anything for production. This is a local lab: regtest, a dev chain and a test
  validator, with funds that are worth nothing.
