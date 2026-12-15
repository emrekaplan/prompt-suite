"""Orchestration operations for install, upgrade, init, toggle, status, doctor, and uninstall."""

from __future__ import annotations

import contextlib
import functools
import os
import shutil
import subprocess
import sys
import threading
import time
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

from . import __version__, paths, registry, sandbox, slash, sources
from .launcher import localize

_LOCK_STALE_SECONDS = 3600
_lock_state = threading.local()


class OpsBusyError(RuntimeError):
    """Raised when another prompt-suite operation holds the ops lock."""


def _pid_alive(pid: int) -> bool:
    if sys.platform == "win32":  # os.kill(pid, 0) would terminate the process on Windows
        return True
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except OSError:
        return True
    return True


def _lock_is_stale(lock: Path) -> bool:
    try:
        raw = lock.read_text(encoding="utf-8").strip()
        age = time.time() - lock.stat().st_mtime
    except OSError:
        return True
    if age > _LOCK_STALE_SECONDS:
        return True
    try:
        return not _pid_alive(int(raw))
    except ValueError:
        return True


@contextlib.contextmanager
def ops_lock() -> Iterator[None]:
    """Serialize mutating operations through `<suite_home>/ops.lock` (reentrant per thread)."""
    depth = getattr(_lock_state, "depth", 0)
    if depth:
        _lock_state.depth = depth + 1
        try:
            yield
        finally:
            _lock_state.depth -= 1
        return
    lock = paths.suite_home() / "ops.lock"
    lock.parent.mkdir(parents=True, exist_ok=True)
    for _ in range(2):
        try:
            fd = os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        except FileExistsError:
            if _lock_is_stale(lock):
                lock.unlink(missing_ok=True)
                continue
            raise OpsBusyError(
                f"another prompt-suite operation is running (lock: {lock}); retry when it finishes"
            ) from None
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(str(os.getpid()))
        break
    else:
        raise OpsBusyError(f"could not acquire {lock}")
    _lock_state.depth = 1
    try:
        yield
    finally:
        _lock_state.depth = 0
        lock.unlink(missing_ok=True)


def _locked(fn: Callable[..., tuple[int, dict[str, Any]]]) -> Callable[..., tuple[int, dict[str, Any]]]:
    @functools.wraps(fn)
    def wrapper(*args: Any, **kwargs: Any) -> tuple[int, dict[str, Any]]:
        try:
            with ops_lock():
                return fn(*args, **kwargs)
        except OpsBusyError as exc:
            return (1, {"error": str(exc), "tools": {}})

    return wrapper


def _unsafe_reason(path: Path) -> str | None:
    """Return why `path` must not be deleted recursively, or None when it is contained."""
    home = paths.suite_home()
    try:
        resolved_home = home.resolve()
        if resolved_home == Path(resolved_home.anchor) or resolved_home in (
            Path.home().resolve(),
            *Path.home().resolve().parents,
        ):
            return f"refusing: suite home {home} is a root or home directory"
        if path.is_symlink():
            return f"refusing: {path} is a symlink"
        resolved = path.resolve()
    except (OSError, RuntimeError) as exc:
        return f"refusing: cannot resolve {path}: {exc}"
    if resolved == resolved_home or resolved_home not in resolved.parents:
        return f"refusing: {path} is outside {home}"
    return None


def _run_cmd(cmd: list[str], *, timeout: int = 120) -> dict[str, Any]:
    try:
        proc = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
        )
        return {
            "cmd": cmd,
            "returncode": proc.returncode,
            "stdout": proc.stdout.strip(),
            "stderr": proc.stderr.strip(),
        }
    except (OSError, subprocess.SubprocessError) as exc:
        return {
            "cmd": cmd,
            "returncode": 127,
            "stdout": "",
            "stderr": str(exc),
        }


def _claude_router_instructions() -> list[str]:
    staged = paths.router_claude_dir()
    return [
        "/plugin marketplace add lunaai-lab/prompt-suite",
        "/plugin install prompt-router@prompt-suite",
        f"claude --plugin-dir {staged}",
    ]


@_locked
def run_install(
    tools: list[str],
    *,
    from_arg: str | None = None,
    github: bool = False,
    github_version: str | None = None,
    installer: str = "auto",
    force: bool = False,
    dry_run: bool = False,
    repo: str | None = None,
    cwd: str | Path | None = None,
) -> tuple[int, dict[str, Any]]:
    """Install selected Python tools and/or stage Prompt Router bundles."""
    if not tools:
        return (0, {"source": None, "tools": {}, "warnings": ["no tools selected"]})
    try:
        source = sources.resolve_source(
            from_arg=from_arg,
            github_version=github_version,
            use_github=github,
            repo=repo,
            cwd=cwd,
        )
        py_mods = [m for m in tools if m in registry.PYTHON_TOOLS]
        chosen_installer = sources.detect_installer(installer) if py_mods else None
    except sources.SourceError as exc:
        return (1, {"error": str(exc), "tools": {}})

    rc = 0
    results: dict[str, Any] = {}

    for mod in tools:
        if mod == "router":
            stage_info = sources.stage_router(source, dry_run=dry_run)
            copilot_res: dict[str, Any] | None = None
            copilot_bin = shutil.which("copilot")
            if copilot_bin:
                target = (
                    str(paths.router_copilot_dir())
                    if source.kind == "bundle"
                    else f"{repo or sources.DEFAULT_REPO}:tools/router"
                )
                cmd = ["copilot", "plugin", "install", target]
                copilot_res = (
                    {"cmd": cmd, "dry_run": True} if dry_run else _run_cmd(cmd)
                )
            results["router"] = {
                "status": "planned" if dry_run else "staged",
                "staging": stage_info,
                "copilot": copilot_res,
                "claude_instructions": _claude_router_instructions(),
            }
            continue

        assert chosen_installer is not None
        pkg_target = source.wheels.get(mod)
        if pkg_target is None:
            rc = 1
            results[mod] = {
                "status": "error",
                "error": f"package for {mod!r} not found in {source.root}",
            }
            continue
        cmd = sources.build_install_cmd(chosen_installer, pkg_target, force=force)
        if dry_run:
            results[mod] = {"status": "planned", "cmd": cmd, "target": str(pkg_target)}
        else:
            proc = _run_cmd(cmd)
            ok = proc["returncode"] == 0
            if not ok:
                rc = 1
            results[mod] = {
                "status": "installed" if ok else "error",
                **proc,
                "target": str(pkg_target),
            }

    return (
        rc,
        {
            "dry_run": dry_run,
            "installer": chosen_installer,
            "source": {"kind": source.kind, "root": str(source.root), "version": source.version},
            "tools": results,
        },
    )


@_locked
def run_upgrade(
    tools: list[str],
    *,
    from_arg: str | None = None,
    github: bool = False,
    github_version: str | None = None,
    installer: str = "auto",
    apply: bool = False,
    dry_run: bool = False,
    repo: str | None = None,
    cwd: str | Path | None = None,
) -> tuple[int, dict[str, Any]]:
    """Force-reinstall selected tools and optionally refresh hooks and host sync."""
    rc, install_data = run_install(
        tools,
        from_arg=from_arg,
        github=github,
        github_version=github_version,
        installer=installer,
        force=True,
        dry_run=dry_run,
        repo=repo,
        cwd=cwd,
    )
    if "error" in install_data:
        return (rc, install_data)

    refreshed: dict[str, Any] = {}
    if apply and not dry_run:
        for mod in tools:
            if mod == "router":
                if shutil.which("copilot") and registry.inspect_router()["hosts"]["copilot_cli"]["detected"]:
                    refreshed["router"] = _run_cmd(["copilot", "plugin", "update", "prompt-router"])
                continue
            if install_data["tools"].get(mod, {}).get("status") != "installed":
                continue
            argv = registry.tool_argv(mod)
            cmd = [*argv, "sync", "--apply"] if mod == "library" else [*argv, "init", "--apply"]
            proc = _run_cmd(cmd)
            if proc["returncode"] != 0:
                rc = 1
            refreshed[mod] = proc
    elif not apply:
        install_data["next_steps"] = [
            "prompt-suite init --apply  # refresh Claude/Copilot hooks and synced templates"
        ]
    install_data["refreshed"] = refreshed
    return (rc, install_data)


@_locked
def run_init(
    tools: list[str],
    *,
    apply: bool = False,
    claude: bool = False,
    copilot: bool = False,
    target: str = "user",
    prune: bool = False,
) -> tuple[int, dict[str, Any]]:
    """Initialize hooks and template sync across tools (dry-run unless `--apply`)."""
    rc = 0
    results: dict[str, Any] = {}
    host_flags = (["--claude"] if claude else []) + (["--copilot"] if copilot else [])

    for mod in tools:
        if mod == "router":
            router_info = registry.inspect_router()
            results["router"] = {
                "status": "ready" if router_info["installed"] else "not_installed",
                "staged_claude": router_info["staged"]["claude"]["path"],
                "staged_copilot": router_info["staged"]["copilot"]["path"],
                "claude_instructions": _claude_router_instructions(),
                "copilot_instructions": [
                    "copilot plugin install lunaai-lab/prompt-suite:tools/router",
                    f"copilot --plugin-dir {router_info['staged']['copilot']['path']}",
                ],
            }
            continue

        cli = registry.TOOL_META[mod]["cli"]
        argv = registry.tool_argv(mod)
        if not registry.tool_installed(mod):
            rc = 1
            results[mod] = {
                "status": "missing",
                "error": localize(f"{cli} not installed; run `python -m prompt_suite install --only {mod}`"),
            }
            continue

        if mod == "library":
            cmd = [*argv, "sync", "--target", target]
            if apply:
                cmd.append("--apply")
            if prune:
                cmd.append("--prune")
            cmd.extend(host_flags)
        else:
            cmd = [*argv, "init"]
            if apply:
                cmd.append("--apply")
            cmd.extend(host_flags)

        proc = _run_cmd(cmd)
        if proc["returncode"] != 0:
            rc = 1
        results[mod] = {
            "status": "applied" if (apply and proc["returncode"] == 0) else (
                "dry_run" if (not apply and proc["returncode"] == 0) else "error"
            ),
            **proc,
        }

    next_steps = (
        [localize("python -m prompt_suite on"), localize("python -m prompt_suite doctor")]
        if apply
        else [localize("python -m prompt_suite init --apply")]
    )
    slash_paths: dict[str, str] | None = None
    if apply and any(m != "router" for m in tools):
        try:
            slash_paths = slash.install(slash.hosts_for(claude, copilot))
        except OSError as exc:
            rc = 1
            results["slash"] = {"status": "error", "error": f"/promptsuite: {exc}"}
    return (
        rc,
        {"apply": apply, "tools": results, "slash_command": slash_paths, "next_steps": next_steps},
    )


@_locked
def run_toggle(
    tools: list[str],
    *,
    enable: bool,
    guard: bool = False,
    guard_max_tokens: int | None = None,
) -> tuple[int, dict[str, Any]]:
    """Enable or disable telemetry recording and compact PreToolUse/guardrail hooks."""
    verb = "on" if enable else "off"
    rc = 0
    results: dict[str, Any] = {}

    for mod in tools:
        if mod == "router":
            results["router"] = {
                "status": "manual",
                "note": "Toggle per session in chat with `/prompt-router:strategy <id>` or `/prompt-router:off`.",
            }
            continue
        if mod == "library":
            results["library"] = {
                "status": "manual",
                "note": localize("Manage host files with `python -m prompt_library sync --apply` or `python -m prompt_library unsync`."),
            }
            continue

        cli = registry.TOOL_META[mod]["cli"]
        argv = registry.tool_argv(mod)
        if not registry.tool_installed(mod):
            rc = 1
            results[mod] = {
                "status": "missing",
                "error": localize(f"{cli} not installed; run `python -m prompt_suite install --only {mod}`"),
            }
            continue

        proc = _run_cmd([*argv, verb])
        ok = proc["returncode"] == 0
        if not ok:
            rc = 1
        entry: dict[str, Any] = {"status": verb if ok else "error", **proc}
        if mod == "compact" and guard:
            guard_cmd = [*argv, "guard", verb]
            if enable and guard_max_tokens is not None:
                guard_cmd.extend(["--max-tokens", str(guard_max_tokens)])
            g_proc = _run_cmd(guard_cmd)
            if g_proc["returncode"] != 0:
                rc = 1
            entry["guard"] = g_proc
        results[mod] = entry

    return (rc, {"state": verb, "tools": results})


def run_status(
    tools: list[str], *, cwd: str | Path | None = None
) -> tuple[int, dict[str, Any]]:
    """Collect read-only status across selected tools."""
    inspected = registry.inspect_all(tools, cwd=cwd)
    return (
        0,
        {
            "suite_version": __version__,
            "suite_home": str(paths.suite_home()),
            "tools": inspected,
        },
    )


def run_doctor(
    tools: list[str], *, strict: bool = False, cwd: str | Path | None = None
) -> tuple[int, dict[str, Any]]:
    """Run health checks across selected tools, environment tools, and version alignment."""
    inspected = registry.inspect_all(tools, cwd=cwd)
    py_ok = sys.version_info >= (3, 13)
    env: dict[str, Any] = {
        "python": {
            "version": f"{sys.version_info.major}.{sys.version_info.minor}.{sys.version_info.micro}",
            "ok": py_ok,
        },
        "uv": shutil.which("uv") is not None,
        "claude": shutil.which("claude") is not None,
        "copilot": shutil.which("copilot") is not None,
    }
    rc = 0 if py_ok else 1
    checks: dict[str, Any] = {}
    warnings: list[str] = []
    sandbox_info = sandbox.sandbox_report()
    env["copilot_sandbox"] = sandbox_info
    if sys.platform == "win32":  # the sandbox startup failure is Windows-specific
        warnings.extend(sandbox_info["warnings"])

    for mod in tools:
        info = inspected[mod]
        issues = list(info.get("issues", []))
        if issues:
            rc = 1
        if mod == "router":
            ok = bool(info["installed"]) if strict else not issues
            if not info["installed"]:
                msg = "prompt-router is neither staged nor detected in Claude/Copilot"
                if strict:
                    issues.append(msg)
                    rc = 1
                else:
                    warnings.append(msg)
            elif info["version"] and info["version"] != __version__:
                warnings.append(
                    f"router version ({info['version']}) differs from prompt-suite ({__version__})"
                )
            checks["router"] = {
                "ok": ok,
                "installed": info["installed"],
                "version": info["version"],
                "issues": issues,
            }
            continue

        cli = registry.TOOL_META[mod]["cli"]
        if not info["installed"]:
            if strict:
                rc = 1
                issues.append(f"{cli} not installed")
            else:
                warnings.append(f"{cli} not installed")
            checks[mod] = {
                "ok": not strict,
                "installed": False,
                "version": None,
                "issues": issues,
            }
            continue

        proc = _run_cmd([*registry.tool_argv(mod), "doctor"])
        mod_ok = proc["returncode"] == 0 and not issues
        if not mod_ok:
            rc = 1
        if info["version"] and info["version"] != __version__:
            warnings.append(
                f"{mod} version ({info['version']}) differs from prompt-suite ({__version__})"
            )
        checks[mod] = {
            "ok": mod_ok,
            "installed": True,
            "version": info["version"],
            "issues": issues,
            "doctor": proc,
        }

    return (
        rc,
        {
            "ok": rc == 0,
            "strict": strict,
            "suite_version": __version__,
            "environment": env,
            "warnings": warnings,
            "tools": checks,
        },
    )


@_locked
def run_uninstall(
    tools: list[str],
    *,
    claude: bool = False,
    copilot: bool = False,
    purge: bool = False,
    yes: bool = False,
    keep_packages: bool = False,
    installer: str = "auto",
    confirm_fn: Callable[[str], str] | None = None,
) -> tuple[int, dict[str, Any]]:
    """Safely remove hooks/sync/staged router first, then optionally uninstall packages and purge data."""
    purge_confirmed = False
    purge_aborted = False
    if purge:
        blocked = _unsafe_reason(paths.cache_dir())
        if blocked and blocked.startswith("refusing: suite home"):
            return (
                1,
                {
                    "purge_requested": True,
                    "purge_confirmed": False,
                    "purge_aborted": False,
                    "suite_purged": False,
                    "error": blocked,
                    "tools": {},
                },
            )
        if yes:
            purge_confirmed = True
        else:
            prompt = f"Permanently delete local data for {', '.join(tools)}? Type DELETE to confirm: "
            if confirm_fn is not None:
                reply = confirm_fn(prompt)
            elif sys.stdin.isatty():
                try:
                    reply = input(prompt)
                except EOFError:
                    reply = ""
            else:
                reply = ""
            if reply.strip() == "DELETE":
                purge_confirmed = True
            else:
                purge_aborted = True

    rc = 0
    host_flags = (["--claude"] if claude else []) + (["--copilot"] if copilot else [])
    results: dict[str, Any] = {}

    for mod in tools:
        if mod == "router":
            stage_dir = paths.router_stage_dir()
            removed_stage = False
            if stage_dir.exists() or stage_dir.is_symlink():
                reason = _unsafe_reason(stage_dir)
                if reason:
                    rc = 1
                    results["router"] = {"removed_stage": False, "error": reason}
                    continue
                shutil.rmtree(stage_dir)
                removed_stage = True
            copilot_un: dict[str, Any] | None = None
            if shutil.which("copilot") and registry.inspect_router()["hosts"]["copilot_cli"]["detected"]:
                copilot_un = _run_cmd(["copilot", "plugin", "uninstall", "prompt-router"])
            results["router"] = {
                "removed_stage": removed_stage,
                "copilot": copilot_un,
                "claude_instructions": ["/plugin uninstall prompt-router@prompt-suite"],
            }
            continue

        installed = registry.tool_installed(mod)
        hook_proc: dict[str, Any] | None = None
        if installed:
            cmd = [*registry.tool_argv(mod), "uninstall", *host_flags]
            if purge_confirmed:
                cmd.extend(["--purge", "--yes"])
            hook_proc = _run_cmd(cmd)
            if hook_proc["returncode"] != 0:
                rc = 1

        pkg_proc: dict[str, Any] | None = None
        if installed and not keep_packages:
            try:
                chosen = sources.detect_installer(installer)
            except sources.SourceError as exc:
                rc = 1
                pkg_proc = {"cmd": [], "returncode": 1, "stdout": "", "stderr": str(exc)}
            else:
                pkg_name = registry.TOOL_META[mod]["package"]
                pkg_proc = _run_cmd(sources.build_uninstall_cmd(chosen, pkg_name))
                if pkg_proc["returncode"] != 0:
                    rc = 1

        results[mod] = {
            "installed": installed,
            "hooks": hook_proc,
            "package": pkg_proc,
        }

    slash_removed = slash.remove(slash.hosts_for(claude, copilot))

    suite_purged = False
    if purge_confirmed:
        extra = paths.cache_dir()
        if extra.is_symlink():
            extra.unlink(missing_ok=True)
        elif extra.is_dir():
            shutil.rmtree(extra, ignore_errors=True)
        elif extra.exists():
            extra.unlink(missing_ok=True)
        home = paths.suite_home()
        # Our own ops.lock would otherwise keep the directory non-empty until the wrapper releases it.
        (home / "ops.lock").unlink(missing_ok=True)
        if home.is_dir():
            try:
                home.rmdir()
            except OSError:
                pass
        suite_purged = True

    return (
        rc,
        {
            "purge_requested": purge,
            "purge_confirmed": purge_confirmed,
            "purge_aborted": purge_aborted,
            "suite_purged": suite_purged,
            "tools": results,
            "slash_command_removed": slash_removed,
            "final_step": localize("python -m pip uninstall prompt-suite  # or: uv pip uninstall prompt-suite"),
        },
    )
