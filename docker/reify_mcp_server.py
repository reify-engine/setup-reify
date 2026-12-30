#!/usr/bin/env python3
"""Optional external MCP (Model Context Protocol) stdio adapter for Reify v0.3.0.

Zero external Python dependencies (Python 3.10+ stdlib only).
Invokes the native `reify` CLI binary via subprocess (`shell=False`) and exposes
all 29 Reify v0.3.0 CLI subcommands 1:1 as MCP tools, leaving the C++23 engine
core 100% AI-neutral.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

SERVER_NAME = "reify-mcp"
SERVER_VERSION = "0.3.0"
SUPPORTED_PROTOCOL_VERSIONS = ("2025-03-26", "2024-11-05")
DEFAULT_TIMEOUT_SEC = 60.0
MIN_TIMEOUT_SEC = 1.0
MAX_TIMEOUT_SEC = 600.0

INSTALL_GUIDANCE = (
    "The `reify` CLI binary was not found on PATH (and `REIFY_BIN` is not set). "
    "Install Reify first:\n"
    "  brew install reify-engine/tap/reify\n"
    "or:\n"
    "  curl -fsSL https://reify-engine.dev/install.sh | sh\n"
    "Repository: https://github.com/reify-engine/reify"
)


def resolve_reify_binary() -> str | None:
    """Locate the `reify` CLI binary without hardcoded machine paths."""
    env_bin = os.environ.get("REIFY_BIN", "").strip()
    if env_bin:
        if os.path.isfile(env_bin) and os.access(env_bin, os.X_OK):
            return env_bin
        found_env = shutil.which(env_bin)
        if found_env:
            return found_env
        return None
    return shutil.which("reify") or shutil.which("ae")


def _clamp_timeout(raw: Any) -> float:
    if raw is None:
        return DEFAULT_TIMEOUT_SEC
    try:
        value = float(raw)
    except (TypeError, ValueError):
        return DEFAULT_TIMEOUT_SEC
    return max(MIN_TIMEOUT_SEC, min(MAX_TIMEOUT_SEC, value))


def _try_parse_json(text: str) -> Any | None:
    stripped = text.strip()
    if not stripped or stripped[0] not in ("{", "["):
        return None
    try:
        return json.loads(stripped)
    except json.JSONDecodeError:
        return None


def _run_reify(
    binary: str,
    args: list[str],
    *,
    timeout_sec: float = DEFAULT_TIMEOUT_SEC,
    cwd: str | None = None,
) -> dict[str, Any]:
    """Execute `reify` safely with shell=False and return a structured payload."""
    cmd = [binary, *args]
    t0 = time.monotonic()
    try:
        proc = subprocess.run(
            cmd,
            cwd=cwd or None,
            capture_output=True,
            text=True,
            timeout=timeout_sec,
            check=False,
        )
        elapsed_ms = round((time.monotonic() - t0) * 1000.0, 2)
    except subprocess.TimeoutExpired as exc:
        elapsed_ms = round((time.monotonic() - t0) * 1000.0, 2)
        return {
            "ok": False,
            "error": f"reify command timed out after {timeout_sec}s",
            "command": cmd,
            "exit_code": None,
            "elapsed_ms": elapsed_ms,
            "stdout": (exc.stdout or "") if isinstance(exc.stdout, str) else "",
            "stderr": (exc.stderr or "") if isinstance(exc.stderr, str) else "",
        }
    except OSError as exc:
        elapsed_ms = round((time.monotonic() - t0) * 1000.0, 2)
        return {
            "ok": False,
            "error": f"failed to invoke reify binary: {exc}",
            "command": cmd,
            "exit_code": None,
            "elapsed_ms": elapsed_ms,
        }

    parsed_stdout = _try_parse_json(proc.stdout)
    parsed_stderr = _try_parse_json(proc.stderr)
    payload: dict[str, Any] = {
        "ok": proc.returncode == 0,
        "exit_code": proc.returncode,
        "elapsed_ms": elapsed_ms,
        "command": cmd,
    }
    if parsed_stdout is not None:
        payload["result"] = parsed_stdout
    elif proc.stdout.strip():
        payload["stdout"] = proc.stdout.strip()
    if parsed_stderr is not None:
        payload["stderr_json"] = parsed_stderr
    elif proc.stderr.strip():
        payload["stderr"] = proc.stderr.strip()
    return payload


def _append_opt(args: list[str], flag: str, value: Any) -> None:
    if value is None or value == "":
        return
    args.extend([flag, str(value)])


def _append_flag(args: list[str], flag: str, enabled: Any) -> None:
    if enabled is True:
        args.append(flag)


def _append_repeat(args: list[str], flag: str, value: Any) -> None:
    if isinstance(value, list):
        for item in value:
            if item is not None and item != "":
                args.extend([flag, str(item)])
    elif isinstance(value, str) and value.strip():
        args.extend([flag, value.strip()])


def _append_joined(args: list[str], flag: str, value: Any, sep: str = ",") -> None:
    if isinstance(value, list) and value:
        args.extend([flag, sep.join(str(x) for x in value)])
    elif isinstance(value, str) and value.strip():
        args.extend([flag, value.strip()])


def _append_extra_args(args: list[str], extra: Any) -> None:
    if isinstance(extra, list):
        for item in extra:
            if item is not None:
                args.append(str(item))


def _missing_binary_response() -> tuple[dict[str, Any], bool]:
    return (
        {
            "ok": False,
            "installed": False,
            "error": "reify_binary_not_found",
            "message": INSTALL_GUIDANCE,
            "install_commands": [
                "brew install reify-engine/tap/reify",
                "curl -fsSL https://reify-engine.dev/install.sh | sh",
            ],
        },
        True,
    )


def _collect_gate_receipts(out_dir: Path) -> dict[str, Any]:
    """Read authoritative `reify gate` outputs (`report.json` and `receipt.sha256`)."""
    receipts: dict[str, Any] = {}
    if not out_dir.is_dir():
        return receipts
    report_path = out_dir / "report.json"
    if report_path.is_file():
        try:
            receipts["report.json"] = json.loads(report_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            receipts["report.json"] = str(report_path)
    receipt_path = out_dir / "receipt.sha256"
    if receipt_path.is_file():
        try:
            receipts["receipt.sha256"] = receipt_path.read_text(encoding="utf-8").strip()
        except OSError:
            receipts["receipt.sha256"] = str(receipt_path)
    return receipts


# ---------------------------------------------------------------------------
# Declarative 1:1 specification of all 29 Reify v0.3.0 CLI subcommands
# Option tuple format: (param_key, cli_flag, kind, schema_dict)
#   kind in {"opt", "flag", "repeat", "csv", "semi"}
# ---------------------------------------------------------------------------
def _s(typ: str, desc: str = "", **extra: Any) -> dict[str, Any]:
    d: dict[str, Any] = {"type": typ}
    if desc:
        d["description"] = desc
    d.update(extra)
    return d


def _str_or_arr(item_type: str, desc: str = "") -> dict[str, Any]:
    d: dict[str, Any] = {
        "oneOf": [
            {"type": "string"},
            {"type": "array", "items": {"type": item_type}},
        ]
    }
    if desc:
        d["description"] = desc
    return d


COMMAND_SPECS: list[dict[str, Any]] = [
    {
        "tool": "reify_abi",
        "subcmd": "abi",
        "description": "Emit ABI v3/v2/v1 and Scene ABI layout introspection JSON (`reify abi`).",
        "options": [],
    },
    {
        "tool": "reify_build",
        "subcmd": "build",
        "description": "Configure and build a Reify game project against a precompiled SDK (`reify build`).",
        "required": ["project"],
        "options": [
            ("project", "--project", "opt", _s("string", "Path to Reify game project directory.")),
            ("sdk", "--sdk", "opt", _s("string", "Optional SDK prefix override.")),
            ("build_dir", "--build-dir", "opt", _s("string", "Optional build directory.")),
            ("config", "--config", "opt", _s("string", "CMake build configuration.", enum=["Release", "Debug"])),
            ("jobs", "--jobs", "opt", _s("integer", "Parallel build jobs.")),
        ],
    },
    {
        "tool": "reify_chrono_crowd",
        "subcmd": "chrono-crowd",
        "description": (
            "Verify reversible modular integer symplectic time field (`ae::sim::chrono`, Z/2^64Z only) "
            "or deterministic Eikonal surround crowd (`ae::sim::crowd`) (`reify chrono-crowd`)."
        ),
        "options": [
            ("verify_reversal", "--verify-reversal", "flag", _s("boolean", "Run modular Z/2^64Z symplectic reversal test.")),
            ("verify_crowd", "--verify-crowd", "flag", _s("boolean", "Run Eikonal surround crowd parity test.")),
            ("bodies", "--bodies", "opt", _s("integer", "Body count for reversal check.")),
            ("agents", "--agents", "opt", _s("integer", "CPU agent count for Eikonal crowd check.")),
            ("ticks", "--ticks", "opt", _s("integer", "Tick count.")),
            ("grid", "--grid", "opt", _s("integer", "Eikonal grid width.")),
            ("threads", "--threads", "opt", _s("integer", "Worker thread count.")),
            ("seed", "--seed", "opt", _s("integer", "Deterministic seed.")),
            ("out", "--out", "opt", _s("string", "Output JSON report path.")),
        ],
    },
    {
        "tool": "reify_consensus",
        "subcmd": "consensus",
        "description": (
            "Run transport-agnostic in-memory rollback state kernel & Merkle-Witness verifier "
            "(`ae::consensus`, `reify consensus`, no OS socket layer)."
        ),
        "options": [
            ("self_test", "--self-test", "flag", _s("boolean", "Run witness verifier self-test.")),
            ("tamper_audit", "--tamper-audit", "flag", _s("boolean", "Run tamper rejection audit.")),
            ("rollback_sim", "--rollback-sim", "flag", _s("boolean", "Run in-memory rollback timeline simulation.")),
            ("pages", "--pages", "opt", _s("integer", "Sparse Merkle page count.")),
            ("dirty_k", "--dirty-k", "opt", _s("integer", "Dirty pages per tick.")),
            ("iters", "--iters", "opt", _s("integer", "Iteration count.")),
            ("ticks", "--ticks", "opt", _s("integer", "Simulation tick count.")),
            ("seed", "--seed", "opt", _s("integer", "Deterministic seed.")),
            ("out", "--out", "opt", _s("string", "Output JSON report path.")),
        ],
    },
    {
        "tool": "reify_continuum",
        "subcmd": "continuum",
        "description": (
            "Run Morton 8x8x8 sparse continuum surgical cleavage (`--cleave-check`) and "
            "5-stage KCL conservation field (`--field-chain`) (`reify continuum`)."
        ),
        "options": [
            ("cleave_check", "--cleave-check", "flag", _s("boolean", "Verify watertight surgical cleavage.")),
            ("field_chain", "--field-chain", "flag", _s("boolean", "Verify 5-stage KCL elemental field chain.")),
            ("spec", "--spec", "opt", _s("string", "Optional continuum spec JSON path.")),
            ("bricks_x", "--bricks-x", "opt", _s("integer", "Brick grid X dimension.")),
            ("bricks_y", "--bricks-y", "opt", _s("integer", "Brick grid Y dimension.")),
            ("bricks_z", "--bricks-z", "opt", _s("integer", "Brick grid Z dimension.")),
            ("threads", "--threads", "opt", _s("integer", "Worker thread count.")),
            ("out", "--out", "opt", _s("string", "Output JSON report path.")),
        ],
    },
    {
        "tool": "reify_deadline",
        "subcmd": "deadline",
        "description": (
            "Latest-feasible-decision deadline back-calculator (`L_safe`/`L_limit`, `reify.deadline/1`, "
            "0% value scoring) (`reify deadline`)."
        ),
        "options": [
            ("spec", "--spec", "opt", _s("string", "Deadline spec JSON path.")),
            ("game", "--game", "opt", _s("string", "Path to ABI v3 game plugin.")),
            ("tape_a", "--tape-a", "opt", _s("string", "Primary input tape (.aei3).")),
            ("tape_b", "--tape-b", "opt", _s("string", "Alternate input tape (.aei3).")),
            ("branch_tick", "--branch-tick", "opt", _s("integer", "Tick to inject alternate action.")),
            ("alt_action", "--alt-action", "opt", _s("integer", "Alternate action ID.")),
            ("ticks", "--ticks", "opt", _s("integer", "Tick horizon.")),
            ("seed", "--seed", "opt", _s("integer", "Deterministic seed.")),
            ("config", "--config", "opt", _s("string", "Optional game config file.")),
            ("data_pack", "--data-pack", "opt", _s("string", "Optional data pack file.")),
            ("out", "--out", "opt", _s("string", "Output JSON report path.")),
        ],
    },
    {
        "tool": "reify_diff",
        "subcmd": "diff",
        "description": "Causal pre/post-build diff across state, audio, and render channels (`reify diff`).",
        "options": [
            ("before", "--before", "opt", _s("string", "Before game plugin (.so/.dylib).")),
            ("after", "--after", "opt", _s("string", "After game plugin (.so/.dylib).")),
            ("game", "--game", "opt", _s("string", "Single game plugin when comparing two tapes.")),
            ("tape", "--tape", "opt", _s("string", "Shared input tape (.aei3).")),
            ("tape_a", "--tape-a", "opt", _s("string", "Tape A (.aei3).")),
            ("tape_b", "--tape-b", "opt", _s("string", "Tape B (.aei3).")),
            ("ticks", "--ticks", "opt", _s("integer", "Tick count.")),
            ("seed", "--seed", "opt", _s("integer", "Deterministic seed.")),
            ("speed", "--speed", "opt", _s("string", "Rational speed (num/den).")),
            ("config", "--config", "opt", _s("string", "Optional game config file.")),
            ("data_pack", "--data-pack", "opt", _s("string", "Optional data pack file.")),
            ("before_frame", "--before-frame", "opt", _s("string", "Before frame (.png/.aeraw).")),
            ("after_frame", "--after-frame", "opt", _s("string", "After frame (.png/.aeraw).")),
            ("render_tick", "--render-tick", "opt", _s("integer", "Tick to capture frame.")),
            ("out", "--out", "opt", _s("string", "Output diff JSON path.")),
            ("fail_on_diff", "--fail-on-diff", "flag", _s("boolean", "Exit 1 if any divergence is detected.")),
        ],
    },
    {
        "tool": "reify_explore",
        "subcmd": "explore",
        "description": (
            "CoW+Merkle state-hash deduplicated deterministic BFS reachability & softlock verifier "
            "(`reify.explore/1`, `reify explore`)."
        ),
        "required": ["game"],
        "options": [
            ("game", "--game", "opt", _s("string", "Path to ABI v3 game plugin (.so/.dylib).")),
            ("seed", "--seed", "opt", _s("integer", "Deterministic seed.")),
            ("config", "--config", "opt", _s("string", "Optional game config file.")),
            ("data_pack", "--data-pack", "opt", _s("string", "Optional data pack file.")),
            ("threads", "--threads", "opt", _s("integer", "Worker thread count.")),
            ("max_depth", "--max-depth", "opt", _s("integer", "Maximum BFS depth.")),
            ("max_states", "--max-states", "opt", _s("integer", "Maximum unique states to visit.")),
            ("deadlock_horizon", "--deadlock-horizon", "opt", _s("integer", "Deadlock detection horizon.")),
            ("actions", "--actions", "opt", _s("integer", "Action count (1..N).")),
            ("action_list", "--action-list", "csv", _str_or_arr("integer", "Explicit action IDs (e.g. '1,2,3,4' or [1,2,3,4]).")),
            ("include_noop", "--include-noop", "flag", _s("boolean", "Include noop action 0.")),
            ("dedup", "--dedup", "opt", _s("string", "State deduplication mode.", enum=["cow_merkle", "entity_quantized", "summary_hash64"])),
            ("ignore_bytes", "--ignore-bytes", "opt", _s("string", "Byte ranges to ignore during dedup (e.g. '0:8').")),
            ("target_outcome", "--target-outcome", "opt", _s("integer", "Target outcome ID to reach.")),
            ("target_l3", "--target-l3", "opt", _s("string", "Target L3 mask.")),
            ("stop_on_invariant", "--stop-on-invariant", "flag", _s("boolean", "Stop immediately on invariant failure.")),
            ("stop_on_target", "--stop-on-target", "flag", _s("boolean", "Stop immediately upon reaching target.")),
            ("out_dir", "--out-dir", "opt", _s("string", "Output directory for witness tapes and report.")),
            ("out", "--out", "opt", _s("string", "Output report JSON path.")),
        ],
    },
    {
        "tool": "reify_fork_patch",
        "subcmd": "fork-patch",
        "description": (
            "Mid-tick snapshot parallel surgical diff (.so pair, --patch-cpp, or --patch-shader) "
            "plus 2x2 fork_diff_sheet.png (`reify fork-patch`)."
        ),
        "required": ["snapshot"],
        "options": [
            ("snapshot", "--snapshot", "opt", _s("string", "Snapshot path (.lss2 or .v3snap).")),
            ("before", "--before", "opt", _s("string", "Before plugin (.so/.dylib).")),
            ("after", "--after", "opt", _s("string", "After plugin (.so/.dylib).")),
            ("game", "--game", "opt", _s("string", "Plugin for --patch-shader mode.")),
            ("patch_cpp", "--patch-cpp", "opt", _s("string", "Patched C++ source file to compile & compare.")),
            ("patch_shader", "--patch-shader", "opt", _s("string", "Patched GLSL shader ([slot=]file.glsl).")),
            ("tape", "--tape", "opt", _s("string", "Input tape (.aei3).")),
            ("assets", "--assets", "opt", _s("string", "Scene manifest JSON.")),
            ("window", "--window", "opt", _s("integer", "Tick window after snapshot (default 60).")),
            ("render_tick", "--render-tick", "opt", _s("integer", "Render tick offset.")),
            ("config", "--config", "opt", _s("string", "Optional game config file.")),
            ("data_pack", "--data-pack", "opt", _s("string", "Optional data pack file.")),
            ("width", "--width", "opt", _s("integer", "Render width.")),
            ("height", "--height", "opt", _s("integer", "Render height.")),
            ("no_gpu", "--no-gpu", "flag", _s("boolean", "Run CPU-only diff without GPU rendering.")),
            ("no_cache", "--no-cache", "flag", _s("boolean", "Disable incremental patch compilation cache.")),
            ("validate", "--validate", "flag", _s("boolean", "Enable GPU validation layers.")),
            ("out", "--out", "opt", _s("string", "Output directory.")),
        ],
    },
    {
        "tool": "reify_fuzz",
        "subcmd": "fuzz",
        "description": "Multi-threaded deterministic ABI v3 fuzzer with delta-debug shrinking (`reify fuzz`).",
        "required": ["game", "ticks"],
        "options": [
            ("game", "--game", "opt", _s("string", "Path to ABI v3 game plugin (.so/.dylib).")),
            ("ticks", "--ticks", "opt", _s("integer", "Total fuzz ticks.")),
            ("seed", "--seed", "opt", _s("integer", "Deterministic seed.")),
            ("max_ticks_per_run", "--max-ticks-per-run", "opt", _s("integer", "Max ticks per fuzz episode.")),
            ("config", "--config", "opt", _s("string", "Optional game config file.")),
            ("data_pack", "--data-pack", "opt", _s("string", "Optional data pack file.")),
            ("threads", "--threads", "opt", _s("integer", "Worker thread count.")),
            ("sandbox", "--sandbox", "flag", _s("boolean", "Run fuzzing in isolated ae_plugin_worker sandbox.")),
            ("in_process", "--in-process", "flag", _s("boolean", "Run fuzzing in-process.")),
            ("timeout_ms", "--timeout-ms", "opt", _s("integer", "Sandbox timeout in ms.")),
            ("mem_limit_mb", "--mem-limit-mb", "opt", _s("integer", "Sandbox memory limit in MiB.")),
            ("require_l3", "--require-l3", "flag", _s("boolean", "Require all L3 coverage cells.")),
            ("no_shrink", "--no-shrink", "flag", _s("boolean", "Disable delta-debug counterexample shrinking.")),
            ("golden", "--golden", "opt", _s("string", "Golden report JSON path.")),
            ("out", "--out", "opt", _s("string", "Output directory.")),
        ],
    },
    {
        "tool": "reify_gate",
        "subcmd": "gate",
        "description": (
            "Evaluate a policy and bundle in an isolated sandbox to issue a fail-closed promotion "
            "verdict and collect `report.json` + SHA-256 tamper-evident `receipt.sha256` (`reify gate`)."
        ),
        "required": ["policy", "policy_sha", "bundle", "out"],
        "options": [
            ("policy", "--policy", "opt", _s("string", "Path to policy JSON file.")),
            ("policy_sha", "--policy-sha", "opt", _s("string", "Expected SHA-256 hex digest of policy.")),
            ("bundle", "--bundle", "opt", _s("string", "Path to bundle JSON file.")),
            ("out", "--out", "opt", _s("string", "Fresh output directory for report.json and receipt.sha256.")),
            ("gates", "--gates", "csv", _str_or_arr("string", "Subset of gates (e.g. 'G1,G2' or ['G1','G2']).")),
            ("config", "--config", "opt", _s("string", "Optional game config file.")),
            ("data_pack", "--data-pack", "opt", _s("string", "Optional data pack file.")),
            ("timeout_ms", "--timeout-ms", "opt", _s("integer", "Per-gate sandbox timeout in ms.")),
            ("mem_limit_mb", "--mem-limit-mb", "opt", _s("integer", "Sandbox memory limit in MiB.")),
        ],
    },
    {
        "tool": "reify_inspect",
        "subcmd": "inspect",
        "description": (
            "Inspect frames, audio, meshes, or live GPU game output (Linux Vulkan 6-channel / "
            "macOS Metal 4-channel) (`reify inspect`)."
        ),
        "options": [
            ("frame", "--frame", "opt", _s("string", "Offline frame (.aeraw/.png).")),
            ("ref_frame", "--ref-frame", "opt", _s("string", "Reference frame for comparison.")),
            ("wav", "--wav", "opt", _s("string", "WAV file to inspect.")),
            ("prewrite_f32", "--prewrite-f32", "opt", _s("string", "Pre-write float32 PCM file.")),
            ("mesh", "--mesh", "opt", _s("string", "Mesh file (.aemesh/.glb/.gltf).")),
            ("game", "--game", "opt", _s("string", "Path to ABI v3 game plugin (.so/.dylib).")),
            ("assets", "--assets", "opt", _s("string", "Scene manifest JSON (`reify.scene_manifest/1`).")),
            ("max_instances", "--max-instances", "opt", _s("integer", "GPU instance cap (default 2048, max 65536).")),
            ("sheet", "--sheet", "opt", _s("string", "Vision sheet mode.", enum=["turntable", "motion-strip"])),
            ("entity", "--entity", "opt", _s("integer", "Target entity ID.")),
            ("ticks", "--ticks", "opt", _s("string", "Tick range (t0..t1) for motion-strip.")),
            ("samples", "--samples", "opt", _s("integer", "Sample count for motion-strip.")),
            ("clip", "--clip", "opt", _s("string", "Animation clip name.")),
            ("phase", "--phase", "opt", _s("number", "Normalized animation phase [0..1].")),
            ("tier", "--tier", "opt", _s("string", "Renderer tier.", enum=["T1", "T2", "T3"])),
            ("tick", "--tick", "opt", _s("integer", "Simulation tick to inspect.")),
            ("seed", "--seed", "opt", _s("integer", "Deterministic seed.")),
            ("tape", "--tape", "opt", _s("string", "Input tape (.aei3).")),
            ("config", "--config", "opt", _s("string", "Optional game config file.")),
            ("data_pack", "--data-pack", "opt", _s("string", "Optional data pack file.")),
            ("width", "--width", "opt", _s("integer", "Render width.")),
            ("height", "--height", "opt", _s("integer", "Render height.")),
            ("pixel", "--pixel", "repeat", _str_or_arr("string", "Pixel coordinate(s) 'x,y' for per-draw provenance.")),
            ("out", "--out", "opt", _s("string", "Output directory.")),
            ("shader_dir", "--shader-dir", "opt", _s("string", "Custom SPIR-V/MSL shader directory.")),
            ("font", "--font", "opt", _s("string", "Path to UTF-8 .ttf font file.")),
            ("validate", "--validate", "flag", _s("boolean", "Enable GPU validation layers.")),
            ("no_gpu", "--no-gpu", "flag", _s("boolean", "Disable GPU rendering.")),
        ],
    },
    {
        "tool": "reify_modules",
        "subcmd": "modules",
        "description": "Emit Reify 18-module support, dependency DAG, and capabilities JSON (`reify modules`).",
        "options": [
            ("sdk", "--sdk", "opt", _s("string", "Optional SDK prefix path.")),
        ],
    },
    {
        "tool": "reify_multiverse",
        "subcmd": "multiverse",
        "description": (
            "Compile and execute N Reify-IR code variants x M universes via `ae::jit` "
            "Reify-Wavefront + Reify-Slack (`reify multiverse`)."
        ),
        "options": [
            ("spec", "--spec", "opt", _s("string", "Multiverse spec JSON path.")),
            ("batch_bin", "--batch-bin", "opt", _s("string", "Binary batch file (.rfmb).")),
            ("synthetic_bench", "--synthetic-bench", "flag", _s("boolean", "Run built-in synthetic benchmark.")),
            ("variants", "--variants", "opt", _s("integer", "Number of IR code variants.")),
            ("universes", "--universes", "opt", _s("integer", "Number of parallel universes.")),
            ("ticks", "--ticks", "opt", _s("integer", "Tick count.")),
            ("threads", "--threads", "opt", _s("integer", "Worker thread count.")),
            ("backend", "--backend", "opt", _s("string", "Execution backend.", enum=["auto", "wavefront", "scalar", "interpreter", "portable_simd"])),
            ("seed", "--seed", "opt", _s("integer", "Deterministic seed.")),
            ("full_variants", "--full-variants", "flag", _s("boolean", "Emit per-variant details.")),
            ("out", "--out", "opt", _s("string", "Output JSON report path.")),
        ],
    },
    {
        "tool": "reify_new_game",
        "subcmd": "new-game",
        "description": "Scaffold a standalone ABI v3 game plugin project (`reify new-game`; overwrites target dir).",
        "required": ["name", "out"],
        "options": [
            ("name", "--name", "opt", _s("string", "Game identifier (valid C/CMake identifier).")),
            ("out", "--out", "opt", _s("string", "Target project directory (overwritten if existing).")),
            ("modules", "--modules", "semi", _str_or_arr("string", "Semicolon-separated modules or list (e.g. 'core;sim;ui;audio').")),
        ],
    },
    {
        "tool": "reify_obligations",
        "subcmd": "obligations",
        "description": (
            "Future-distinction save-pair hyperproperty verifier & greedy set-cover "
            "(`reify.obligations/1`, 0% value scoring) (`reify obligations`)."
        ),
        "options": [
            ("spec", "--spec", "opt", _s("string", "Obligations spec JSON path.")),
            ("game", "--game", "opt", _s("string", "Path to candidate game plugin.")),
            ("old_game", "--old-game", "opt", _s("string", "Optional baseline game plugin.")),
            ("history_a", "--history-a", "opt", _s("string", "History A tape (.aei3).")),
            ("history_b", "--history-b", "opt", _s("string", "History B tape (.aei3).")),
            ("policy_tape", "--policy-tape", "repeat", _str_or_arr("string", "Probe policy tape(s) (.aei3).")),
            ("policy_tapes", "--policy-tape", "repeat", _str_or_arr("string", "Alias for repeatable policy tapes.")),
            ("pair_id", "--pair-id", "opt", _s("string", "Save-pair identifier.")),
            ("keep_ticks", "--keep-ticks", "opt", _s("integer", "Keep horizon ticks.")),
            ("config", "--config", "opt", _s("string", "Optional game config file.")),
            ("data_pack", "--data-pack", "opt", _s("string", "Optional data pack file.")),
            ("out", "--out", "opt", _s("string", "Output JSON report path.")),
        ],
    },
    {
        "tool": "reify_plan",
        "subcmd": "plan",
        "description": "Compute deterministic incremental module build DAG from `game.spec.json` (`reify plan`).",
        "required": ["spec"],
        "options": [
            ("spec", "--spec", "opt", _s("string", "Path to game.spec.json.")),
            ("prev_hashes", "--prev-hashes", "opt", _s("string", "Previous hash manifest JSON.")),
            ("sdk", "--sdk", "opt", _s("string", "Optional SDK prefix.")),
            ("config", "--config", "opt", _s("string", "Build configuration.", enum=["Release", "Debug"])),
        ],
    },
    {
        "tool": "reify_play",
        "subcmd": "play",
        "description": (
            "Run interactive or headless real-time/replay game session on Linux Vulkan or macOS Metal "
            "(`reify play`)."
        ),
        "required": ["game"],
        "options": [
            ("game", "--game", "opt", _s("string", "Path to ABI v3 game plugin (.so/.dylib).")),
            ("record", "--record", "opt", _s("string", "Output tape path (.aei3).")),
            ("replay", "--replay", "opt", _s("string", "Input tape path (.aei3) to replay.")),
            ("resume_save", "--resume-save", "opt", _s("string", "Input LSS2 save to resume from.")),
            ("save_out", "--save-out", "opt", _s("string", "Output LSS2 save path.")),
            ("headless_window", "--headless-window", "flag", _s("boolean", "Run with hidden headless window.")),
            ("relative_mouse", "--relative-mouse", "flag", _s("boolean", "Enable relative mouse capture mode.")),
            ("assets", "--assets", "opt", _s("string", "Scene manifest JSON (`reify.scene_manifest/1`).")),
            ("tier", "--tier", "opt", _s("string", "Renderer tier.", enum=["T1", "T2", "T3"])),
            ("inject_key", "--inject-key", "repeat", _str_or_arr("string", "Injected key(s) '<tick>:<key>[:<action>]'.")),
            ("inject_mouse", "--inject-mouse", "repeat", _str_or_arr("string", "Injected mouse event(s) '<tick>:<x>,<y>,<button>[,down|up|click|move]'.")),
            ("inject_cmd", "--inject-cmd", "repeat", _str_or_arr("string", "Injected command(s) '<tick>:<action>[:<payload>]'.")),
            ("ticks", "--ticks", "opt", _s("integer", "Maximum ticks to run.")),
            ("seed", "--seed", "opt", _s("integer", "Deterministic seed.")),
            ("speed", "--speed", "opt", _s("string", "Rational speed (num/den).")),
            ("config", "--config", "opt", _s("string", "Optional game config file.")),
            ("data_pack", "--data-pack", "opt", _s("string", "Optional data pack file.")),
            ("out", "--out", "opt", _s("string", "Output directory.")),
            ("width", "--width", "opt", _s("integer", "Window/render width.")),
            ("height", "--height", "opt", _s("integer", "Window/render height.")),
            ("late_ms", "--late-ms", "opt", _s("integer", "Late-frame threshold in ms.")),
            ("shader_dir", "--shader-dir", "opt", _s("string", "Custom SPIR-V/MSL shader directory.")),
            ("font", "--font", "opt", _s("string", "Path to UTF-8 .ttf font file.")),
            ("max_instances", "--max-instances", "opt", _s("integer", "GPU instance cap (default 2048, max 65536).")),
            ("validate", "--validate", "flag", _s("boolean", "Enable GPU validation layers.")),
            ("no_gpu", "--no-gpu", "flag", _s("boolean", "Disable GPU rendering.")),
        ],
    },
    {
        "tool": "reify_prove",
        "subcmd": "prove",
        "description": "Run cross-ISA 0-bit ULP affine Smear Branch-and-Prune continuous formal verification (`reify prove`).",
        "options": [
            ("model", "--model", "opt", _s("string", "Built-in model name.", enum=["jump_landing_safe", "jump_landing_corner_defect", "projectile_clearance", "spring_damper_stability"])),
            ("spec", "--spec", "opt", _s("string", "Custom formal verification spec JSON path.")),
            ("max_boxes", "--max-boxes", "opt", _s("integer", "Maximum branch-and-prune boxes.")),
            ("domain", "--domain", "opt", _s("string", "Domain override (lo:hi,...).")),
            ("out", "--out", "opt", _s("string", "Output certificate JSON path.")),
        ],
    },
    {
        "tool": "reify_query_causal",
        "subcmd": "query-causal",
        "description": (
            "Run sub-millisecond temporal causal queries, O(1) sensitivity ranking, and bifurcation "
            "maps on `.aelg` spacetime ledgers (`reify query-causal`)."
        ),
        "options": [
            ("ledger", "--ledger", "opt", _s("string", "Path to binary .aelg spacetime ledger.")),
            ("input", "--input", "opt", _s("string", "Path to JSON ledger input.")),
            ("demo_multiverse", "--demo-multiverse", "flag", _s("boolean", "Run built-in demo multiverse ledger.")),
            ("universes", "--universes", "opt", _s("integer", "Universe count for demo mode.")),
            ("ticks", "--ticks", "opt", _s("integer", "Tick count for demo mode.")),
            ("seed", "--seed", "opt", _s("integer", "Deterministic seed.")),
            ("onset", "--onset", "opt", _s("string", "Onset predicate.")),
            ("within_ticks", "--within-ticks", "opt", _s("integer", "Temporal horizon in ticks.")),
            ("target", "--target", "opt", _s("string", "Target predicate.")),
            ("onset_mode", "--onset-mode", "opt", _s("string", "Onset mode.", enum=["edge", "all"])),
            ("window", "--window", "opt", _s("integer", "Pre-window width for sensitivity ranking.")),
            ("target_col", "--target-col", "opt", _s("string", "Target column name.")),
            ("negate_target", "--negate-target", "flag", _s("boolean", "Negate target predicate.")),
            ("ref_universe", "--ref-universe", "opt", _s("integer", "Reference universe index.")),
            ("max_hits", "--max-hits", "opt", _s("integer", "Maximum hits to return.")),
            ("write_ledger", "--write-ledger", "opt", _s("string", "Write generated .aelg ledger path.")),
            ("out", "--out", "opt", _s("string", "Output JSON report path.")),
        ],
    },
    {
        "tool": "reify_run",
        "subcmd": "run",
        "description": "Execute deterministic bot, replay, or pipe simulation (`reify run`).",
        "required": ["game"],
        "options": [
            ("game", "--game", "opt", _s("string", "Path to ABI v3 game plugin (.so/.dylib).")),
            ("mode", "--mode", "opt", _s("string", "Execution mode.", enum=["bot", "replay", "pipe"])),
            ("resume_save", "--resume-save", "opt", _s("string", "Optional LSS2 save to resume from.")),
            ("seed", "--seed", "opt", _s("integer", "Deterministic seed.")),
            ("ticks", "--ticks", "opt", _s("integer", "Tick count.")),
            ("config", "--config", "opt", _s("string", "Optional game config file.")),
            ("data_pack", "--data-pack", "opt", _s("string", "Optional data pack file.")),
            ("speed", "--speed", "opt", _s("string", "Rational speed (num/den).")),
            ("sandbox", "--sandbox", "flag", _s("boolean", "Run inside isolated ae_plugin_worker sandbox.")),
            ("timeout_ms", "--timeout-ms", "opt", _s("integer", "Sandbox timeout in ms.")),
            ("mem_limit_mb", "--mem-limit-mb", "opt", _s("integer", "Sandbox memory limit in MiB.")),
            ("record", "--record", "opt", _s("string", "Record tape path (.aei3/.aei1).")),
            ("input", "--input", "opt", _s("string", "Replay input tape path (.aei3/.aei1).")),
            ("out", "--out", "opt", _s("string", "Output directory.")),
            ("pipe_format", "--pipe-format", "opt", _s("string", "Pipe wire format.", enum=["bin", "jsonl"])),
            ("render_tick", "--render-tick", "opt", _s("integer", "Optional CPU render tick.")),
            ("write_wav", "--write-wav", "opt", _s("string", "Write 48 kHz WAV file path.")),
            ("write_prewrite", "--write-prewrite", "opt", _s("string", "Write pre-write f32 PCM path.")),
        ],
    },
    {
        "tool": "reify_scan",
        "subcmd": "scan",
        "description": (
            "2-tier temporal physical anomaly radar (`reify.scan/1`, 0% value judgment; "
            "macOS runs CPU-only with `CPU_ONLY_NO_GPU`) (`reify scan`)."
        ),
        "required": ["game"],
        "options": [
            ("game", "--game", "opt", _s("string", "Path to ABI v3 game plugin (.so/.dylib).")),
            ("tape", "--tape", "opt", _s("string", "Input tape (.aei3).")),
            ("ticks", "--ticks", "opt", _s("integer", "Tick count.")),
            ("seed", "--seed", "opt", _s("integer", "Deterministic seed.")),
            ("config", "--config", "opt", _s("string", "Optional game config file.")),
            ("data_pack", "--data-pack", "opt", _s("string", "Optional data pack file.")),
            ("assets", "--assets", "opt", _s("string", "Scene manifest JSON.")),
            ("top_k", "--top-k", "opt", _s("integer", "Top-K anomalies to return.")),
            ("gpu_stride", "--gpu-stride", "opt", _s("integer", "GPU sampling tick stride (Linux Vulkan).")),
            ("gpu_ticks", "--gpu-ticks", "opt", _s("string", "Explicit comma-separated GPU ticks.")),
            ("max_gpu_bursts", "--max-gpu-bursts", "opt", _s("integer", "Maximum GPU burst captures.")),
            ("no_gpu", "--no-gpu", "flag", _s("boolean", "Force CPU-only scan.")),
            ("no_audio", "--no-audio", "flag", _s("boolean", "Disable audio anomaly channel.")),
            ("validate", "--validate", "flag", _s("boolean", "Enable GPU validation layers.")),
            ("emit_strip", "--emit-strip", "opt", _s("string", "Directory for anomaly strip frames.")),
            ("sheet_out", "--sheet-out", "opt", _s("string", "Output PNG contact sheet path.")),
            ("out", "--out", "opt", _s("string", "Output report JSON path.")),
        ],
    },
    {
        "tool": "reify_schema",
        "subcmd": "schema",
        "description": "Emit or validate authoritative Reify JSON Schemas (Draft 2020-12) (`reify schema`).",
        "options": [
            ("out", "--out", "opt", _s("string", "Directory to dump all JSON schema files.")),
            ("validate", "--validate", "opt", _s("string", "JSON file to validate.")),
            ("schema", "--schema", "opt", _s("string", "Schema name for --validate.")),
        ],
    },
    {
        "tool": "reify_selfplay",
        "subcmd": "selfplay",
        "description": "Run multi-seed deterministic bot self-play batch (`reify selfplay`).",
        "required": ["game"],
        "options": [
            ("game", "--game", "opt", _s("string", "Path to ABI v3 game plugin (.so/.dylib).")),
            ("seed", "--seed", "opt", _s("integer", "Base deterministic seed.")),
            ("games", "--games", "opt", _s("integer", "Number of self-play games.")),
            ("max_ticks", "--max-ticks", "opt", _s("integer", "Maximum ticks per game.")),
            ("config", "--config", "opt", _s("string", "Optional game config file.")),
            ("data_pack", "--data-pack", "opt", _s("string", "Optional data pack file.")),
        ],
    },
    {
        "tool": "reify_sweep",
        "subcmd": "sweep",
        "description": "Single-pass 16..64 candidate parallel GPU variant explorer (Linux Vulkan) (`reify sweep`).",
        "options": [
            ("game", "--game", "opt", _s("string", "Path to ABI v3 game plugin (.so/.dylib).")),
            ("assets", "--assets", "opt", _s("string", "Scene manifest JSON.")),
            ("spec", "--spec", "opt", _s("string", "Sweep spec JSON path.")),
            ("grid", "--grid", "repeat", _str_or_arr("string", "Grid axis/axes in `key=min:max:steps` format.")),
            ("tier", "--tier", "opt", _s("string", "Renderer tier.", enum=["T1", "T2", "T3"])),
            ("path", "--path", "opt", _s("string", "Sweep execution path.", enum=["auto", "fast", "full"])),
            ("tick", "--tick", "opt", _s("integer", "Simulation tick.")),
            ("seed", "--seed", "opt", _s("integer", "Deterministic seed.")),
            ("atlas_size", "--atlas-size", "opt", _s("integer", "Atlas size in pixels.")),
            ("sheet_out", "--sheet-out", "opt", _s("string", "Output PNG atlas path.")),
            ("out", "--out", "opt", _s("string", "Output report JSON path.")),
            ("timing_out", "--timing-out", "opt", _s("string", "Output timing JSON path.")),
            ("reverse", "--reverse", "flag", _s("boolean", "Reverse sweep ordering.")),
            ("no_labels", "--no-labels", "flag", _s("boolean", "Omit cell text labels.")),
            ("validate", "--validate", "flag", _s("boolean", "Enable GPU validation layers.")),
        ],
    },
    {
        "tool": "reify_vision_sheet",
        "subcmd": "vision-sheet",
        "description": (
            "Generate zero-button AI vision sheets (`--sheet turntable | motion-strip`) on Linux Vulkan "
            "or macOS Metal (`reify vision-sheet`)."
        ),
        "required": ["game", "sheet"],
        "options": [
            ("game", "--game", "opt", _s("string", "Path to ABI v3 game plugin (.so/.dylib).")),
            ("sheet", "--sheet", "opt", _s("string", "Sheet layout.", enum=["turntable", "motion-strip"])),
            ("assets", "--assets", "opt", _s("string", "Scene manifest JSON.")),
            ("entity", "--entity", "opt", _s("integer", "Target entity ID.")),
            ("tick", "--tick", "opt", _s("integer", "Simulation tick.")),
            ("ticks", "--ticks", "opt", _s("string", "Tick range (t0..t1) for motion-strip.")),
            ("samples", "--samples", "opt", _s("integer", "Keyframe sample count.")),
            ("clip", "--clip", "opt", _s("string", "Animation clip name.")),
            ("phase", "--phase", "opt", _s("number", "Normalized phase [0..1].")),
            ("seed", "--seed", "opt", _s("integer", "Deterministic seed.")),
            ("tape", "--tape", "opt", _s("string", "Input tape (.aei3).")),
            ("config", "--config", "opt", _s("string", "Optional game config file.")),
            ("data_pack", "--data-pack", "opt", _s("string", "Optional data pack file.")),
            ("out", "--out", "opt", _s("string", "Output directory.")),
            ("shader_dir", "--shader-dir", "opt", _s("string", "Custom SPIR-V/MSL shader directory.")),
            ("font", "--font", "opt", _s("string", "Path to UTF-8 .ttf font file.")),
            ("validate", "--validate", "flag", _s("boolean", "Enable GPU validation layers.")),
        ],
    },
    {
        "tool": "reify_why_ignored",
        "subcmd": "why-ignored",
        "description": "Reverse causal 7-stage input ignore/fate tracer (`reify.why_ignored/1`, `reify why-ignored`).",
        "required": ["game"],
        "options": [
            ("game", "--game", "opt", _s("string", "Path to ABI v3 game plugin (.so/.dylib).")),
            ("tape", "--tape", "opt", _s("string", "Input tape (.aei3).")),
            ("tick", "--tick", "opt", _s("integer", "Tick to trace.")),
            ("seed", "--seed", "opt", _s("integer", "Deterministic seed.")),
            ("config", "--config", "opt", _s("string", "Optional game config file.")),
            ("data_pack", "--data-pack", "opt", _s("string", "Optional data pack file.")),
            ("command_id", "--command-id", "opt", _s("integer", "Command ID to trace.")),
            ("key", "--key", "opt", _s("string", "Canonical key name (e.g. 'E', 'Shift', 'RShift').")),
            ("mouse", "--mouse", "opt", _s("string", "Mouse probe 'x,y[,btn]'.")),
            ("speed", "--speed", "opt", _s("string", "Rational speed (num/den).")),
            ("unfocused", "--unfocused", "flag", _s("boolean", "Simulate unfocused window.")),
            ("ime_active", "--ime-active", "flag", _s("boolean", "Simulate active IME composition.")),
            ("ui_rect", "--ui-rect", "opt", _s("string", "UI blocking rect 'id,x,y,w,h'.")),
            ("ui_focused", "--ui-focused", "flag", _s("boolean", "Simulate UI widget focus capture.")),
        ],
    },
    {
        "tool": "reify_why_invisible",
        "subcmd": "why-invisible",
        "description": (
            "2-stage reverse causal visual non-visibility tracker (`reify.why_missing/1`, "
            "Linux Vulkan & macOS Metal) (`reify why-invisible`)."
        ),
        "required": ["game", "target"],
        "options": [
            ("game", "--game", "opt", _s("string", "Path to ABI v3 game plugin (.so/.dylib).")),
            ("target", "--target", "opt", _s("string", "Target selector (`entity:ID`, `draw:IDX`, or `ui:IDX`).")),
            ("assets", "--assets", "opt", _s("string", "Scene manifest JSON.")),
            ("tier", "--tier", "opt", _s("string", "Renderer tier.", enum=["T1", "T2", "T3"])),
            ("tick", "--tick", "opt", _s("integer", "Simulation tick.")),
            ("seed", "--seed", "opt", _s("integer", "Deterministic seed.")),
            ("tape", "--tape", "opt", _s("string", "Input tape (.aei3).")),
            ("config", "--config", "opt", _s("string", "Optional game config file.")),
            ("data_pack", "--data-pack", "opt", _s("string", "Optional data pack file.")),
            ("width", "--width", "opt", _s("integer", "Render width.")),
            ("height", "--height", "opt", _s("integer", "Render height.")),
            ("max_instances", "--max-instances", "opt", _s("integer", "GPU instance cap.")),
            ("font", "--font", "opt", _s("string", "Path to UTF-8 .ttf font file.")),
            ("out", "--out", "opt", _s("string", "Output JSON report path.")),
            ("validate", "--validate", "flag", _s("boolean", "Enable GPU validation layers.")),
        ],
    },
    {
        "tool": "reify_why_silent",
        "subcmd": "why-silent",
        "description": "Reverse causal audio silence/drop tracer (`reify.why_silent/1`, `reify why-silent`).",
        "required": ["game"],
        "options": [
            ("game", "--game", "opt", _s("string", "Path to ABI v3 game plugin (.so/.dylib).")),
            ("tape", "--tape", "opt", _s("string", "Input tape (.aei3).")),
            ("tick", "--tick", "opt", _s("integer", "Tick to trace.")),
            ("seed", "--seed", "opt", _s("integer", "Deterministic seed.")),
            ("config", "--config", "opt", _s("string", "Optional game config file.")),
            ("data_pack", "--data-pack", "opt", _s("string", "Optional data pack file.")),
            ("cause_event_id", "--cause-event-id", "opt", _s("integer", "64-bit cause event ID.")),
            ("cue_id", "--cue-id", "opt", _s("integer", "Audio cue ID.")),
            ("sfx_gain", "--sfx-gain", "opt", _s("number", "SFX bus gain override.")),
            ("master_gain", "--master-gain", "opt", _s("number", "Master bus gain override.")),
            ("cull_radius", "--cull-radius", "opt", _s("number", "Spatial cull radius.")),
            ("listener", "--listener", "opt", _s("string", "Listener position 'x,y,z'.")),
            ("ring_capacity", "--ring-capacity", "opt", _s("integer", "Audio ring buffer capacity.")),
            ("no_drain_ring", "--no-drain-ring", "flag", _s("boolean", "Simulate undrained audio ring buffer.")),
        ],
    },
]

assert len(COMMAND_SPECS) == 29, f"Expected 29 CLI subcommand specs, got {len(COMMAND_SPECS)}"


def _build_args_from_spec(spec: dict[str, Any], params: dict[str, Any]) -> tuple[list[str] | None, dict[str, Any] | None]:
    required = spec.get("required", [])
    if required and not params.get("extra_args"):
        missing = [k for k in required if params.get(k) is None or params.get(k) == ""]
        if missing:
            return None, {
                "ok": False,
                "error": f"Missing required parameter(s) for `reify {spec['subcmd']}`: {', '.join(missing)}",
            }

    if spec["subcmd"] == "sweep" and not params.get("spec") and not params.get("grid") and not params.get("extra_args"):
        return None, {
            "ok": False,
            "error": "Provide either `spec` (<sweep_spec.json>) or `grid` (list of `key=min:max:steps`).",
        }

    args: list[str] = [spec["subcmd"]]
    for param_key, cli_flag, kind, _schema in spec["options"]:
        val = params.get(param_key)
        if kind == "opt":
            _append_opt(args, cli_flag, val)
        elif kind == "flag":
            _append_flag(args, cli_flag, val)
        elif kind == "repeat":
            _append_repeat(args, cli_flag, val)
        elif kind == "csv":
            _append_joined(args, cli_flag, val, ",")
        elif kind == "semi":
            _append_joined(args, cli_flag, val, ";")
    _append_extra_args(args, params.get("extra_args"))
    return args, None


def _make_tool_definition(spec: dict[str, Any]) -> dict[str, Any]:
    props: dict[str, Any] = {}
    for param_key, _cli_flag, _kind, schema in spec["options"]:
        props[param_key] = schema
    props["extra_args"] = {
        "type": "array",
        "items": {"type": "string"},
        "description": "Additional raw CLI arguments forwarded verbatim.",
    }
    props["cwd"] = {"type": "string", "description": "Optional working directory."}
    props["timeout_sec"] = {
        "type": "number",
        "description": "Subprocess timeout in seconds (1-600, default 60).",
    }
    input_schema: dict[str, Any] = {
        "type": "object",
        "properties": props,
        "additionalProperties": False,
    }
    if spec.get("required"):
        input_schema["required"] = list(spec["required"])
    return {
        "name": spec["tool"],
        "description": spec["description"],
        "inputSchema": input_schema,
    }


def _make_handler(spec: dict[str, Any]):
    def _handler(params: dict[str, Any]) -> tuple[dict[str, Any], bool]:
        binary = resolve_reify_binary()
        if not binary:
            return _missing_binary_response()

        args, err = _build_args_from_spec(spec, params)
        if err is not None or args is None:
            return err or {"ok": False, "error": "invalid arguments"}, True

        res = _run_reify(
            binary,
            args,
            timeout_sec=_clamp_timeout(params.get("timeout_sec")),
            cwd=params.get("cwd"),
        )
        if spec["subcmd"] == "gate" and params.get("out"):
            receipts = _collect_gate_receipts(Path(str(params["out"])))
            if receipts:
                res["receipts"] = receipts
        return res, not res["ok"]

    return _handler


# Backwards-compatible legacy handlers (callable by name without inflating the 29-tool list)
def handle_reify_status(params: dict[str, Any]) -> tuple[dict[str, Any], bool]:
    binary = resolve_reify_binary()
    if not binary:
        return _missing_binary_response()
    timeout_sec = _clamp_timeout(params.get("timeout_sec"))
    ver_res = _run_reify(binary, ["--version"], timeout_sec=timeout_sec)
    cmds_res = _run_reify(binary, ["--list-commands"], timeout_sec=timeout_sec)
    ver_data = ver_res.get("result") if isinstance(ver_res.get("result"), dict) else {}
    cmds_data = cmds_res.get("result") if isinstance(cmds_res.get("result"), dict) else {}
    commands = cmds_data.get("commands") if isinstance(cmds_data.get("commands"), list) else []
    out: dict[str, Any] = {
        "ok": ver_res.get("ok", False),
        "installed": True,
        "binary_path": binary,
        "version": ver_data.get("version"),
        "engine": ver_data.get("engine", "Reify"),
        "git_commit": ver_data.get("git_commit"),
        "abi_v3_version": ver_data.get("abi_v3_version"),
        "abi_v3_layout_hash": ver_data.get("abi_v3_layout_hash"),
        "scene_abi_version": ver_data.get("scene_abi_version"),
        "scene_abi_layout_hash": ver_data.get("scene_abi_layout_hash"),
        "implicit_padding_bytes": ver_data.get("implicit_padding_bytes"),
        "command_count": cmds_data.get("command_count", len(commands)),
        "commands": commands,
        "version_raw": ver_data or ver_res.get("stdout"),
    }
    if params.get("include_abi") is True:
        abi_res = _run_reify(binary, ["abi"], timeout_sec=timeout_sec)
        out["abi"] = abi_res.get("result") or abi_res.get("stdout")
    if params.get("include_modules") is True:
        mod_res = _run_reify(binary, ["modules"], timeout_sec=timeout_sec)
        out["modules"] = mod_res.get("result") or mod_res.get("stdout")
    return out, not out["ok"]


TOOL_DEFINITIONS: list[dict[str, Any]] = [_make_tool_definition(spec) for spec in COMMAND_SPECS]
SPEC_BY_SUBCMD: dict[str, dict[str, Any]] = {spec["subcmd"]: spec for spec in COMMAND_SPECS}
TOOL_HANDLERS: dict[str, Any] = {spec["tool"]: _make_handler(spec) for spec in COMMAND_SPECS}


def handle_reify_diagnose(params: dict[str, Any]) -> tuple[dict[str, Any], bool]:
    subcmd = str(params.get("command", "")).strip()
    spec = SPEC_BY_SUBCMD.get(subcmd)
    if spec is None:
        return (
            {
                "ok": False,
                "error": f"Unsupported diagnose command `{subcmd}`. Use one of the 29 direct `reify_*` tools.",
            },
            True,
        )
    forwarded = {k: v for k, v in params.items() if k != "command"}
    return TOOL_HANDLERS[spec["tool"]](forwarded)


# Legacy aliases remain callable for older clients while tools/list exposes the exact 29 CLI tools.
LEGACY_TOOL_HANDLERS: dict[str, Any] = {
    "reify_status": handle_reify_status,
    "reify_diagnose": handle_reify_diagnose,
}


def _jsonrpc_result(req_id: Any, result: dict[str, Any]) -> dict[str, Any]:
    return {"jsonrpc": "2.0", "id": req_id, "result": result}


def _jsonrpc_error(req_id: Any, code: int, message: str, data: Any = None) -> dict[str, Any]:
    err: dict[str, Any] = {"code": code, "message": message}
    if data is not None:
        err["data"] = data
    return {"jsonrpc": "2.0", "id": req_id, "error": err}


def dispatch_request(msg: dict[str, Any]) -> dict[str, Any] | None:
    """Process one JSON-RPC 2.0 request and return a response dict (or None for notifications)."""
    if not isinstance(msg, dict) or msg.get("jsonrpc") != "2.0":
        return _jsonrpc_error(msg.get("id") if isinstance(msg, dict) else None, -32600, "Invalid Request")

    method = msg.get("method")
    req_id = msg.get("id")
    is_notification = "id" not in msg

    if not isinstance(method, str):
        if is_notification:
            return None
        return _jsonrpc_error(req_id, -32600, "Invalid Request: missing method")

    if method == "notifications/initialized" or method.startswith("notifications/"):
        return None

    params = msg.get("params") or {}
    if not isinstance(params, dict):
        if is_notification:
            return None
        return _jsonrpc_error(req_id, -32602, "Invalid params: expected object")

    if method == "initialize":
        requested = params.get("protocolVersion")
        negotiated = (
            requested
            if isinstance(requested, str) and requested in SUPPORTED_PROTOCOL_VERSIONS
            else SUPPORTED_PROTOCOL_VERSIONS[0]
        )
        return _jsonrpc_result(
            req_id,
            {
                "protocolVersion": negotiated,
                "capabilities": {
                    "tools": {"listChanged": False},
                },
                "serverInfo": {
                    "name": SERVER_NAME,
                    "version": SERVER_VERSION,
                },
            },
        )

    if method == "ping":
        return _jsonrpc_result(req_id, {})

    if method == "tools/list":
        return _jsonrpc_result(req_id, {"tools": TOOL_DEFINITIONS})

    if method == "tools/call":
        tool_name = params.get("name")
        arguments = params.get("arguments") or {}
        handler = TOOL_HANDLERS.get(tool_name) if isinstance(tool_name, str) else None
        if handler is None and isinstance(tool_name, str):
            handler = LEGACY_TOOL_HANDLERS.get(tool_name)
        if handler is None:
            return _jsonrpc_error(req_id, -32602, f"Unknown tool: {tool_name}")
        if not isinstance(arguments, dict):
            return _jsonrpc_error(req_id, -32602, "Tool arguments must be an object")

        payload, is_error = handler(arguments)
        return _jsonrpc_result(
            req_id,
            {
                "content": [
                    {
                        "type": "text",
                        "text": json.dumps(payload, indent=2, sort_keys=True),
                    }
                ],
                "isError": is_error,
            },
        )

    if is_notification:
        return None
    return _jsonrpc_error(req_id, -32601, f"Method not found: {method}")


def main() -> int:
    for raw_line in sys.stdin:
        line = raw_line.strip()
        if not line:
            continue
        try:
            msg = json.loads(line)
        except json.JSONDecodeError as exc:
            resp = _jsonrpc_error(None, -32700, f"Parse error: {exc}")
            sys.stdout.write(json.dumps(resp) + "\n")
            sys.stdout.flush()
            continue

        resp = dispatch_request(msg)
        if resp is not None:
            sys.stdout.write(json.dumps(resp) + "\n")
            sys.stdout.flush()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
