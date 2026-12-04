"""scripts/ai_utility_pilot_full.py: run the approved 1,440-inference `ai-utility-pilot-v1` through local Ollama.

Launcher only. It changes nothing in the approved design: the sample, inputs, placebo pairing, D control,
instruction, schema, model options, validator and call order all come unchanged from scripts/ai_utility_pilot.py
(`run_pilot` -> `run_inference`: inputs in sorted-uid order, arms A, B, C, P per uid, repeats 1..3 consecutive).
Invalid output is recorded by the pilot, never repaired or retried.

What this adds (metadata/integrity only):
- preflight: protected files, instruction/schema hashes, model digest, loopback-only endpoint, and the re-derived
  inputs/D controls must equal the frozen run byte-for-byte (fail closed otherwise);
- one documented Ollama restart before the run (RESTART_PROCEDURE), no restart between calls or repeats;
- a per-call log (`call_log.jsonl`, appended + fsynced) with global call index, uid/arm/repeat, position within the
  uid block, arm-B ordinal, request/response hashes, model digest checked before every call, timing, token counts,
  done_reason, validation outcome and error class. The call index is matched against the expected fixed sequence;
  any mismatch or digest change aborts the whole run (it is not recorded as an ordinary runner error).
- keeps Windows awake for the process lifetime (SetThreadExecutionState; nothing persistent is changed).

Resume (explicit `--resume`, for a run interrupted e.g. by a reboot): nothing about the experiment changes. The
existing call_log.jsonl is parsed strictly and must hold calls 0..N-1 exactly (no gap, duplicate, reordering or
malformed line), each identical to the canonical sequence and self-consistent (raw hash, re-validation, digest, no
retry/repair); the original preflight, today's re-derived inputs and the run directory's input files must describe the
same frozen experiment, and no final artifact may exist. Calls 0..N-1 are then replayed from the log (never sent to
the model again, never rewritten); calls N.. are made live and appended to the same call_log.jsonl; the final
artifacts are built by the unchanged run_pilot/run_inference code path. The resume performs the same documented
Ollama restart once before call N and writes its own `<run_id>.resume_<ts>.preflight.json` / `.progress.json`;
the original preflight and progress files are left untouched. `--dry-run` validates and reports only.

Usage:
    python scripts/ai_utility_pilot_full.py --frozen-run ai-utility-pilot-v1_20261129T000000Z
    python scripts/ai_utility_pilot_full.py --frozen-run ai-utility-pilot-v1_20261129T000000Z \
        --run-id <existing run id> --resume [--dry-run]
"""

from __future__ import annotations

import argparse
import contextlib
from collections import Counter
import ctypes
from datetime import datetime, timezone
import hashlib
import importlib.util
import json
import os
import platform
from pathlib import Path
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import backtest.ai_utility_eval as ev  # noqa: E402
import backtest.ai_utility_pilot as pl  # noqa: E402
from backtest.ai_utility_ollama import OUTPUT_JSON_SCHEMA_SHA256, OllamaRunner  # noqa: E402

_spec = importlib.util.spec_from_file_location("aup", ROOT / "scripts" / "ai_utility_pilot.py")
aup = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(aup)

EXPECTED_DIGEST = "500a1f067a9f782620b40bee6f7b0c89e17ae61f686b92c24933e4ca4b2b8b41"
EXPECTED_INSTRUCTION_SHA256 = "8ad9a8faea29078235a55a72b79398915463b386c495c6e2923794ccaf6798d4"
EXPECTED_SCHEMA_SHA256 = "e312ff020ac4aa56bf4e8c1cb34e04bd917e4411ef89d2b6d8793e21fc8796e6"
EXPECTED_OPTIONS = {"temperature": 0, "seed": 20261129, "num_ctx": 16384, "num_predict": 2048}
EXPECTED_TOTAL = 1440
OLLAMA_DIR = Path(os.environ.get("LOCALAPPDATA", "")) / "Programs" / "Ollama"
FROZEN_FILES = ("sample_manifest.json", "holdout_manifest.json", "placebo_pairs.json", "inputs.jsonl",
                "input_hashes.json", "controls_D.json", "instruction.txt")
RESTART_PROCEDURE = [
    "taskkill /F /IM \"ollama app.exe\" (tray app) and taskkill /F /IM ollama.exe (server + model runners)",
    "wait until http://127.0.0.1:11434/api/version refuses connections",
    "start %LOCALAPPDATA%/Programs/Ollama/ollama app.exe (the app starts `ollama serve` with default host "
    "127.0.0.1:11434; OLLAMA_HOST unset)",
    "poll /api/version until it answers (<=180 s); require /api/ps to list no loaded model (cold start)",
    "performed once, immediately before call 0; never between calls or repeats",
]


class AbortRun(BaseException):
    """Integrity violation during inference. BaseException so run_inference cannot record it as a runner error."""


def _sha_file(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


def _get(path: str, timeout: float = 5.0) -> dict:
    import urllib.request
    with urllib.request.urlopen("http://127.0.0.1:11434" + path, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8"))


def _up() -> bool:
    try:
        _get("/api/version", 2.0)
        return True
    except Exception:  # noqa: BLE001
        return False


def restart_ollama() -> dict:
    t0 = datetime.now(timezone.utc).isoformat()
    for im in ("ollama app.exe", "ollama.exe"):
        subprocess.run(["taskkill", "/F", "/IM", im], capture_output=True)
    for _ in range(60):
        if not _up():
            break
        time.sleep(1)
    else:
        raise RuntimeError("Ollama still answering after taskkill")
    down = datetime.now(timezone.utc).isoformat()
    subprocess.Popen([str(OLLAMA_DIR / "ollama app.exe")], cwd=str(OLLAMA_DIR),
                     creationflags=0x00000008 | 0x00000200)  # DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP
    for _ in range(180):
        if _up():
            break
        time.sleep(1)
    else:
        raise RuntimeError("Ollama did not come back within 180 s")
    loaded = _get("/api/ps").get("models", [])
    if loaded:
        raise RuntimeError("a model is already loaded after restart")
    return {"procedure": RESTART_PROCEDURE, "started_utc": t0, "down_utc": down,
            "up_utc": datetime.now(timezone.utc).isoformat(), "models_loaded_after_restart": len(loaded),
            "version": _get("/api/version").get("version")}


def loopback_probe() -> dict:
    """Port 11434 must answer on 127.0.0.1 and refuse on every other local IPv4 address."""
    import socket
    addrs = sorted({ai[4][0] for ai in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET)})
    res = {}
    for a in addrs + ["127.0.0.1"]:
        s = socket.socket()
        s.settimeout(2)
        res[a] = s.connect_ex((a, 11434)) == 0
        s.close()
    ok = res["127.0.0.1"] and not any(v for a, v in res.items() if a != "127.0.0.1")
    return {"open": res, "loopback_only": ok}


class InstrumentedRunner:
    """Wraps OllamaRunner. Logs every call; aborts on sequence or digest violations."""

    def __init__(self, inner: OllamaRunner, sequence: list[dict], log_dir_fn, progress_path: Path, *,
                 start: int = 0, counts: dict | None = None, expect_log_bytes: int | None = None,
                 expect_log_sha256: str | None = None):
        """start/counts/expect_log_* are set only by --resume: the next call is sequence[start], and call_log.jsonl
        must be exactly the validated state (size and SHA-256). That expected state then follows this runner's own
        appends only: it is checked before every call and after every append, so any other writer aborts the run."""
        if (expect_log_bytes is None) != (expect_log_sha256 is None):
            raise ValueError("expect_log_bytes and expect_log_sha256 go together")
        self.inner, self.sequence, self.log_dir_fn, self.progress_path = inner, sequence, log_dir_fn, progress_path
        self.model_id, self.settings = inner.model_id, inner.settings
        self.n = self.start = start
        self.t_start = time.perf_counter()
        self.f = None
        self.expect_log_bytes, self.expect_log_sha256 = expect_log_bytes, expect_log_sha256
        self._log_hasher = None          # running SHA-256 of the expected log; seeded from the first verified read
        self.counts = dict(counts) if counts else {"ok": 0, "runner_error": 0, "valid": 0, "invalid": 0}

    def _verify_log(self, path: Path, when: str) -> None:
        """Resume only: the log must be byte-for-byte the state this runner expects. Never adopts a foreign change."""
        if self.expect_log_bytes is None:
            return
        data = path.read_bytes()
        sha = hashlib.sha256(data).hexdigest()
        if len(data) != self.expect_log_bytes or sha != self.expect_log_sha256:
            raise AbortRun(f"call_log.jsonl changed outside this runner {when}: expected {self.expect_log_bytes} "
                           f"bytes / {self.expect_log_sha256[:12]}, found {len(data)} bytes / {sha[:12]}")
        if self._log_hasher is None:
            self._log_hasher = hashlib.sha256(data)

    def _advance_log(self, written: bytes) -> None:
        """Resume only: fold exactly the bytes this runner just appended into the expected state."""
        if self.expect_log_bytes is None:
            return
        self._log_hasher.update(written)
        self.expect_log_bytes += len(written)
        self.expect_log_sha256 = self._log_hasher.hexdigest()

    def generate(self, request: str) -> str:
        if self.n >= len(self.sequence):
            raise AbortRun("more calls than the fixed sequence")
        exp = self.sequence[self.n]
        req_sha = ev.sha256_text(request)
        if req_sha != exp["request_sha256"]:
            raise AbortRun(f"call {self.n}: request differs from the fixed sequence")
        tags = _get("/api/tags", 30).get("models", [])
        digest = next((m.get("digest") for m in tags if m.get("name") == self.model_id), None)
        if digest != EXPECTED_DIGEST:
            raise AbortRun(f"call {self.n}: model digest changed")
        log_path = self.log_dir_fn() / "call_log.jsonl"
        self._verify_log(log_path, f"before call {self.n}")
        if self.f is None:
            self.f = log_path.open("a", encoding="utf-8", newline="\n")
        started = datetime.now(timezone.utc).isoformat()
        t0 = time.perf_counter()
        raw, err, exc = None, None, None
        self.inner.last_meta = {}
        try:
            raw = self.inner.generate(request)
        except Exception as e:  # noqa: BLE001
            err, exc = type(e).__name__, e
        wall = round(time.perf_counter() - t0, 2)
        v = ev.Validation(False, "RUNNER_ERROR") if err else ev.validate_output(raw)
        row = {**exp, "started_utc": started, "ended_utc": datetime.now(timezone.utc).isoformat(), "wall_s": wall,
               "model_digest_before_call": digest, "raw_sha256": ev.sha256_text(raw) if raw is not None else None,
               "raw": raw, "error_class": err, "valid": v.ok, "failure": v.failure, "n_claims": len(v.claims),
               "meta": dict(self.inner.last_meta), "retries": 0, "repairs": 0}
        line = json.dumps(row, sort_keys=True) + "\n"
        self.f.write(line)
        self.f.flush()
        os.fsync(self.f.fileno())
        self._advance_log(line.encode("utf-8"))
        self._verify_log(log_path, f"after appending call {self.n}")
        self.counts["runner_error" if err else "ok"] += 1
        self.counts["valid" if v.ok else "invalid"] += 1
        self.n += 1
        el = time.perf_counter() - self.t_start
        self.progress_path.write_text(json.dumps({
            "calls_done": self.n, "total": len(self.sequence), "elapsed_h": round(el / 3600, 2),
            "eta_h": round(el / (self.n - self.start) * (len(self.sequence) - self.n) / 3600, 1), **self.counts,
            "last": {k: row[k] for k in ("call_index", "uid", "arm", "repeat", "wall_s", "valid", "failure",
                                         "error_class")}}, indent=1), encoding="utf-8")
        if exc is not None:
            raise exc
        return raw


def build_sequence(inputs: list[pl.ArmInput], n_repeats: int) -> list[dict]:
    """The exact order run_inference uses, with position metadata."""
    seq, b_ord, uid_block = [], 0, {}
    for inp in inputs:
        uid_block.setdefault(inp.uid, len(uid_block))
        for rep in range(1, n_repeats + 1):
            i = len(seq)
            row = {"call_index": i, "uid": inp.uid, "uid_block_index": uid_block[inp.uid], "arm": inp.arm,
                   "repeat": rep, "position_in_uid_block": sum(1 for s in seq if s["uid"] == inp.uid),
                   "input_sha256": inp.sha256, "request_sha256": ev.sha256_text(ev.compose_request(inp.text)),
                   "arm_b_ordinal": None}
            if inp.arm == "B":
                row["arm_b_ordinal"] = b_ord
                b_ord += 1
            seq.append(row)
    return seq


def keep_awake() -> None:
    if sys.platform == "win32":
        ctypes.windll.kernel32.SetThreadExecutionState(0x80000000 | 0x00000001)  # CONTINUOUS | SYSTEM_REQUIRED


# ------------------------------------------------------------------------------------------- resume (--resume)
# Fields of every call_log.jsonl record (InstrumentedRunner.generate). The first group comes from the fixed sequence.
SEQ_FIELDS = ("call_index", "uid", "uid_block_index", "arm", "repeat", "position_in_uid_block", "input_sha256",
              "request_sha256", "arm_b_ordinal")
LOG_FIELDS = frozenset(SEQ_FIELDS) | {"started_utc", "ended_utc", "wall_s", "model_digest_before_call",
                                      "raw_sha256", "raw", "error_class", "valid", "failure", "n_claims", "meta",
                                      "retries", "repairs"}
# Preflight values that define the frozen experiment. A resume must reproduce every one of them exactly.
FROZEN_CONFIG_CHECKS = ("instruction_sha256", "schema_sha256", "frozen_file_sha256", "total_inferences",
                        "arm_order_within_uid", "sample_size", "model_arms", "control_arm")


class ResumeRefused(Exception):
    """Persisted state cannot be continued safely. Raised before anything is started or written."""


def read_call_log(path: Path) -> tuple[list[dict], int]:
    """Strict parse: every line one complete JSON object, file ends with a newline. Never repairs anything."""
    if not path.is_file():
        raise ResumeRefused(f"{path.name} does not exist")
    data = path.read_bytes()
    if not data:
        raise ResumeRefused("call_log.jsonl is empty: nothing to resume")
    if not data.endswith(b"\n"):
        raise ResumeRefused("call_log.jsonl is malformed: the last line is incomplete (no trailing newline)")
    rows = []
    for ln, line in enumerate(data[:-1].split(b"\n"), 1):
        try:
            row = json.loads(line.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as e:
            raise ResumeRefused(f"call_log.jsonl is malformed at line {ln}: {type(e).__name__}") from None
        if not isinstance(row, dict):
            raise ResumeRefused(f"call_log.jsonl is malformed at line {ln}: not a JSON object")
        rows.append(row)
    return rows, len(data)


def validate_persisted_calls(rows: list[dict], sequence: list[dict], expected_digest: str = EXPECTED_DIGEST) -> int:
    """Return N = the first missing call index. Refuse gaps, duplicates, reordering, any deviation from the canonical
    call sequence, an already complete run, and any record that is inconsistent with itself."""
    idx = []
    for ln, r in enumerate(rows, 1):
        if type(r.get("call_index")) is not int:
            raise ResumeRefused(f"call_log.jsonl line {ln}: call_index missing or not an integer")
        idx.append(r["call_index"])
    dup = sorted(i for i, k in Counter(idx).items() if k > 1)
    if dup:
        raise ResumeRefused(f"duplicate call_index values: {dup[:10]}")
    missing = sorted(set(range(max(idx) + 1)) - set(idx)) if min(idx) >= 0 else [min(idx)]
    if missing:
        raise ResumeRefused(f"missing call_index values (gap): {missing[:10]}")
    if idx != list(range(len(idx))):
        raise ResumeRefused("call_index values are not in ascending order in the file")
    n = len(rows)
    if n > len(sequence):
        raise ResumeRefused(f"{n} persisted calls exceed the fixed sequence of {len(sequence)}")
    if n == len(sequence):
        raise ResumeRefused(f"run already complete: {n}/{len(sequence)} calls persisted")
    for r, exp in zip(rows, sequence):
        i = r["call_index"]
        if set(r) != LOG_FIELDS:
            raise ResumeRefused(f"call {i}: unexpected record fields {sorted(set(r) ^ LOG_FIELDS)}")
        diff = [k for k in SEQ_FIELDS if r[k] != exp[k]]
        if diff:
            raise ResumeRefused(f"call {i}: does not match the canonical call order in {diff}")
        if r["model_digest_before_call"] != expected_digest:
            raise ResumeRefused(f"call {i}: recorded model digest differs from the frozen digest")
        if r["retries"] != 0 or r["repairs"] != 0:
            raise ResumeRefused(f"call {i}: records a retry or repair")
        if r["error_class"] is not None:
            if (r["raw"], r["raw_sha256"], r["valid"], r["failure"], r["n_claims"]) != \
                    (None, None, False, "RUNNER_ERROR", 0):
                raise ResumeRefused(f"call {i}: inconsistent runner-error record")
            continue
        if not isinstance(r["raw"], str) or r["raw_sha256"] != ev.sha256_text(r["raw"]):
            raise ResumeRefused(f"call {i}: raw output does not match its recorded SHA-256")
        v = ev.validate_output(r["raw"])
        if (v.ok, v.failure, len(v.claims)) != (r["valid"], r["failure"], r["n_claims"]):
            raise ResumeRefused(f"call {i}: re-validation of the raw output differs from the recorded outcome")
    return n


def check_frozen_config(original_pre: dict, checks: dict, *, run_id: str, frozen_run: str, run_dir: Path) -> None:
    """The original run's preflight, today's re-derived preflight and the run directory must all describe the same
    frozen experiment."""
    if original_pre.get("run_id") != run_id:
        raise ResumeRefused("original preflight belongs to a different run_id")
    if original_pre.get("frozen_run") != frozen_run:
        raise ResumeRefused(f"--frozen-run differs from the original run's ({original_pre.get('frozen_run')})")
    if original_pre.get("preflight_ok") is not True:
        raise ResumeRefused("the original run's preflight did not pass")
    oc = original_pre.get("checks", {})
    diff = [k for k in FROZEN_CONFIG_CHECKS if oc.get(k) != checks.get(k)]
    if diff:
        raise ResumeRefused(f"frozen configuration differs from the original run in {diff}")
    if oc.get("options") != EXPECTED_OPTIONS:
        raise ResumeRefused("the original run's model options differ from the frozen options")
    run_sha = {f: _sha_file(run_dir / f) if (run_dir / f).is_file() else None for f in FROZEN_FILES}
    bad = [f for f in FROZEN_FILES if run_sha[f] != checks["frozen_file_sha256"].get(f)]
    if bad:
        raise ResumeRefused(f"run directory inputs differ from the frozen run: {bad}")
    if original_pre.get("identity", {}).get("model_digest") != EXPECTED_DIGEST:
        raise ResumeRefused("the original run's model digest differs from the frozen digest")


def prepare_resume(out_root: Path, run_id: str, frozen_run: str, checks: dict, sequence: list[dict]) -> dict:
    """Read-only validation of an interrupted run. Returns what the resume needs; raises ResumeRefused otherwise."""
    run_dir = Path(out_root) / run_id
    if not run_dir.is_dir():
        raise ResumeRefused(f"run directory {run_dir} does not exist")
    done = [f for f in (*aup.FINAL_OUTPUTS, "preflight.json", "postflight.json") if (run_dir / f).exists()]
    if done:
        raise ResumeRefused(f"run already finalised: {done}")
    pre_path = Path(out_root) / f"{run_id}.preflight.json"
    if not pre_path.is_file():
        raise ResumeRefused(f"original preflight {pre_path.name} does not exist")
    original = json.loads(pre_path.read_text(encoding="utf-8"))
    check_frozen_config(original, checks, run_id=run_id, frozen_run=frozen_run, run_dir=run_dir)
    rows, nbytes = read_call_log(run_dir / "call_log.jsonl")
    n = validate_persisted_calls(rows, sequence)
    err = sum(r["error_class"] is not None for r in rows)
    val = sum(r["valid"] is True for r in rows)
    return {"run_dir": run_dir, "original_preflight": original, "rows": rows, "n": n, "log_bytes": nbytes,
            "log_sha256": _sha_file(run_dir / "call_log.jsonl"),
            "counts": {"ok": n - err, "runner_error": err, "valid": val, "invalid": n - val}}


class ReplayRunner:
    """Serves calls 0..N-1 from the persisted call log (no model call, nothing written), then hands every later call
    to the live InstrumentedRunner, whose index starts at N. run_inference therefore receives exactly the outputs of
    the original calls, and the final artifacts are built by the unchanged code path."""

    def __init__(self, persisted: list[dict], live: InstrumentedRunner):
        self.persisted, self.live = persisted, live
        self.model_id, self.settings = live.model_id, live.settings
        self.i = 0

    def generate(self, request: str) -> str:
        if self.i >= len(self.persisted):
            return self.live.generate(request)
        row = self.persisted[self.i]
        if ev.sha256_text(request) != row["request_sha256"]:
            raise AbortRun(f"replay of call {self.i}: request differs from the persisted call")
        self.i += 1
        if row["error_class"] is not None:   # recorded by run_inference as RUNNER_ERROR, exactly as originally
            raise type(row["error_class"], (Exception,), {})("replayed runner error")
        return row["raw"]


# ------------------------------------------------------------------------------------------- preflight, run
# ------------------------------------------------------------------------------------------- runner ownership locks
# Two kernel-enforced locks, both taken before any validation that can lead to execution, any Ollama restart and any
# model call: one per run (`<run_id>.run.lock`) and one for the machine's single Ollama (`ollama_runner.lock`), since
# a runner of ANY run restarts Ollama and would kill another runner's in-flight call (the 2026-12-03 incident).
OLLAMA_LOCK_NAME = "ollama_runner.lock"
_LOCK_OFFSET = 1 << 30      # the OS lock covers one byte far beyond the record, so the record stays readable by others
_HELD: set[str] = set()     # lock files held by this process (diagnostics/tests)


class RunLocked(Exception):
    """Another live process owns the lock. Raised before anything is validated, restarted, called or written."""


def _process_start_utc() -> str | None:
    """Creation time of this process (Windows), so pid reuse cannot be mistaken for the same owner."""
    if sys.platform != "win32":
        return None
    try:
        from ctypes import wintypes
        k32 = ctypes.WinDLL("kernel32", use_last_error=True)        # private instance: no global argtypes changes
        k32.GetCurrentProcess.restype = wintypes.HANDLE
        k32.GetProcessTimes.argtypes = [wintypes.HANDLE] + [ctypes.POINTER(wintypes.FILETIME)] * 4
        t = [wintypes.FILETIME() for _ in range(4)]
        if not k32.GetProcessTimes(k32.GetCurrentProcess(), *(ctypes.byref(x) for x in t)):
            return None
        ticks = (t[0].dwHighDateTime << 32) | t[0].dwLowDateTime     # 100 ns since 1601-01-01 UTC
        from datetime import timedelta
        return (datetime(1601, 1, 1, tzinfo=timezone.utc) + timedelta(microseconds=ticks // 10)).isoformat()
    except Exception:  # noqa: BLE001 - metadata only
        return None


def _os_lock(fd: int) -> None:
    if sys.platform == "win32":
        import msvcrt
        os.lseek(fd, _LOCK_OFFSET, os.SEEK_SET)
        msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)                      # non-blocking; OSError if held elsewhere
    else:
        import fcntl
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)


def _os_unlock(fd: int) -> None:
    if sys.platform == "win32":
        import msvcrt
        os.lseek(fd, _LOCK_OFFSET, os.SEEK_SET)
        msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
    else:
        import fcntl
        fcntl.flock(fd, fcntl.LOCK_UN)


def read_lock_record(path: Path) -> dict | None:
    """The ownership record, for information only: whether a lock is live is decided by the OS lock alone."""
    try:
        return json.loads(path.read_bytes().decode("utf-8"))
    except FileNotFoundError:
        return None
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        return {"unreadable": True}


class OwnershipLock:
    """Exclusive ownership of `path` by this process, enforced by the OS (msvcrt.locking / flock). The OS drops the
    lock when the process ends for any reason (normal exit, exception, kill, crash, reboot), so a leftover file is
    never treated as ownership and nothing is ever judged stale by age: if the OS lock can be taken, no live process
    holds it. Only the holder writes the record; the file is never deleted (deleting would open an unlink race)."""

    def __init__(self, path: Path, *, run_id: str, mode: str):
        self.path, self.run_id, self.mode = Path(path), run_id, mode
        self.fd: int | None = None
        self.record: dict = {}

    def _write(self, rec: dict) -> None:
        data = json.dumps(rec, indent=1, sort_keys=True).encode("utf-8")
        os.lseek(self.fd, 0, os.SEEK_SET)
        os.ftruncate(self.fd, 0)
        os.write(self.fd, data)
        os.fsync(self.fd)

    def acquire(self) -> "OwnershipLock":
        fd = os.open(self.path, os.O_RDWR | os.O_CREAT, 0o644)
        try:
            _os_lock(fd)
        except OSError:
            os.close(fd)
            raise RunLocked(f"{self.path.name} is owned by another live runner; nothing was validated, restarted, "
                            f"called or written. Owner record: {json.dumps(read_lock_record(self.path))}") from None
        self.fd = fd
        previous = read_lock_record(self.path)                       # safe: we are now the only possible writer
        self.record = {"lock": self.path.name, "state": "held", "run_id": self.run_id, "mode": self.mode,
                       "pid": os.getpid(), "process_start_utc": _process_start_utc(), "host": platform.node(),
                       "argv": sys.argv, "acquired_utc": datetime.now(timezone.utc).isoformat()}
        if previous and previous.get("state") != "released":
            # Its owner ended without releasing (killed/crashed/rebooted): the OS freed the lock, so it is not alive.
            self.record["previous_owner_ended_without_release"] = previous
        self._write(self.record)
        _HELD.add(str(self.path.resolve()))
        return self

    def release(self) -> None:
        if self.fd is None:
            return
        try:
            self.record = {**self.record, "state": "released",
                           "released_utc": datetime.now(timezone.utc).isoformat()}
            self._write(self.record)
        finally:
            try:
                _os_unlock(self.fd)
            finally:
                os.close(self.fd)
                self.fd = None
                _HELD.discard(str(self.path.resolve()))

    def __enter__(self) -> "OwnershipLock":
        return self.acquire()

    def __exit__(self, *exc) -> None:
        self.release()


def lock_paths(out_root: Path, run_id: str) -> tuple[Path, Path]:
    return Path(out_root) / f"{run_id}.run.lock", Path(out_root) / OLLAMA_LOCK_NAME


def runner_locks(out_root: Path, run_id: str, mode: str) -> contextlib.ExitStack:
    """Acquire the run lock, then the Ollama lock (fixed order). All or nothing; raises RunLocked."""
    stack = contextlib.ExitStack()
    try:
        for p in lock_paths(out_root, run_id):
            stack.enter_context(OwnershipLock(p, run_id=run_id, mode=mode))
    except BaseException:
        stack.close()
        raise
    return stack


def _locked_or_exit(out_root: Path, run_id: str, mode: str) -> contextlib.ExitStack:
    try:
        return runner_locks(out_root, run_id, mode)
    except RunLocked as e:
        sys.exit(f"RUN LOCKED: {e}")


def static_checks(frozen: Path) -> tuple[dict, list[dict]]:
    """Every preflight check that needs no Ollama, plus the fixed call sequence."""
    c: dict = {}
    c["protected_drift"] = aup.protected_drift()
    c["instruction_sha256"] = ev.INSTRUCTION_SHA256
    c["instruction_ok"] = ev.INSTRUCTION_SHA256 == EXPECTED_INSTRUCTION_SHA256
    c["instruction_file_equals_code"] = (frozen / "instruction.txt").read_text(encoding="utf-8") == ev.INSTRUCTION
    c["schema_sha256"] = OUTPUT_JSON_SCHEMA_SHA256
    c["schema_ok"] = OUTPUT_JSON_SCHEMA_SHA256 == EXPECTED_SCHEMA_SHA256
    c["frozen_file_sha256"] = {f: _sha_file(frozen / f) for f in FROZEN_FILES}

    segments = pl.load_segments()
    universe, _ = pl.build_signal_universe(segments)
    sample = pl.stratified_sample(universe)
    pairs = pl.placebo_pairs(sample)
    inputs, controls = pl.build_inputs(segments, sample, pairs)
    frozen_hashes = json.loads((frozen / "input_hashes.json").read_text(encoding="utf-8"))
    c["inputs_equal_frozen"] = {f"{i.uid}#{i.arm}": i.sha256 for i in inputs} == frozen_hashes
    c["controls_D_equal_frozen"] = json.loads((frozen / "controls_D.json").read_text(encoding="utf-8")) == \
        json.loads(json.dumps(controls, sort_keys=True, default=str))
    frozen_sample = [s["uid"] for s in json.loads((frozen / "sample_manifest.json").read_text(encoding="utf-8"))["signals"]]
    c["sample_equal_frozen"] = [s.uid for s in sample] == frozen_sample
    c["sample_size"] = len(sample)
    c["model_arms"], c["control_arm"] = list(pl.MODEL_ARMS), pl.CONTROL_ARM
    c["arms_ok"] = tuple(pl.MODEL_ARMS) == ("A", "B", "C", "P") and pl.CONTROL_ARM == "D" \
        and {i.arm for i in inputs} == {"A", "B", "C", "P"}
    seq = build_sequence(inputs, aup.N_REPEATS)
    c["total_inferences"] = len(seq)
    c["total_ok"] = len(seq) == EXPECTED_TOTAL == len(inputs) * aup.N_REPEATS
    c["d_counted_as_inference"] = any(s["arm"] == "D" for s in seq)
    c["arm_order_within_uid"] = [s["arm"] + str(s["repeat"]) for s in seq[:12]]
    return c, seq


def static_ok(c: dict) -> bool:
    return bool(not c["protected_drift"] and c["instruction_ok"] and c["instruction_file_equals_code"]
                and c["schema_ok"] and c["inputs_equal_frozen"] and c["controls_D_equal_frozen"]
                and c["sample_equal_frozen"] and c["arms_ok"] and c["total_ok"] and not c["d_counted_as_inference"])


def live_checks(pre: dict, runner: OllamaRunner) -> bool:
    """Options, loopback, the single documented Ollama restart, model identity. Fills pre; returns whether all pass."""
    c = pre["checks"]
    c["options"] = runner.options
    c["options_ok"] = runner.options == EXPECTED_OPTIONS and runner.settings["think"] is False \
        and runner.settings["stream"] is False
    c["loopback_pre_restart"] = loopback_probe()
    pre["restart"] = restart_ollama()
    c["loopback_post_restart"] = loopback_probe()
    pre["identity"] = runner.runtime_identity()
    c["digest_ok"] = pre["identity"]["model_digest"] == EXPECTED_DIGEST
    return bool(c["options_ok"] and c["digest_ok"] and c["loopback_pre_restart"]["loopback_only"]
                and c["loopback_post_restart"]["loopback_only"])


def run_calls(run_id: str, out_root: Path, inner, seq: list[dict], progress: Path, state: dict | None = None):
    """Fresh (state None): every call live. Resume: calls < state['n'] replayed, the rest live and appended."""
    log_dir = lambda: Path(out_root) / run_id  # noqa: E731
    if state is None:
        wrapped = InstrumentedRunner(inner, seq, log_dir, progress)
        return aup.run_pilot(run_id, runner=wrapped, out_root=out_root), wrapped, None
    wrapped = InstrumentedRunner(inner, seq, log_dir, progress, start=state["n"], counts=state["counts"],
                                 expect_log_bytes=state["log_bytes"], expect_log_sha256=state["log_sha256"])
    replay = ReplayRunner(state["rows"], wrapped)
    return aup.run_pilot(run_id, runner=replay, out_root=out_root, resume=True), wrapped, replay


def postflight(res: dict, wrapped: InstrumentedRunner, runner: OllamaRunner, frozen: Path, t0: str) -> dict:
    run_dir = Path(res["run_dir"])
    return {"inference_started_utc": t0, "inference_ended_utc": datetime.now(timezone.utc).isoformat(),
            "calls_logged": wrapped.n, "counts": wrapped.counts,
            "identity_after": runner.runtime_identity(), "loopback_after": loopback_probe(),
            "protected_drift_after": aup.protected_drift(),
            "run_files_equal_frozen": {f: _sha_file(run_dir / f) == _sha_file(frozen / f) for f in FROZEN_FILES},
            "status": res["status"], "records": res["metrics"]["model_runs_executed"]}


def main_resume(args, out_root: Path, frozen: Path) -> None:
    """--dry-run takes no lock (read-only; it must never block a real runner). A real resume holds both locks from
    before validation until it ends, so validation, Ollama restart and every append happen under exclusive ownership."""
    if args.dry_run:
        for p in lock_paths(out_root, args.run_id):
            print(f"lock record {p.name} (informational; liveness is decided only by the OS lock): "
                  f"{json.dumps(read_lock_record(p))}")
        _resume(args, out_root, frozen)
        return
    with _locked_or_exit(out_root, args.run_id, "resume"):
        _resume(args, out_root, frozen)


def _resume(args, out_root: Path, frozen: Path) -> None:
    try:
        c, seq = static_checks(frozen)
        if not static_ok(c):
            raise ResumeRefused("static preflight failed: " + json.dumps(c, sort_keys=True, default=str))
        state = prepare_resume(out_root, args.run_id, args.frozen_run, c, seq)
    except (ResumeRefused, pl.PilotDataError) as e:
        sys.exit(f"RESUME REFUSED: {e}")
    n = state["n"]
    summary = {"run_id": args.run_id, "persisted_calls": n, "first_missing_call_index": n,
               "remaining_calls": len(seq) - n, "next_call": {k: seq[n][k] for k in ("call_index", "uid", "arm",
                                                                                     "repeat")},
               "persisted_counts": state["counts"], "call_log_bytes": state["log_bytes"],
               "call_log_sha256": state["log_sha256"]}
    print(json.dumps(summary, indent=1, sort_keys=True), flush=True)
    if args.dry_run:
        print("DRY RUN: validation only. Ollama untouched, no call made, nothing written.")
        return

    keep_awake()
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    rpre_path = out_root / f"{args.run_id}.resume_{stamp}.preflight.json"
    progress = out_root / f"{args.run_id}.resume_{stamp}.progress.json"
    rpre: dict = {"run_id": args.run_id, "frozen_run": args.frozen_run, "mode": "resume", "resume": summary,
                  "checks": c}
    runner = OllamaRunner()
    live_ok = live_checks(rpre, runner)
    rpre["identity_equals_original"] = rpre["identity"] == state["original_preflight"].get("identity")
    rpre["options_equal_original"] = c["options"] == state["original_preflight"]["checks"].get("options")
    ok = static_ok(c) and live_ok and rpre["identity_equals_original"] and rpre["options_equal_original"]
    rpre["preflight_ok"] = ok
    with rpre_path.open("x", encoding="utf-8", newline="\n") as f:   # never overwrites
        f.write(json.dumps(rpre, indent=1, sort_keys=True, default=str))
    print(json.dumps(rpre, indent=1, sort_keys=True, default=str), flush=True)
    if not ok:
        sys.exit("RESUME PREFLIGHT FAILED")

    t0 = datetime.now(timezone.utc).isoformat()
    res, wrapped, replay = run_calls(args.run_id, out_root, runner, seq, progress, state)
    run_dir = Path(res["run_dir"])
    post = postflight(res, wrapped, runner, frozen, t0)
    post["resume"] = {"resumed_from_call_index": n, "replayed_calls": replay.i, "live_calls": wrapped.n - n,
                      "persisted_call_log_sha256_before": state["log_sha256"],
                      "original_preflight": f"{args.run_id}.preflight.json", "resume_preflight": rpre_path.name}
    (run_dir / "preflight.json").write_bytes((out_root / f"{args.run_id}.preflight.json").read_bytes())
    (run_dir / "resume_preflight.json").write_bytes(rpre_path.read_bytes())
    (run_dir / "postflight.json").write_text(json.dumps(post, indent=1, sort_keys=True, default=str), encoding="utf-8")
    print(json.dumps(post, indent=1, sort_keys=True, default=str))


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--frozen-run", required=True)
    ap.add_argument("--run-id", default=None, help="fresh run: new id (default: timestamped); --resume: existing id")
    ap.add_argument("--resume", action="store_true",
                    help="continue the interrupted run --run-id from its first missing call index")
    ap.add_argument("--dry-run", action="store_true",
                    help="with --resume: validate and report only (no Ollama restart, no call, no write)")
    args = ap.parse_args()
    if args.dry_run and not args.resume:
        ap.error("--dry-run requires --resume")
    if args.resume and not args.run_id:
        ap.error("--resume requires the existing --run-id")
    out_root = aup.OUT_ROOT
    frozen = out_root / args.frozen_run
    if args.resume:
        main_resume(args, out_root, frozen)
        return
    if args.run_id is None:
        args.run_id = "ai-utility-pilot-v1_full_" + datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    with _locked_or_exit(out_root, args.run_id, "fresh"):
        _fresh(args, out_root, frozen)


def _fresh(args, out_root: Path, frozen: Path) -> None:
    pre_path = out_root / f"{args.run_id}.preflight.json"
    progress = out_root / f"{args.run_id}.progress.json"
    keep_awake()

    pre: dict = {"run_id": args.run_id, "frozen_run": args.frozen_run, "checks": {}}
    c, seq = static_checks(frozen)
    pre["checks"] = c
    runner = OllamaRunner()
    live_ok = live_checks(pre, runner)
    ok = static_ok(c) and live_ok
    pre["preflight_ok"] = ok
    pre_path.write_text(json.dumps(pre, indent=1, sort_keys=True, default=str), encoding="utf-8")
    print(json.dumps(pre, indent=1, sort_keys=True, default=str), flush=True)
    if not ok:
        sys.exit("PREFLIGHT FAILED")

    t0 = datetime.now(timezone.utc).isoformat()
    res, wrapped, _ = run_calls(args.run_id, out_root, runner, seq, progress)
    run_dir = Path(res["run_dir"])
    post = postflight(res, wrapped, runner, frozen, t0)
    (run_dir / "preflight.json").write_text(pre_path.read_text(encoding="utf-8"), encoding="utf-8")
    (run_dir / "postflight.json").write_text(json.dumps(post, indent=1, sort_keys=True, default=str), encoding="utf-8")
    print(json.dumps(post, indent=1, sort_keys=True, default=str))


if __name__ == "__main__":
    main()
