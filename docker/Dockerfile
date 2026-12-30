FROM ubuntu:24.04

ARG REIFY_VERSION=v0.3.0
ARG REIFY_LINUX_SHA256=d5c0b61b8913ec44b5365bb4d2c0ef9c7ed946d581df1d2ec0b1132bde140047

LABEL org.opencontainers.image.title="Reify SDK & 29-Tool MCP Runtime" \
      org.opencontainers.image.description="Official SHA-256 verified Reify C++23 Engine SDK v0.3.0 CLI, CMake headers/libraries, and 29-tool Python3 MCP stdio server (https://github.com/reify-engine/reify)." \
      org.opencontainers.image.url="https://github.com/reify-engine/reify" \
      org.opencontainers.image.source="https://github.com/reify-engine/setup-reify" \
      org.opencontainers.image.documentation="https://reify-engine.dev/docs/" \
      org.opencontainers.image.licenses="Apache-2.0 OR MIT" \
      org.opencontainers.image.version="0.3.0"

ENV DEBIAN_FRONTEND=noninteractive

RUN apt-get update \
    && apt-get install -y --no-install-recommends \
       ca-certificates \
       curl \
       python3 \
       g++ \
       cmake \
       ninja-build \
       pkg-config \
       libpng-dev \
       libssl-dev \
       zlib1g-dev \
       libvulkan1 \
       libshaderc1 \
       fonts-dejavu-core \
    && rm -rf /var/lib/apt/lists/*

RUN set -eux; \
    tarball="reify-${REIFY_VERSION}-linux-x86_64-sdk.tar.gz"; \
    base_url="https://github.com/reify-engine/reify/releases/download/${REIFY_VERSION}"; \
    curl -fsSL --retry 3 --retry-delay 2 -o "/tmp/${tarball}" "${base_url}/${tarball}"; \
    curl -fsSL --retry 3 --retry-delay 2 -o "/tmp/SHA256SUMS.txt" "${base_url}/SHA256SUMS.txt"; \
    echo "${REIFY_LINUX_SHA256}  /tmp/${tarball}" | sha256sum -c -; \
    grep -Fq "${REIFY_LINUX_SHA256}  ${tarball}" /tmp/SHA256SUMS.txt; \
    mkdir -p /opt/reify /tmp/extract; \
    tar -xzf "/tmp/${tarball}" -C /tmp/extract; \
    mv "/tmp/extract/reify-${REIFY_VERSION}-linux-x86_64-sdk/"* /opt/reify/; \
    rm -rf /tmp/extract "/tmp/${tarball}" /tmp/SHA256SUMS.txt

COPY reify_mcp_server.py /opt/reify/mcp/reify_mcp_server.py
COPY reify-mcp /usr/local/bin/reify-mcp
RUN chmod +x /opt/reify/mcp/reify_mcp_server.py /usr/local/bin/reify-mcp

ENV REIFY_SDK_ROOT=/opt/reify \
    REIFY_SDK_PREFIX=/opt/reify \
    CMAKE_PREFIX_PATH=/opt/reify \
    REIFY_FONT_PATH=/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf \
    PATH="/opt/reify/bin:${PATH}"

RUN reify --version \
    && reify continuum --cleave-check --field-chain | python3 -c 'import json,sys; d=json.load(sys.stdin); assert d.get("ok") is True and d.get("state_hash")=="0x90fdf34131d53b25", d'

WORKDIR /workspace
CMD ["reify", "--version"]
