# `reify-engine/setup-reify` — GitHub Action & OCI Runtime for Reify C++23 Engine

[![CI](https://github.com/reify-engine/setup-reify/actions/workflows/ci.yml/badge.svg)](https://github.com/reify-engine/setup-reify/actions/workflows/ci.yml)
[![Publish GHCR](https://github.com/reify-engine/setup-reify/actions/workflows/publish-ghcr.yml/badge.svg)](https://github.com/reify-engine/setup-reify/actions/workflows/publish-ghcr.yml)
[![License: Apache-2.0 OR MIT](https://img.shields.io/badge/license-Apache--2.0%20OR%20MIT-blue.svg)](LICENSE-APACHE)

> [!IMPORTANT]
> **⭐ Star the core engine: [`https://github.com/reify-engine/reify`](https://github.com/reify-engine/reify)**
>
> **▶ Play the 149 KB (47 KB gzipped) Browser WASM Demo (0 install): [`https://reify-engine.dev/play/`](https://reify-engine.dev/play/)** · **Built with Reify (`SUBSTRATA` Showcase): [`https://reify-engine.dev/#showcase`](https://reify-engine.dev/#showcase)**

Install and cryptographically SHA-256 verify the **Reify C++23 Engine CLI & relocatable SDK** (`v0.3.0`) on GitHub-hosted **`ubuntu-24.04` (`x86_64`)** and **`macos-15` (`arm64` Apple Silicon)** runners in one step — with `reify` on `PATH`, `REIFY_SDK_ROOT` & `CMAKE_PREFIX_PATH` exported, deterministic continuum verification (`0x90fdf34131d53b25`), and optional headless `reify gate` receipt upload.

---

## 5-Second Quickstart

### 1. Install Reify CLI & C++23 SDK in CI

```yaml
steps:
  - uses: actions/checkout@v4

  - uses: reify-engine/setup-reify@v1
    with:
      version: v0.3.0

  - name: Build & verify 0-bit deterministic replay
    run: |
      reify --version
      reify build --project . --jobs 4
```

### 2. Install + Run Headless `reify gate` & Upload `receipt.sha256`

```yaml
  - uses: reify-engine/setup-reify@v1
    with:
      version: v0.3.0
      run-gate: "true"
      policy: ./policy.json
      policy-sha: ${{ vars.REIFY_POLICY_SHA256 }}
      bundle: ./build/bundle/bundle.json
      manifest: ./scene_manifest.json
      upload-receipt: "true"
```

---

## Official OCI Container (`ghcr.io/reify-engine/reify-sdk`)

Pull the SHA-256 verified Ubuntu 24.04 container with the Reify `v0.3.0` CLI, CMake headers/libs (`CMAKE_PREFIX_PATH=/opt/reify`), C++23 toolchain, and the zero-dependency 29-tool Python 3 MCP stdio server (`reify-mcp`):

```sh
# Verify deterministic cleave-check & field-chain hash (0x90fdf34131d53b25)
docker run --rm ghcr.io/reify-engine/reify-sdk:0.3.0 reify continuum --cleave-check --field-chain

# Start the 29-tool MCP stdio server directly from the container
docker run --rm -i ghcr.io/reify-engine/reify-sdk:0.3.0 reify-mcp
```

Available tags: `ghcr.io/reify-engine/reify-sdk:0.3.0` and `ghcr.io/reify-engine/reify-sdk:latest`.

---

## Inputs & Outputs

### Inputs

| Input | Default | Description |
|---|---|---|
| `version` | `v0.3.0` | Exact Reify release tag (`vX.Y.Z`) to download from `reify-engine/reify/releases`. |
| `verify-continuum` | `true` | Runs `reify continuum --cleave-check --field-chain` and checks deterministic state hash (`0x90fdf34131d53b25` on `v0.3.0`). |
| `run-gate` | `false` | Runs headless `reify gate` after installing the SDK. |
| `policy` | `""` | Path to `policy.json` when `run-gate` is `true`. |
| `policy-sha` | `""` | Pinned lowercase 64-hex SHA-256 of `policy.json` (recommended for PR gates; computed if omitted). |
| `bundle` | `""` | Path to `bundle.json` when `run-gate` is `true`. |
| `manifest` | `""` | Optional `scene_manifest.json` validated before running `reify gate`. |
| `gate-out` | `""` | Fresh output directory for `reify gate` (defaults to a unique dir under `RUNNER_TEMP`). |
| `timeout-ms` | `60000` | Gate timeout in milliseconds. |
| `upload-receipt` | `true` | Uploads `receipt.sha256` and `report.json` via `actions/upload-artifact@v4`. |
| `receipt-artifact-name` | `reify-gate-receipt` | Artifact name when `upload-receipt` is `true`. |

### Outputs & Environment

| Output / Env | Description |
|---|---|
| `sdk-root` (`$REIFY_SDK_ROOT`) | Extracted SDK prefix (`$RUNNER_TEMP/reify-sdk`). Also exported to `CMAKE_PREFIX_PATH` and `REIFY_SDK_PREFIX`. |
| `reify-bin` | Absolute path to `bin/reify` (`bin/` is automatically prepended to `$GITHUB_PATH`). |
| `version` | Installed release tag. |
| `archive-sha256` | Verified SHA-256 digest of the downloaded SDK tarball. |
| `continuum-hash` | `state_hash` from `reify continuum --cleave-check --field-chain`. |
| `gate-report-path` | Path to `report.json` when `run-gate` is `true`. |
| `receipt-path` | Path to `receipt.sha256` when `run-gate` is `true`. |
| `receipt-sha256` | SHA-256 tamper-evident digest written by `reify gate`. |

---

## Ecosystem & Links

- **Core C++23 Engine (`Apache-2.0 OR MIT`):** [`https://github.com/reify-engine/reify`](https://github.com/reify-engine/reify)
- **1-Click Codespaces 3D Template:** [`https://github.com/reify-engine/reify-starter-3d`](https://github.com/reify-engine/reify-starter-3d)
- **Agent Skill Pack & 29-Tool MCP Adapter:** [`https://github.com/reify-engine/reify-agent-skill`](https://github.com/reify-engine/reify-agent-skill)
- **RGB vs Causal 3D Debugging Benchmark:** [`https://github.com/reify-engine/rgb-vs-causal-3d-bench`](https://github.com/reify-engine/rgb-vs-causal-3d-bench)
- **149 KB (47 KB gzipped) Browser WASM Playground:** [`https://reify-engine.dev/play/`](https://reify-engine.dev/play/)
- **Built with Reify (`SUBSTRATA` Showcase):** [`https://reify-engine.dev/#showcase`](https://reify-engine.dev/#showcase) — selectively links 5 Reify SDK `v0.3.0` modules (`core`, `session`, `audio`, `audio_device`, `platform`) for deterministic `.aei3` replay and `ae::audio`, paired with `SUBSTRATA`'s own custom Apple Metal hardware path tracer.

## License

Dual-licensed under [`Apache-2.0`](LICENSE-APACHE) OR [`MIT`](LICENSE-MIT), at your option. Created by Moonsun Kim ([@moonsunkim](https://github.com/moonsunkim)).
