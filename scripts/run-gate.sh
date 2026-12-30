#!/usr/bin/env bash
set -euo pipefail

REIFY_BIN="${REIFY_BIN:-reify}"
POLICY="${INPUT_POLICY:-}"
POLICY_SHA="${INPUT_POLICY_SHA:-}"
BUNDLE="${INPUT_BUNDLE:-}"
MANIFEST="${INPUT_MANIFEST:-}"
GATE_OUT="${INPUT_GATE_OUT:-}"
TIMEOUT_MS="${INPUT_TIMEOUT_MS:-60000}"

if [[ -n "$MANIFEST" ]]; then
  if [[ ! -f "$MANIFEST" ]]; then
    echo "::error::Scene manifest not found: ${MANIFEST}" >&2
    exit 1
  fi
  python3 - "$MANIFEST" <<'PY'
import json, pathlib, sys
p = pathlib.Path(sys.argv[1])
data = json.loads(p.read_text(encoding="utf-8"))
if not isinstance(data, dict):
    raise SystemExit(f"Manifest {p} must be a JSON object")
schema = data.get("schema", "")
print(f"[setup-reify] Validated manifest JSON: {p} (schema={schema or 'unspecified'})")
PY
fi

if [[ -z "$POLICY" || ! -f "$POLICY" ]]; then
  echo "::error::run-gate is true but 'policy' file was not provided or does not exist: '${POLICY}'." >&2
  exit 1
fi
if [[ -z "$BUNDLE" || ! -f "$BUNDLE" ]]; then
  echo "::error::run-gate is true but 'bundle' file was not provided or does not exist: '${BUNDLE}'." >&2
  exit 1
fi
if ! printf '%s\n' "$TIMEOUT_MS" | grep -Eq '^[1-9][0-9]*$'; then
  echo "::error::timeout-ms must be a positive integer, got '${TIMEOUT_MS}'." >&2
  exit 1
fi

compute_sha256() {
  local target_file="$1"
  if command -v sha256sum >/dev/null 2>&1; then
    sha256sum "$target_file" | awk '{print tolower($1)}'
  elif command -v shasum >/dev/null 2>&1; then
    shasum -a 256 "$target_file" | awk '{print tolower($1)}'
  else
    echo "::error::Neither sha256sum nor shasum is available." >&2
    exit 1
  fi
}

if [[ -z "$POLICY_SHA" ]]; then
  POLICY_SHA="$(compute_sha256 "$POLICY")"
  echo "::warning::policy-sha was omitted; computed ${POLICY_SHA} from ${POLICY}. Pin policy-sha to a trusted baseline for pull-request gates."
else
  POLICY_SHA="$(printf '%s' "$POLICY_SHA" | tr 'A-F' 'a-f')"
  if ! printf '%s\n' "$POLICY_SHA" | grep -Eq '^[0-9a-f]{64}$'; then
    echo "::error::policy-sha must be a 64-character hexadecimal SHA-256 digest." >&2
    exit 1
  fi
fi

RUNNER_TMP="${RUNNER_TEMP:-/tmp}"
if [[ -z "$GATE_OUT" ]]; then
  OUT_DIR="${RUNNER_TMP%/}/reify-gate-out-$$"
else
  OUT_DIR="$GATE_OUT"
fi
rm -rf "$OUT_DIR"

echo "[setup-reify] Running reify gate --policy ${POLICY} --bundle ${BUNDLE} --out ${OUT_DIR}"
set +e
GATE_STDOUT="$("$REIFY_BIN" gate \
  --policy "$POLICY" \
  --policy-sha "$POLICY_SHA" \
  --bundle "$BUNDLE" \
  --out "$OUT_DIR" \
  --timeout-ms "$TIMEOUT_MS")"
GATE_RC=$?
set -e

printf '%s\n' "$GATE_STDOUT"

REPORT_PATH="${OUT_DIR}/report.json"
RECEIPT_PATH="${OUT_DIR}/receipt.sha256"
RECEIPT_SHA=""
if [[ -f "$RECEIPT_PATH" ]]; then
  RECEIPT_SHA="$(awk 'NR==1 {print tolower($1)}' "$RECEIPT_PATH")"
fi

if [[ -n "${GITHUB_OUTPUT:-}" ]]; then
  {
    printf 'gate-report-path=%s\n' "$([[ -f "$REPORT_PATH" ]] && printf '%s' "$REPORT_PATH" || true)"
    printf 'receipt-path=%s\n' "$([[ -f "$RECEIPT_PATH" ]] && printf '%s' "$RECEIPT_PATH" || true)"
    printf 'receipt-sha256=%s\n' "$RECEIPT_SHA"
  } >> "$GITHUB_OUTPUT"
fi

if [[ "$GATE_RC" -ne 0 ]]; then
  echo "::error::reify gate exited with non-zero status ${GATE_RC}." >&2
  exit "$GATE_RC"
fi

if [[ ! -f "$REPORT_PATH" || ! -f "$RECEIPT_PATH" ]]; then
  echo "::error::reify gate exited 0 but did not produce report.json and receipt.sha256 in ${OUT_DIR}." >&2
  exit 1
fi

python3 - "$REPORT_PATH" "$RECEIPT_PATH" <<'PY'
import hashlib, json, pathlib, re, sys
report_path = pathlib.Path(sys.argv[1])
report_bytes = report_path.read_bytes()
report = json.loads(report_bytes.decode("utf-8"))
raw_receipt = pathlib.Path(sys.argv[2]).read_text(encoding="utf-8").strip()
receipt_digest = raw_receipt.split()[0].lower() if raw_receipt else ""

if report.get("partial_gate_run", False):
    raise SystemExit("reify gate rejected: partial_gate_run is true")
if not report.get("promotion_authorized", False):
    raise SystemExit("reify gate rejected: promotion_authorized is false")
if not re.fullmatch(r"[0-9a-f]{64}", receipt_digest):
    raise SystemExit(f"reify gate rejected: unexpected receipt.sha256 format: {raw_receipt!r}")

actual_digest = hashlib.sha256(report_bytes).hexdigest()
if receipt_digest != actual_digest:
    raise SystemExit(f"reify gate rejected: receipt.sha256 ({receipt_digest}) != sha256(report.json) ({actual_digest})")

print(f"[setup-reify] Gate verified: promotion_authorized=true, receipt.sha256={receipt_digest}")
PY

if [[ -n "${GITHUB_STEP_SUMMARY:-}" ]]; then
  {
    echo "### Reify Headless Gate Verification"
    echo ""
    echo "| Field | Value |"
    echo "|---|---|"
    echo "| Policy SHA-256 | \`${POLICY_SHA}\` |"
    echo "| Promotion Authorized | \`true\` |"
    echo "| Receipt SHA-256 | \`${RECEIPT_SHA}\` |"
    echo ""
  } >> "$GITHUB_STEP_SUMMARY"
fi
