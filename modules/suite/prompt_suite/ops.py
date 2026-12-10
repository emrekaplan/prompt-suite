"""Orchestration operations for install, upgrade, init, toggle, status, doctor, and uninstall."""

from __future__ import annotations

import shutil
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any

from . import __version__, paths, registry, sources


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
        "/plugin marketplace add emrekaplan/prompt-suite",
        "/plugin install prompt-router@prompt-suite",
        f"claude --plugin-dir {staged}",
    ]


def run_install(
    modules: list[str],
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
    """Install selected Python modules and/or stage Prompt Router bundles."""
    if not modules:
        return (0, {"source": None, "modules": {}, "warnings": ["no modules selected"]})
    try:
        source = sources.resolve_source(
            from_arg=from_arg,
            github_version=github_version,
            use_github=github,
            repo=repo,
            cwd=cwd,
        )
        py_mods = [m for m in modules if m in registry.PYTHON_MODULES]
        chosen_installer = sources.detect_installer(installer) if py_mods else None
    except sources.SourceError as exc:
        return (1, {"error": str(exc), "modules": {}})

    rc = 0
    results: dict[str, Any] = {}

    for mod in modules:
        if mod == "router":
            stage_info = sources.stage_router(source, dry_run=dry_run)
            copilot_res: dict[str, Any] | None = None
            copilot_bin = shutil.which("copilot")
            if copilot_bin:
                target = (
                    str(paths.router_copilot_dir())
                    if source.kind == "bundle"
                    else f"{repo or sources.DEFAULT_REPO}:modules/router"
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
            "modules": results,
        },
    )


def run_upgrade(
    modules: list[str],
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
    """Force-reinstall selected modules and optionally refresh hooks and host sync."""
    rc, install_data = run_install(
        modules,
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
        for mod in modules:
            if mod == "router":
                if shutil.which("copilot") and registry.inspect_router()["hosts"]["copilot_cli"]["detected"]:
                    refreshed["router"] = _run_cmd(["copilot", "plugin", "update", "prompt-router"])
                continue
            if install_data["modules"].get(mod, {}).get("status") != "installed":
                continue
            cli = registry.MODULE_META[mod]["cli"]
            cmd = [cli, "sync", "--apply"] if mod == "library" else [cli, "init", "--apply"]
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


def run_init(
    modules: list[str],
    *,
    apply: bool = False,
    claude: bool = False,
    copilot: bool = False,
    target: str = "user",
    prune: bool = False,
) -> tuple[int, dict[str, Any]]:
    """Initialize hooks and template sync across modules (dry-run unless `--apply`)."""
    rc = 0
    results: dict[str, Any] = {}
    host_flags = (["--claude"] if claude else []) + (["--copilot"] if copilot else [])

    for mod in modules:
        if mod == "router":
            router_info = registry.inspect_router()
            results["router"] = {
                "status": "ready" if router_info["installed"] else "not_installed",
                "staged_claude": router_info["staged"]["claude"]["path"],
                "staged_copilot": router_info["staged"]["copilot"]["path"],
                "claude_instructions": _claude_router_instructions(),
                "copilot_instructions": [
                    "copilot plugin install emrekaplan/prompt-suite:modules/router",
                    f"copilot --plugin-dir {router_info['staged']['copilot']['path']}",
                ],
            }
            continue

        cli = registry.MODULE_META[mod]["cli"]
        if not shutil.which(cli):
            rc = 1
            results[mod] = {
                "status": "missing",
                "error": f"{cli} not installed; run `prompt-suite install --only {mod}`",
            }
            continue

        if mod == "library":
            cmd = [cli, "sync", "--target", target]
            if apply:
                cmd.append("--apply")
            if prune:
                cmd.append("--prune")
            cmd.extend(host_flags)
        else:
            cmd = [cli, "init"]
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
        ["prompt-suite on", "prompt-suite doctor"]
        if apply
        else ["prompt-suite init --apply"]
    )
    return (rc, {"apply": apply, "modules": results, "next_steps": next_steps})


def run_toggle(
    modules: list[str],
    *,
    enable: bool,
    guard: bool = False,
    guard_max_tokens: int | None = None,
) -> tuple[int, dict[str, Any]]:
    """Enable or disable telemetry recording and compact PreToolUse/guardrail hooks."""
    verb = "on" if enable else "off"
    rc = 0
    results: dict[str, Any] = {}

    for mod in modules:
        if mod == "router":
            results["router"] = {
                "status": "manual",
                "note": "Toggle per session in chat with `/prompt-router:strategy <id>` or `/prompt-router:off`.",
            }
            continue
        if mod == "library":
            results["library"] = {
                "status": "manual",
                "note": "Manage host files with `prompt-library sync --apply` or `prompt-library unsync`.",
            }
            continue

        cli = registry.MODULE_META[mod]["cli"]
        if not shutil.which(cli):
            rc = 1
            results[mod] = {
                "status": "missing",
                "error": f"{cli} not installed; run `prompt-suite install --only {mod}`",
            }
            continue

        proc = _run_cmd([cli, verb])
        ok = proc["returncode"] == 0
        if not ok:
            rc = 1
        entry: dict[str, Any] = {"status": verb if ok else "error", **proc}
        if mod == "compact" and guard:
            guard_cmd = [cli, "guard", verb]
            if enable and guard_max_tokens is not None:
                guard_cmd.extend(["--max-tokens", str(guard_max_tokens)])
            g_proc = _run_cmd(guard_cmd)
            if g_proc["returncode"] != 0:
                rc = 1
            entry["guard"] = g_proc
        results[mod] = entry

    return (rc, {"state": verb, "modules": results})


def run_status(
    modules: list[str], *, cwd: str | Path | None = None
) -> tuple[int, dict[str, Any]]:
    """Collect read-only status across selected modules."""
    inspected = registry.inspect_all(modules, cwd=cwd)
    dash = paths.dashboard_path()
    return (
        0,
        {
            "suite_version": __version__,
            "suite_home": str(paths.suite_home()),
            "dashboard": {"path": str(dash), "exists": dash.exists()},
            "modules": inspected,
        },
    )


def run_doctor(
    modules: list[str], *, strict: bool = False, cwd: str | Path | None = None
) -> tuple[int, dict[str, Any]]:
    """Run health checks across selected modules, environment tools, and version alignment."""
    inspected = registry.inspect_all(modules, cwd=cwd)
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

    for mod in modules:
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

        cli = registry.MODULE_META[mod]["cli"]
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

        proc = _run_cmd([cli, "doctor"])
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
            "modules": checks,
        },
    )


def run_uninstall(
    modules: list[str],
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
        if yes:
            purge_confirmed = True
        else:
            prompt = f"Permanently delete local data for {', '.join(modules)}? Type DELETE to confirm: "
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

    for mod in modules:
        if mod == "router":
            stage_dir = paths.router_stage_dir()
            removed_stage = False
            if stage_dir.exists():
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

        cli = registry.MODULE_META[mod]["cli"]
        installed = shutil.which(cli) is not None
        hook_proc: dict[str, Any] | None = None
        if installed:
            cmd = [cli, "uninstall", *host_flags]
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
                pkg_name = registry.MODULE_META[mod]["package"]
                pkg_proc = _run_cmd(sources.build_uninstall_cmd(chosen, pkg_name))
                if pkg_proc["returncode"] != 0:
                    rc = 1

        results[mod] = {
            "installed": installed,
            "hooks": hook_proc,
            "package": pkg_proc,
        }

    suite_purged = False
    if purge_confirmed:
        for extra in (paths.cache_dir(), paths.dashboard_path()):
            if extra.is_dir():
                shutil.rmtree(extra, ignore_errors=True)
            elif extra.exists():
                extra.unlink(missing_ok=True)
        home = paths.suite_home()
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
            "modules": results,
            "final_step": "uv tool uninstall prompt-suite  # or: pip uninstall prompt-suite",
        },
    )
