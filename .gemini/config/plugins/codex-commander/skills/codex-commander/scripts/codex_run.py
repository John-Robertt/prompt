#!/usr/bin/env python3
"""Pure, zero-dependency CLI adapter for invoking local `codex exec` / `resume`.

Responsibilities (strictly mechanical):
- `check`: Probe local `codex` binary/version, 3-state Git status, and model source.
- `run`: Execute `codex exec` in a fresh session directory with explicit `--sandbox`,
  optional `--effort`/`--worktree`/`--model`/`--timeout`, process-group
  timeout cleanup, lossless Git worktree detection, strict completion-event checking,
  timeout/progress diagnostics, and atomic `meta.json` persistence (always preserving
  `thread_id` so interrupted or timed-out sessions can be inspected and resumed).
- `resume`: Execute `codex exec -s <sandbox> [-C <cwd>] resume ... -- <thread_id> -`
  with directory locking, isolated per-attempt logs, and failure-safe session identity.

Non-responsibilities:
- No workflow role presets, no rework-round blocking, no agent routing/fallback
  advice, and no code verification or Git commit actions.
"""
from __future__ import annotations

import argparse
from contextlib import contextmanager
import json
import os
from pathlib import Path
import shutil
import signal
import subprocess
import time
from typing import Any, Iterator, NoReturn

try:
    import fcntl
except ImportError:  # pragma: no cover - non-POSIX fallback
    fcntl = None  # type: ignore[assignment]

SANDBOX_CHOICES = ("read-only", "workspace-write")
EFFORT_CHOICES = ("low", "medium", "high", "xhigh")
DEFAULT_TIMEOUT_SEC = 900
MAX_TIMEOUT_SEC = 86400 * 30
RUN_RESERVED_FILES = ("meta.json", "events.jsonl", "stderr.log", "report.md", "thread_id.txt")


def _emit(payload: dict[str, Any]) -> None:
    print(json.dumps(payload, ensure_ascii=False, indent=2))


def _fail(message: str, *, code: int = 2, **extra: Any) -> NoReturn:
    _emit({"ok": False, "error": message, **extra})
    raise SystemExit(code)


def _effort_args(effort: str | None) -> list[str]:
    """Centralize reasoning-effort flag mapping for easy future CLI upgrades."""
    return ["-c", f"model_reasoning_effort={effort}"] if effort else []


def _resolve_model(cli_model: str | None) -> str | None:
    model = (cli_model or os.environ.get("CODEX_MODEL") or "").strip()
    return model or None


def _resolve_codex_bin() -> str | None:
    raw = shutil.which("codex")
    return os.path.abspath(raw) if raw else None


def _require_codex() -> str:
    codex_bin = _resolve_codex_bin()
    if not codex_bin:
        _fail("codex binary not found in PATH", code=2, available=False)
    return codex_bin


def _validate_timeout(timeout_sec: int) -> int:
    if timeout_sec < 0 or timeout_sec > MAX_TIMEOUT_SEC:
        _fail(f"--timeout must be between 0 and {MAX_TIMEOUT_SEC} seconds (got {timeout_sec}).")
    return timeout_sec


def _validate_thread_id(raw: str, *, source: str) -> str:
    tid = raw.strip()
    if not tid:
        _fail(f"Empty thread_id from {source}.")
    if tid.startswith("-"):
        _fail(f"Invalid thread_id from {source}: must not start with '-'.")
    if any(ch.isspace() or ord(ch) < 32 for ch in tid):
        _fail(f"Invalid thread_id from {source}: must not contain whitespace or control characters.")
    return tid


def _validate_sandbox(value: Any, *, source: str) -> str:
    if not isinstance(value, str) or value not in SANDBOX_CHOICES:
        _fail(f"Invalid sandbox from {source}: expected one of {SANDBOX_CHOICES}.")
    return value


def _detect_git(cwd: Path) -> tuple[str, str | None, str | None]:
    """Return `(status, git_root, error)` where status is 'git', 'not_git', or 'error'."""
    env = {**os.environ, "LC_ALL": "C"}
    try:
        proc = subprocess.run(
            ["git", "-C", str(cwd), "rev-parse", "--show-toplevel"],
            capture_output=True,
            text=True,
            env=env,
            timeout=5,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        return "error", None, str(exc)

    if proc.returncode == 0:
        return "git", proc.stdout.strip() or None, None

    stderr = (proc.stderr or "").strip()
    if proc.returncode == 128 and "not a git repository" in stderr.lower():
        return "not_git", None, None

    return "error", None, stderr or f"git rev-parse exited {proc.returncode}"


def _list_worktrees(cwd: Path) -> list[str] | None:
    """Losslessly list worktree paths via `-z`, returning None on enumeration error."""
    env = {**os.environ, "LC_ALL": "C"}
    try:
        proc = subprocess.run(
            ["git", "-C", str(cwd), "worktree", "list", "--porcelain", "-z"],
            capture_output=True,
            env=env,
            timeout=5,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    if proc.returncode != 0:
        return None

    paths: list[str] = []
    prefix = b"worktree "
    for record in proc.stdout.split(b"\x00"):
        if record.startswith(prefix):
            paths.append(os.fsdecode(record[len(prefix) :]))
    return paths


def _read_prompt(brief_path: str | None, prompt_text: str | None) -> tuple[str, Path | None]:
    if bool(brief_path) == bool(prompt_text):
        _fail("Exactly one of --brief or --prompt must be provided.")
    if brief_path:
        path = Path(brief_path).expanduser().resolve()
        if not path.is_file():
            _fail(f"Brief file not found: {path}")
        try:
            return path.read_text(encoding="utf-8"), path
        except (OSError, UnicodeDecodeError) as exc:
            _fail(f"Failed to read brief file {path}: {exc}")
    assert prompt_text is not None
    return prompt_text, None


def _check_brief_conflicts(src_brief: Path | None, protected_paths: list[Path]) -> None:
    if src_brief is None:
        return
    for target in protected_paths:
        if src_brief == target.resolve():
            _fail(f"Input --brief path conflicts with output artifact path: {target}")


def _atomic_write_text(path: Path, text: str) -> None:
    tmp_path = path.parent / f".{path.name}.{os.getpid()}.tmp"
    try:
        with tmp_path.open("w", encoding="utf-8") as fh:
            fh.write(text)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp_path, path)
    except OSError as exc:
        try:
            tmp_path.unlink(missing_ok=True)
        except OSError:
            pass
        _fail(f"Failed to atomically write {path}: {exc}")


def _atomic_write_json(path: Path, payload: dict[str, Any]) -> None:
    _atomic_write_text(path, json.dumps(payload, ensure_ascii=False, indent=2) + "\n")


@contextmanager
def _acquire_dir_lock(out_dir: Path) -> Iterator[None]:
    lock_path = out_dir / ".lock"
    if fcntl is None:
        yield
        return
    try:
        fh = lock_path.open("a+", encoding="utf-8")
    except OSError as exc:
        _fail(f"Failed to open lock file {lock_path}: {exc}")
    try:
        try:
            fcntl.flock(fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            _fail(f"Output directory is currently locked by another process: {out_dir}")
        except OSError as exc:
            _fail(f"Failed to lock {lock_path}: {exc}")
        yield
    finally:
        try:
            fcntl.flock(fh.fileno(), fcntl.LOCK_UN)
        except OSError:
            pass
        fh.close()


def _load_meta(meta_path: Path) -> tuple[dict[str, Any], bool]:
    if not meta_path.is_file():
        return {}, False
    try:
        raw = meta_path.read_text(encoding="utf-8")
        data = json.loads(raw)
    except (OSError, UnicodeDecodeError, json.JSONDecodeError, ValueError) as exc:
        _fail(f"Corrupt or unreadable meta.json ({meta_path}): {exc}")

    if not isinstance(data, dict):
        _fail(f"Invalid meta.json ({meta_path}): top-level JSON value must be an object.")

    for key in ("attempts", "rounds"):
        if key in data:
            val = data[key]
            if isinstance(val, bool) or not isinstance(val, int) or val < 0:
                _fail(f"Invalid meta.json ({meta_path}): '{key}' must be a non-negative integer.")
    for key in ("cwd", "thread_id", "model", "effort", "sandbox"):
        if key in data and data[key] is not None and not isinstance(data[key], str):
            _fail(f"Invalid meta.json ({meta_path}): '{key}' must be a string or null.")
    if data.get("sandbox") is not None and data["sandbox"] not in SANDBOX_CHOICES:
        _fail(f"Invalid meta.json ({meta_path}): unsupported sandbox {data['sandbox']!r}.")
    if data.get("effort") is not None and data["effort"] not in EFFORT_CHOICES:
        _fail(f"Invalid meta.json ({meta_path}): unsupported effort {data['effort']!r}.")
    return data, True


def _truncate_preview(text: str, limit: int = 300) -> str:
    compact = " ".join(text.split())
    if len(compact) <= limit:
        return compact
    return compact[: limit - 3] + "..."


def _parse_events(events_path: Path) -> dict[str, Any]:
    thread_id: str | None = None
    usage: dict[str, Any] | None = None
    errors: list[str] = []
    last_agent_message: str | None = None
    last_event_type: str | None = None
    pending_commands: dict[str, str] = {}
    completed_commands = 0
    event_count = 0
    bad_lines = 0
    turn_completed = False
    turn_failed = False

    if not events_path.is_file():
        return {
            "thread_id": None,
            "usage": None,
            "errors": [],
            "last_agent_message": None,
            "last_event_type": None,
            "pending_commands": [],
            "completed_commands": 0,
            "event_count": 0,
            "bad_lines": 0,
            "turn_completed": False,
            "turn_failed": False,
        }

    with events_path.open("r", encoding="utf-8", errors="replace") as fh:
        for raw_line in fh:
            line = raw_line.strip()
            if not line or not line.startswith("{"):
                continue
            try:
                ev = json.loads(line)
            except (json.JSONDecodeError, ValueError):
                bad_lines += 1
                continue
            if not isinstance(ev, dict):
                bad_lines += 1
                continue

            event_count += 1
            ev_type = ev.get("type")
            if isinstance(ev_type, str):
                last_event_type = ev_type

            raw_tid = ev.get("thread_id")
            if isinstance(raw_tid, str) and raw_tid.strip():
                if ev_type == "thread.started" or not thread_id:
                    thread_id = raw_tid.strip()

            if ev_type == "turn.completed":
                turn_completed = True
                if isinstance(ev.get("usage"), dict):
                    usage = ev["usage"]
            elif ev_type in ("error", "turn.failed"):
                if ev_type == "turn.failed":
                    turn_failed = True
                err_obj = ev.get("error")
                msg = ev.get("message")
                if not msg:
                    if isinstance(err_obj, dict):
                        msg = err_obj.get("message")
                    elif isinstance(err_obj, str):
                        msg = err_obj
                if msg:
                    errors.append(str(msg))
            elif ev_type == "item.started" and isinstance(ev.get("item"), dict):
                item = ev["item"]
                if item.get("type") == "command_execution":
                    item_id = str(item.get("id") or f"cmd_{event_count}")
                    cmd_text = str(item.get("command") or "")
                    pending_commands[item_id] = _truncate_preview(cmd_text, 240)
            elif ev_type == "item.completed" and isinstance(ev.get("item"), dict):
                item = ev["item"]
                item_type = item.get("type")
                if item_type == "command_execution":
                    item_id = str(item.get("id") or "")
                    pending_commands.pop(item_id, None)
                    completed_commands += 1
                elif item_type == "error" and item.get("message"):
                    errors.append(str(item["message"]))
                elif item_type == "agent_message" and isinstance(item.get("text"), str):
                    last_agent_message = item["text"]

    return {
        "thread_id": thread_id,
        "usage": usage,
        "errors": errors,
        "last_agent_message": last_agent_message,
        "last_event_type": last_event_type,
        "pending_commands": list(pending_commands.values()),
        "completed_commands": completed_commands,
        "event_count": event_count,
        "bad_lines": bad_lines,
        "turn_completed": turn_completed,
        "turn_failed": turn_failed,
    }


def _terminate_process_group(proc: subprocess.Popen[bytes]) -> None:
    if os.name == "posix":
        try:
            os.killpg(proc.pid, signal.SIGTERM)
        except ProcessLookupError:
            return
        try:
            proc.wait(timeout=3)
            return
        except subprocess.TimeoutExpired:
            pass
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            pass
    else:  # pragma: no cover - non-POSIX fallback
        proc.terminate()
        try:
            proc.wait(timeout=3)
            return
        except subprocess.TimeoutExpired:
            pass
        proc.kill()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            pass


def _execute_codex(
    cmd: list[str],
    *,
    cwd: Path,
    prompt_text: str,
    events_path: Path,
    stderr_path: Path,
    report_path: Path,
    timeout_sec: int,
) -> dict[str, Any]:
    start = time.monotonic()
    timed_out = False
    timeout = None if timeout_sec <= 0 else timeout_sec
    spawn_error: str | None = None
    exit_code = 1

    try:
        with events_path.open("wb") as ev_fh, stderr_path.open("wb") as err_fh:
            try:
                proc = subprocess.Popen(
                    cmd,
                    cwd=str(cwd),
                    stdin=subprocess.PIPE,
                    stdout=ev_fh,
                    stderr=err_fh,
                    start_new_session=(os.name == "posix"),
                )
            except OSError as exc:
                spawn_error = f"Failed to spawn codex process: {exc}"
                exit_code = 127
            else:
                try:
                    proc.communicate(input=prompt_text.encode("utf-8"), timeout=timeout)
                    exit_code = proc.returncode if proc.returncode is not None else 1
                except subprocess.TimeoutExpired:
                    timed_out = True
                    exit_code = 124
                    _terminate_process_group(proc)
                    if proc.stdin:
                        try:
                            proc.stdin.close()
                        except OSError:
                            pass
    except OSError as exc:
        _fail(f"Failed to open log files for execution: {exc}")

    duration_sec = round(time.monotonic() - start, 2)
    end_wall = time.time()
    parsed = _parse_events(events_path)
    idle_since_last_event_sec: float | None = None
    if parsed["event_count"] > 0 and events_path.is_file():
        try:
            idle_since_last_event_sec = round(max(0.0, end_wall - events_path.stat().st_mtime), 2)
        except OSError:
            idle_since_last_event_sec = None
    elif duration_sec > 0:
        idle_since_last_event_sec = duration_sec

    errors = list(parsed["errors"])
    if spawn_error:
        errors.append(spawn_error)
    if timed_out:
        errors.append(f"Timed out after {timeout_sec}s")

    completed_ok = (
        spawn_error is None
        and not timed_out
        and exit_code == 0
        and parsed["turn_completed"]
        and not parsed["turn_failed"]
    )
    if spawn_error is None and not timed_out and exit_code == 0 and not parsed["turn_completed"]:
        errors.append("Codex exited 0 without emitting a turn.completed event.")

    report_source = "none"
    if report_path.is_file() and report_path.stat().st_size > 0:
        report_source = "output_file"
    elif completed_ok and parsed["last_agent_message"]:
        _atomic_write_text(report_path, parsed["last_agent_message"])
        report_source = "event_fallback"

    diagnostics = {
        "event_count": parsed["event_count"],
        "completed_commands": parsed["completed_commands"],
        "last_event_type": parsed["last_event_type"],
        "pending_commands": parsed["pending_commands"],
        "last_agent_message_preview": (
            _truncate_preview(parsed["last_agent_message"], 300) if parsed["last_agent_message"] else None
        ),
        "idle_since_last_event_sec": idle_since_last_event_sec,
    }

    return {
        "ok": completed_ok,
        "exit_code": exit_code,
        "timed_out": timed_out,
        "duration_sec": duration_sec,
        "thread_id": parsed["thread_id"],
        "usage": parsed["usage"],
        "errors": errors,
        "event_count": parsed["event_count"],
        "bad_lines": parsed["bad_lines"],
        "turn_completed": parsed["turn_completed"],
        "turn_failed": parsed["turn_failed"],
        "report_source": report_source,
        "diagnostics": diagnostics,
    }


def _build_exec_cmd(
    codex_bin: str,
    *,
    sandbox: str,
    cwd: Path | None,
    model: str | None,
    effort: str | None,
    skip_git_repo_check: bool,
    report_path: Path,
    subcommand: str | None = None,
    worktree: bool = False,
    thread_id: str | None = None,
) -> list[str]:
    """Build `codex exec` / `codex exec ... resume` command with parent options first."""
    cmd = [codex_bin, "exec", "-s", sandbox]
    if cwd is not None:
        cmd.extend(["-C", str(cwd)])
    if model:
        cmd.append(f"--model={model}")
    cmd.extend(_effort_args(effort))

    if subcommand == "resume":
        cmd.append("resume")
        if skip_git_repo_check:
            cmd.append("--skip-git-repo-check")
        cmd.extend(["--json", "-o", str(report_path), "--", thread_id or "", "-"])
        return cmd

    if worktree:
        cmd.append("--worktree")
    if skip_git_repo_check:
        cmd.append("--skip-git-repo-check")
    cmd.extend(["--json", "-o", str(report_path), "-"])
    return cmd


def cmd_check(args: argparse.Namespace) -> int:
    cwd = Path(args.cwd).expanduser().resolve()
    if not cwd.is_dir():
        _fail(f"Working directory does not exist: {cwd}")

    codex_bin = _resolve_codex_bin()
    version: str | None = None
    available = False
    error: str | None = None
    if codex_bin:
        try:
            proc = subprocess.run(
                [codex_bin, "--version"],
                capture_output=True,
                text=True,
                timeout=10,
                check=False,
            )
            if proc.returncode == 0:
                version = proc.stdout.strip()
                available = True
            else:
                error = proc.stderr.strip() or f"codex --version exited {proc.returncode}"
        except (OSError, subprocess.TimeoutExpired) as exc:
            error = str(exc)
    else:
        error = "codex binary not found in PATH"

    git_status, git_root, git_error = _detect_git(cwd)
    model_override = _resolve_model(args.model)
    payload: dict[str, Any] = {
        "ok": available,
        "available": available,
        "codex_bin": codex_bin,
        "version": version,
        "cwd": str(cwd),
        "git_status": git_status,
        "is_git_repo": git_status == "git",
        "git_root": git_root,
        "worktree_supported": bool(available and git_status == "git"),
        "model_source": f"override ({model_override})" if model_override else "inherit (~/.codex/config.toml)",
    }
    if error:
        payload["error"] = error
    if git_error:
        payload["git_error"] = git_error
    _emit(payload)
    return 0 if available else 2


def cmd_run(args: argparse.Namespace) -> int:
    codex_bin = _require_codex()
    timeout_sec = _validate_timeout(args.timeout)
    sandbox = _validate_sandbox(args.sandbox, source="--sandbox")

    cwd = Path(args.cwd).expanduser().resolve()
    if not cwd.is_dir():
        _fail(f"Working directory does not exist: {cwd}")

    git_status, git_root, git_error = _detect_git(cwd)
    if git_status == "error":
        _fail(f"Git repository detection failed for {cwd}: {git_error}")
    is_git = git_status == "git"
    if args.worktree and not is_git:
        _fail("--worktree requires a Git repository.")

    out_dir = Path(args.out_dir).expanduser().resolve()
    try:
        out_dir.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        _fail(f"Failed to create output directory {out_dir}: {exc}")

    with _acquire_dir_lock(out_dir):
        existing = [name for name in RUN_RESERVED_FILES if (out_dir / name).exists()]
        if existing:
            _fail(
                f"Output directory already contains session artifacts {existing}; use a fresh --out-dir for `run`.",
                existing=existing,
            )

        prompt_text, src_brief = _read_prompt(args.brief, args.prompt)
        saved_brief = out_dir / "brief.md"
        events_path = out_dir / "events.jsonl"
        stderr_path = out_dir / "stderr.log"
        report_path = out_dir / "report.md"
        _check_brief_conflicts(
            src_brief,
            [out_dir / "meta.json", events_path, stderr_path, report_path, out_dir / "thread_id.txt", out_dir / ".lock"],
        )

        before_wts: list[str] | None = None
        if args.worktree:
            before_wts = _list_worktrees(cwd)
            if before_wts is None:
                _fail("Failed to enumerate existing Git worktrees before launching --worktree.")

        if src_brief is None or src_brief != saved_brief:
            _atomic_write_text(saved_brief, prompt_text)

        model = _resolve_model(args.model)
        cmd = _build_exec_cmd(
            codex_bin,
            sandbox=sandbox,
            cwd=cwd,
            model=model,
            effort=args.effort,
            skip_git_repo_check=(git_status == "not_git"),
            report_path=report_path,
            worktree=bool(args.worktree),
        )

        res = _execute_codex(
            cmd,
            cwd=cwd,
            prompt_text=prompt_text,
            events_path=events_path,
            stderr_path=stderr_path,
            report_path=report_path,
            timeout_sec=timeout_sec,
        )

        errors = list(res["errors"])
        worktree_status = "not_requested"
        worktree_path: str | None = None
        new_wts: list[str] = []
        if args.worktree:
            after_wts = _list_worktrees(cwd)
            if after_wts is None:
                worktree_status = "enum_failed"
                errors.append("Failed to enumerate Git worktrees after execution; cannot attribute worktree_path.")
            else:
                excluded = {os.path.realpath(p) for p in (before_wts or [])}
                if git_root:
                    excluded.add(os.path.realpath(git_root))
                new_wts = [wt for wt in after_wts if os.path.realpath(wt) not in excluded]
                if len(new_wts) == 1:
                    worktree_status = "detected"
                    worktree_path = new_wts[0]
                elif len(new_wts) > 1:
                    worktree_status = "ambiguous"
                    errors.append("Multiple new Git worktrees detected; cannot uniquely attribute worktree_path.")
                else:
                    worktree_status = "not_found"

        ok = bool(res["ok"])
        persisted_thread_id: str | None = None
        if res["thread_id"]:
            persisted_thread_id = res["thread_id"]
            _atomic_write_text(out_dir / "thread_id.txt", persisted_thread_id + "\n")

        meta: dict[str, Any] = {
            "command": "run",
            "cwd": str(cwd),
            "git_status": git_status,
            "is_git_repo": is_git,
            "git_root": git_root,
            "sandbox": sandbox,
            "worktree": bool(args.worktree),
            "worktree_status": worktree_status,
            "worktree_path": worktree_path,
            "worktree_paths": new_wts,
            "model": model,
            "effort": args.effort,
            "attempts": 1,
            "rounds": 1 if ok else 0,
            "thread_id": persisted_thread_id,
            "resumable": bool(persisted_thread_id),
            "exit_code": res["exit_code"],
            "timed_out": res["timed_out"],
            "turn_completed": res["turn_completed"],
            "turn_failed": res["turn_failed"],
            "duration_sec": res["duration_sec"],
            "report_path": str(report_path),
            "report_source": res["report_source"],
            "events_path": str(events_path),
            "stderr_path": str(stderr_path),
            "bad_lines": res["bad_lines"],
            "usage": res["usage"],
            "diagnostics": res["diagnostics"],
            "errors": errors,
        }
        _atomic_write_json(out_dir / "meta.json", meta)

        _emit({"ok": ok, **meta})
        return 0 if ok else (res["exit_code"] or 1)


def cmd_resume(args: argparse.Namespace) -> int:
    codex_bin = _require_codex()
    timeout_sec = _validate_timeout(args.timeout)

    out_dir = Path(args.out_dir).expanduser().resolve()
    try:
        out_dir.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        _fail(f"Failed to create output directory {out_dir}: {exc}")

    with _acquire_dir_lock(out_dir):
        meta_path = out_dir / "meta.json"
        meta, has_meta = _load_meta(meta_path)

        if args.thread_id is not None:
            thread_id = _validate_thread_id(args.thread_id, source="--thread-id")
        elif has_meta:
            raw_tid = meta.get("thread_id")
            if not raw_tid:
                _fail(f"No thread_id recorded in {meta_path}; pass --thread-id explicitly.")
            thread_id = _validate_thread_id(raw_tid, source="meta.json")
        else:
            tid_file = out_dir / "thread_id.txt"
            if not tid_file.is_file():
                _fail(f"No meta.json or thread_id.txt found in {out_dir}; pass --thread-id explicitly.")
            try:
                thread_id = _validate_thread_id(tid_file.read_text(encoding="utf-8"), source="thread_id.txt")
            except (OSError, UnicodeDecodeError) as exc:
                _fail(f"Failed to read {tid_file}: {exc}")

        if args.sandbox is not None:
            sandbox = _validate_sandbox(args.sandbox, source="--sandbox")
        elif meta.get("sandbox") is not None:
            sandbox = _validate_sandbox(meta["sandbox"], source="meta.json")
        else:
            _fail("No sandbox recorded in meta.json; pass --sandbox explicitly.")

        explicit_cwd = args.cwd is not None
        raw_cwd = args.cwd or meta.get("cwd")
        if not raw_cwd:
            _fail("No working directory recorded in meta.json; pass --cwd explicitly.")
        cwd = Path(raw_cwd).expanduser().resolve()
        if not cwd.is_dir():
            _fail(f"Working directory does not exist: {cwd}")

        git_status, git_root, git_error = _detect_git(cwd)
        if git_status == "error":
            _fail(f"Git repository detection failed for {cwd}: {git_error}")
        is_git = git_status == "git"

        prompt_text, src_brief = _read_prompt(args.brief, args.prompt)

        prev_attempts = int(meta.get("attempts", 1 if has_meta else 0))
        prev_rounds = int(meta.get("rounds", 0))
        attempt = prev_attempts + 1
        tag = f"a{attempt}"

        prompt_path = out_dir / f"prompt_{tag}.md"
        events_path = out_dir / f"events_{tag}.jsonl"
        stderr_path = out_dir / f"stderr_{tag}.log"
        report_path = out_dir / f"report_{tag}.md"
        _check_brief_conflicts(
            src_brief,
            [prompt_path, events_path, stderr_path, report_path, meta_path, out_dir / "thread_id.txt", out_dir / ".lock"],
        )
        _atomic_write_text(prompt_path, prompt_text)

        model = _resolve_model(args.model) or meta.get("model")
        effort = args.effort or meta.get("effort")

        cmd = _build_exec_cmd(
            codex_bin,
            sandbox=sandbox,
            cwd=(cwd if explicit_cwd else None),
            model=model,
            effort=effort,
            skip_git_repo_check=(git_status == "not_git"),
            report_path=report_path,
            subcommand="resume",
            thread_id=thread_id,
        )

        res = _execute_codex(
            cmd,
            cwd=cwd,
            prompt_text=prompt_text,
            events_path=events_path,
            stderr_path=stderr_path,
            report_path=report_path,
            timeout_sec=timeout_sec,
        )

        ok = bool(res["ok"])
        new_rounds = prev_rounds + (1 if ok else 0)
        confirmed_tid = res["thread_id"] or thread_id if ok else meta.get("thread_id")

        meta["attempts"] = attempt
        meta["rounds"] = new_rounds
        meta["last_attempted_thread_id"] = thread_id
        meta["last_attempted_cwd"] = str(cwd)
        meta["last_attempted_sandbox"] = sandbox
        meta["last_exit_code"] = res["exit_code"]
        meta["last_timed_out"] = res["timed_out"]
        meta["last_turn_completed"] = res["turn_completed"]
        meta["last_turn_failed"] = res["turn_failed"]
        meta["last_duration_sec"] = res["duration_sec"]
        meta["last_report_path"] = str(report_path)
        meta["last_report_source"] = res["report_source"]
        meta["last_events_path"] = str(events_path)
        meta["last_stderr_path"] = str(stderr_path)
        meta["last_bad_lines"] = res["bad_lines"]
        meta["last_usage"] = res["usage"]
        meta["last_diagnostics"] = res["diagnostics"]
        meta["last_errors"] = res["errors"]
        meta["resumable"] = bool(confirmed_tid or thread_id)

        if ok:
            assert confirmed_tid is not None
            meta["thread_id"] = confirmed_tid
            meta["sandbox"] = sandbox
            meta["model"] = model
            meta["effort"] = effort
            if explicit_cwd or "cwd" not in meta:
                meta["cwd"] = str(cwd)
                meta["git_status"] = git_status
                meta["is_git_repo"] = is_git
                meta["git_root"] = git_root
            _atomic_write_text(out_dir / "thread_id.txt", confirmed_tid + "\n")

        _atomic_write_json(meta_path, meta)

        _emit(
            {
                "ok": ok,
                "command": "resume",
                "attempt": attempt,
                "rounds": new_rounds,
                "cwd": str(cwd),
                "explicit_cwd": explicit_cwd,
                "sandbox": sandbox,
                "requested_thread_id": thread_id,
                "thread_id": confirmed_tid if ok else thread_id,
                "resumable": bool(confirmed_tid or thread_id),
                "model": model,
                "effort": effort,
                "exit_code": res["exit_code"],
                "timed_out": res["timed_out"],
                "turn_completed": res["turn_completed"],
                "turn_failed": res["turn_failed"],
                "duration_sec": res["duration_sec"],
                "report_path": str(report_path),
                "report_source": res["report_source"],
                "events_path": str(events_path),
                "stderr_path": str(stderr_path),
                "bad_lines": res["bad_lines"],
                "usage": res["usage"],
                "diagnostics": res["diagnostics"],
                "errors": res["errors"],
            }
        )
        return 0 if ok else (res["exit_code"] or 1)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="codex_run.py",
        description="Pure CLI adapter for local `codex exec` and `codex exec resume`.",
    )
    sub = parser.add_subparsers(dest="subcommand", required=True)

    p_check = sub.add_parser("check", help="Probe local codex CLI and workspace Git status.")
    p_check.add_argument("--cwd", default=".", help="Target working directory.")
    p_check.add_argument("--model", default=None, help="Optional model override preview.")
    p_check.set_defaults(func=cmd_check)

    p_run = sub.add_parser("run", help="Run `codex exec` in a fresh output directory with explicit sandbox.")
    p_run.add_argument("--cwd", default=".", help="Target working directory.")
    p_run.add_argument("--out-dir", required=True, help="Fresh session directory (pre-created brief.md allowed).")
    p_run.add_argument("--sandbox", required=True, choices=SANDBOX_CHOICES, help="Explicit Codex sandbox mode.")
    p_run.add_argument("--brief", default=None, help="Path to prompt/brief file.")
    p_run.add_argument("--prompt", default=None, help="Inline prompt text (alternative to --brief).")
    p_run.add_argument("--model", default=None, help="Optional model override (defaults to ~/.codex/config.toml).")
    p_run.add_argument("--effort", default=None, choices=EFFORT_CHOICES, help="Optional reasoning effort override.")
    p_run.add_argument("--worktree", action="store_true", help="Run in a new managed Git worktree.")
    p_run.add_argument("--timeout", type=int, default=DEFAULT_TIMEOUT_SEC, help="Timeout in seconds (0 = none).")
    p_run.set_defaults(func=cmd_run)

    p_resume = sub.add_parser("resume", help="Run `codex exec resume` on a persisted session with explicit sandbox.")
    p_resume.add_argument("--out-dir", required=True, help="Session directory (reads meta.json if present).")
    p_resume.add_argument("--sandbox", default=None, choices=SANDBOX_CHOICES, help="Explicit sandbox (defaults to meta.json; required if no meta.json).")
    p_resume.add_argument("--brief", default=None, help="Path to follow-up prompt file.")
    p_resume.add_argument("--prompt", default=None, help="Inline follow-up prompt text.")
    p_resume.add_argument("--thread-id", default=None, help="Explicit thread_id (works in a fresh --out-dir without meta.json).")
    p_resume.add_argument("--cwd", default=None, help="Explicit working directory override passed via -C (required if no meta.json).")
    p_resume.add_argument("--model", default=None, help="Optional model override.")
    p_resume.add_argument("--effort", default=None, choices=EFFORT_CHOICES, help="Optional reasoning effort override.")
    p_resume.add_argument("--timeout", type=int, default=DEFAULT_TIMEOUT_SEC, help="Timeout in seconds (0 = none).")
    p_resume.set_defaults(func=cmd_resume)

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    return int(args.func(args))


if __name__ == "__main__":
    raise SystemExit(main())
