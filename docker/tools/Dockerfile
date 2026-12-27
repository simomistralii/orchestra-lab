# rpc-mesh, registry-lab, indexer-lab and orchestra-lab itself, on Python's official image.
# git is needed only to fetch the pinned lab commits, so it stays in the build stage.
FROM python:3.15-slim-bookworm@sha256:d774b04182cb28e408cc2857045ca7de23fcd4e813e901ea7c7038c0f43c8017 AS wheels
RUN apt-get update \
 && apt-get install -y --no-install-recommends git \
 && rm -rf /var/lib/apt/lists/*
COPY pyproject.toml README.md LICENSE /src/
COPY src /src/src
RUN pip wheel --no-cache-dir --wheel-dir /wheels "/src[fast]"

FROM python:3.15-slim-bookworm@sha256:d774b04182cb28e408cc2857045ca7de23fcd4e813e901ea7c7038c0f43c8017
COPY --from=wheels /wheels /wheels
RUN pip install --no-cache-dir --no-index --no-deps /wheels/*.whl \
 && pip check \
 && rm -rf /wheels \
 && useradd --uid 10002 --no-create-home --home-dir /nonexistent orchestra \
 && mkdir -p /state /index \
 && chown orchestra:orchestra /state /index
USER orchestra
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
CMD ["orchestra-lab", "--help"]
