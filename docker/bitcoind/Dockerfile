# Bitcoin Core from its own release, checked against the hash its builders signed.
#
# There is no Docker image published by the Bitcoin Core project, so this one is
# built from the release tarball on bitcoincore.org on top of Debian's official
# image. The SHA-256 below is the one that 14 Bitcoin Core builders signed for
# 32.1 in https://github.com/bitcoin-core/guix.sigs (32.1/<builder>/all.SHA256SUMS);
# tools/pins.py --guix compares it with a checkout of that repo.
FROM debian:bookworm-slim@sha256:8fc23199a66929a35c183c2592c022cd5a99f07fd512fc0e1b9cee4b7329fe2c AS fetch
ARG BITCOIN_VERSION=32.1
ARG SHA256_AMD64=61545c17c3120fb7412f896d248b11993af04ec8817aad3649c55b2afb044963
ARG SHA256_ARM64=7ed37c7373eb6aa3e3f72842596a1afeba1b223717033cade9842b25773e1922
ARG TARGETARCH
RUN apt-get update \
 && apt-get install -y --no-install-recommends ca-certificates curl \
 && rm -rf /var/lib/apt/lists/*
RUN set -eu; \
    case "${TARGETARCH}" in \
      amd64) triple=x86_64-linux-gnu; sum="${SHA256_AMD64}" ;; \
      arm64) triple=aarch64-linux-gnu; sum="${SHA256_ARM64}" ;; \
      *) echo "no pinned Bitcoin Core build for ${TARGETARCH}" >&2; exit 1 ;; \
    esac; \
    file="bitcoin-${BITCOIN_VERSION}-${triple}.tar.gz"; \
    curl -fsSL --proto '=https' --tlsv1.2 -o "/tmp/${file}" \
      "https://bitcoincore.org/bin/bitcoin-core-${BITCOIN_VERSION}/${file}"; \
    echo "${sum}  /tmp/${file}" | sha256sum -c -; \
    tar -xzf "/tmp/${file}" -C /tmp; \
    mkdir /out; \
    cp "/tmp/bitcoin-${BITCOIN_VERSION}/bin/bitcoind" "/tmp/bitcoin-${BITCOIN_VERSION}/bin/bitcoin-cli" /out/

FROM debian:bookworm-slim@sha256:8fc23199a66929a35c183c2592c022cd5a99f07fd512fc0e1b9cee4b7329fe2c
RUN groupadd --gid 10001 bitcoin \
 && useradd --uid 10001 --gid bitcoin --no-create-home --home-dir /data bitcoin \
 && mkdir -p /data /btc-cookie \
 && chown bitcoin:bitcoin /data /btc-cookie
COPY --from=fetch /out/ /usr/local/bin/
USER bitcoin
RUN bitcoind -version | head -1 | grep -q "v32.1"
ENTRYPOINT ["bitcoind"]
