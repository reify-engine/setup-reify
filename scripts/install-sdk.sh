#!/usr/bin/env bash
set -euo pipefail

VERSION="${INPUT_VERSION:-v0.3.0}"
VERIFY_CONTINUUM="${INPUT_VERIFY_CONTINUUM:-true}"

case "$VERSION" in
  v*) ;;
  *) VERSION="v${VERSION}" ;;
esac

if ! printf '%s\n' "$VERSION" | grep -Eq '^v[0-9]+\.[0-9]+\.[0-9]+$'; then
  echo "::error::Invalid Reify version tag '${VERSION}'. Expected semantic tag like v0.3.0." >&2
  exit 1
fi

OS_NAME="$(uname -s)"
ARCH_NAME="$(uname -m)"
case "${OS_NAME}:${ARCH_NAME}" in
  Linux:x86_64|Linux:amd64)
    TARGET="linux-x86_64"
    ;;
  Darwin:arm64|Darwin:aarch64)
    TARGET="macos-arm64"
    ;;
  *)
    echo "::error::Unsupported runner platform ${OS_NAME}/${ARCH_NAME}. Prebuilt Reify SDKs support Linux x86_64 and macOS arm64." >&2
    exit 1
    ;;
esac

compute_sha256() {
  local target_file="$1"
  if command -v sha256sum >/dev/null 2>&1; then
    sha256sum "$target_file" | awk '{print tolower($1)}'
  elif command -v shasum >/dev/null 2>&1; then
    shasum -a 256 "$target_file" | awk '{print tolower($1)}'
  else
    echo "::error::Neither sha256sum nor shasum is available on this runner." >&2
    exit 1
  fi
}

pinned_sha256_for() {
  case "${1}:${2}" in
    v0.3.0:linux-x86_64)
      printf '%s' "d5c0b61b8913ec44b5365bb4d2c0ef9c7ed946d581df1d2ec0b1132bde140047"
      ;;
    v0.3.0:macos-arm64)
      printf '%s' "74c727cd6ef60d045b105b9624f417d4e81044947f6f0cebc4230d5e7e6eb9ed"
      ;;
    *)
      printf ''
      ;;
  esac
}

BASE_URL="https://github.com/reify-engine/reify/releases/download/${VERSION}"
TARBALL="reify-${VERSION}-${TARGET}-sdk.tar.gz"
RUNNER_TMP="${RUNNER_TEMP:-/tmp}"
WORK_DIR="$(mktemp -d "${RUNNER_TMP%/}/reify-setup-work.XXXXXX")"
trap 'rm -rf "$WORK_DIR"' EXIT

TARBALL_PATH="${WORK_DIR}/${TARBALL}"
SUMS_PATH="${WORK_DIR}/SHA256SUMS.txt"

echo "[setup-reify] Downloading ${TARBALL} and SHA256SUMS.txt from ${BASE_URL}"
curl -fsSL --retry 3 --retry-delay 2 -o "$TARBALL_PATH" "${BASE_URL}/${TARBALL}"
curl -fsSL --retry 3 --retry-delay 2 -o "$SUMS_PATH" "${BASE_URL}/SHA256SUMS.txt"

EXPECTED_SHA="$(awk -v name="$TARBALL" '
  {
    file = $2
    sub(/^\*/, "", file)
    sub(/^\.\//, "", file)
    if (file == name) {
      print tolower($1)
    }
  }
' "$SUMS_PATH")"

if [[ -z "$EXPECTED_SHA" ]] || ! printf '%s\n' "$EXPECTED_SHA" | grep -Eq '^[0-9a-f]{64}$'; then
  echo "::error::SHA256SUMS.txt does not contain a valid 64-hex digest for ${TARBALL}." >&2
  exit 1
fi

PINNED_SHA="$(pinned_sha256_for "$VERSION" "$TARGET")"
if [[ -n "$PINNED_SHA" && "$EXPECTED_SHA" != "$PINNED_SHA" ]]; then
  echo "::error::SHA256SUMS.txt digest (${EXPECTED_SHA}) does not match pinned digest (${PINNED_SHA}) for ${TARBALL}." >&2
  exit 1
fi

ACTUAL_SHA="$(compute_sha256 "$TARBALL_PATH")"
if [[ "$ACTUAL_SHA" != "$EXPECTED_SHA" ]]; then
  echo "::error::SHA-256 verification failed for ${TARBALL}: expected ${EXPECTED_SHA}, got ${ACTUAL_SHA}." >&2
  exit 1
fi
echo "[setup-reify] Verified SHA-256: ${ACTUAL_SHA}"

EXTRACT_DIR="${WORK_DIR}/extract"
mkdir -p "$EXTRACT_DIR"
tar -xzf "$TARBALL_PATH" -C "$EXTRACT_DIR"

PAYLOAD_ROOT="${EXTRACT_DIR}/${TARBALL%.tar.gz}"
if [[ ! -d "$PAYLOAD_ROOT" ]]; then
  echo "::error::Expected extracted directory ${PAYLOAD_ROOT} not found." >&2
  exit 1
fi

for item in bin/reify bin/ae bin/ae_plugin_worker; do
  if [[ ! -x "${PAYLOAD_ROOT}/${item}" ]]; then
    echo "::error::Missing executable ${item} in ${TARBALL}." >&2
    exit 1
  fi
done
for item in REIFY_SDK_VERSION.json lib/cmake/Reify/ReifyConfig.cmake include/ae/abi_v3.h; do
  if [[ ! -f "${PAYLOAD_ROOT}/${item}" ]]; then
    echo "::error::Missing required SDK file ${item} in ${TARBALL}." >&2
    exit 1
  fi
done

SDK_ROOT="${RUNNER_TMP%/}/reify-sdk"
rm -rf "$SDK_ROOT"
mv "$PAYLOAD_ROOT" "$SDK_ROOT"

REIFY_BIN="${SDK_ROOT}/bin/reify"

if [[ "$OS_NAME" == "Linux" ]] && command -v ldd >/dev/null 2>&1; then
  if ldd "$REIFY_BIN" 2>/dev/null | grep -q "not found"; then
    echo "[setup-reify] Installing missing Linux runtime shared libraries for Reify CLI..."
    if command -v apt-get >/dev/null 2>&1; then
      if command -v sudo >/dev/null 2>&1; then
        sudo apt-get update -qq
        sudo DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends libshaderc1 libvulkan1 libpng16-16t64 || \
          sudo DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends libshaderc1 libvulkan1 libpng16-16
      else
        apt-get update -qq
        DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends libshaderc1 libvulkan1 libpng16-16t64 || \
          DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends libshaderc1 libvulkan1 libpng16-16
      fi
    fi
  fi
fi

echo "[setup-reify] Verifying CLI: reify --version"
VERSION_JSON="$("$REIFY_BIN" --version)"
printf '%s\n' "$VERSION_JSON"

CONTINUUM_HASH=""
if [[ "$VERIFY_CONTINUUM" == "true" ]]; then
  echo "[setup-reify] Verifying determinism: reify continuum --cleave-check --field-chain"
  CONTINUUM_JSON="$("$REIFY_BIN" continuum --cleave-check --field-chain)"
  CONTINUUM_HASH="$(python3 -c '
import json, sys
data = json.loads(sys.stdin.read())
if not data.get("ok"):
    raise SystemExit("reify continuum check returned ok != true")
h = data.get("state_hash", "")
if not h:
    raise SystemExit("reify continuum check did not emit state_hash")
print(h)
' <<< "$CONTINUUM_JSON")"
  echo "[setup-reify] Continuum deterministic state_hash: ${CONTINUUM_HASH}"
  if [[ "$VERSION" == "v0.3.0" && "$CONTINUUM_HASH" != "0x90fdf34131d53b25" ]]; then
    echo "::error::Unexpected continuum state_hash for v0.3.0: expected 0x90fdf34131d53b25, got ${CONTINUUM_HASH}." >&2
    exit 1
  fi
fi

if [[ -n "${GITHUB_PATH:-}" ]]; then
  printf '%s\n' "${SDK_ROOT}/bin" >> "$GITHUB_PATH"
fi

if [[ -n "${GITHUB_ENV:-}" ]]; then
  {
    printf 'REIFY_SDK_ROOT=%s\n' "$SDK_ROOT"
    printf 'REIFY_SDK_PREFIX=%s\n' "$SDK_ROOT"
    if [[ -n "${CMAKE_PREFIX_PATH:-}" ]]; then
      printf 'CMAKE_PREFIX_PATH=%s:%s\n' "$SDK_ROOT" "$CMAKE_PREFIX_PATH"
    else
      printf 'CMAKE_PREFIX_PATH=%s\n' "$SDK_ROOT"
    fi
  } >> "$GITHUB_ENV"
fi

if [[ -n "${GITHUB_OUTPUT:-}" ]]; then
  {
    printf 'sdk-root=%s\n' "$SDK_ROOT"
    printf 'reify-bin=%s\n' "$REIFY_BIN"
    printf 'version=%s\n' "$VERSION"
    printf 'archive-sha256=%s\n' "$ACTUAL_SHA"
    printf 'continuum-hash=%s\n' "$CONTINUUM_HASH"
  } >> "$GITHUB_OUTPUT"
fi

if [[ -n "${GITHUB_STEP_SUMMARY:-}" ]]; then
  {
    echo "### Setup Reify SDK (${VERSION} · ${TARGET})"
    echo ""
    echo "| Field | Value |"
    echo "|---|---|"
    echo "| SDK Root | \`${SDK_ROOT}\` |"
    echo "| Archive SHA-256 | \`${ACTUAL_SHA}\` |"
    if [[ -n "$CONTINUUM_HASH" ]]; then
      echo "| Continuum Check Hash | \`${CONTINUUM_HASH}\` |"
    fi
    echo ""
  } >> "$GITHUB_STEP_SUMMARY"
fi

echo "[setup-reify] Ready at ${SDK_ROOT}"
