#!/usr/bin/env python3
"""Install or uninstall every PromptSuite Python tool, one after another.

    python scripts/install.py                 asks: install, upgrade all, uninstall all, or quit; then yes/no
    python scripts/install.py --yes           install everything without asking
    python scripts/install.py --upgrade --yes      reinstall every tool from the new release and refresh hooks
    python scripts/install.py --uninstall --yes    remove every tool, its hooks, the /promptsuite skill and settings entries
    python scripts/install.py --yes --hosts claude   hooks for Claude Code only (copilot, both, none)
    python scripts/install.py --yes --enable-all     install, then turn every tool on (--disable-all: leave them off)
    python scripts/install.py --only shield,compact --dry-run

Why this exists: no console-script `.exe` launchers, no uv requirement, no `sha256sum`.
Tools install into the interpreter that runs this script (`uv pip install --python <it>` when
uv is on PATH, else `<it> -m pip install`). Hooks and `/promptsuite` then call
`<that python> -m prompt_<tool>`, which managed Windows clients and the Copilot CLI sandbox accept.

Stdlib only; Python 3.13+. Sources, first match wins:
  --source DIR   a directory of tools/<name> folders (a checkout) or of prompt_*.whl files (a release bundle)
  next to this script: ../tools (a checkout) or the bundle folder this script ships in
Verify a downloaded archive without sha256sum:
    python scripts/install.py --verify prompt-suite-X.Y.Z.zip [--checksums SHA256SUMS]
"""

from __future__ import annotations

import argparse
import hashlib
import importlib.util
import os
import re
import shutil
import subprocess
import sys
from collections.abc import Callable, Mapping
from pathlib import Path

MIN_PYTHON = (3, 13)
# Install order: tools first, the suite CLI last (it registers hooks for the others).
TOOLS = ("telemetry", "compact", "library", "shield", "estimate", "suite")
PACKAGE = "prompt-{}"
MODULE = "prompt_{}"
ROUTER_NOTE = (
    "Prompt Router is a plugin, not a Python package. Claude Code: /plugin marketplace add lunaai-lab/prompt-suite, "
    "then /plugin install prompt-router@prompt-suite. Copilot CLI: copilot plugin install lunaai-lab/prompt-suite:tools/router"
)


TOGGLE_TOOLS = ("telemetry", "compact", "shield", "estimate")  # tools `prompt_suite on/off` switches (router, library are manual)


def py_cmd(*args: str) -> str:
    """`<abs python> -m <args>` for hints, quoted when the path has spaces (PowerShell `&` form on Windows)."""
    exe = os.path.abspath(sys.executable) if sys.executable else "python"
    if os.name == "nt":
        head = "& '" + exe.replace("'", "''") + "'" if re.search(r"[\s'&()]", exe) else exe
        return " ".join([head, "-m", *args])
    import shlex

    return shlex.join([exe, "-m", *args])


class InstallError(Exception):
    """A problem the user can fix; printed without a traceback."""


# ---- sources ------------------------------------------------------------------------------------


def find_source(explicit: str | None, here: Path | None = None) -> Path:
    """The directory holding tools/<name> folders or prompt_*.whl files."""
    here = here or Path(__file__).resolve().parent
    candidates = [Path(explicit)] if explicit else [here.parent / "tools", here, here.parent]
    for cand in candidates:
        if cand.is_dir() and (_has_tool_dirs(cand) or any(cand.glob("prompt_*.whl"))):
            return cand
    where = explicit or f"{here.parent / 'tools'} or {here}"
    raise InstallError(f"no PromptSuite tools found in {where}; pass --source DIR (a checkout or an unzipped release bundle)")


def _has_tool_dirs(root: Path) -> bool:
    return any((root / t / "pyproject.toml").is_file() for t in TOOLS)


def target_for(source: Path, tool: str) -> Path | None:
    """The folder or wheel to install for `tool`, or None if the source has none."""
    folder = source / tool
    if (folder / "pyproject.toml").is_file():
        return folder
    wheels = sorted(source.glob(f"{MODULE.format(tool)}-*.whl"))
    return wheels[-1] if wheels else None


# ---- verification (hashlib; no sha256sum) -------------------------------------------------------


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def expected_hash(checksums: Path, filename: str) -> str | None:
    """Look up `filename` in a `sha256sum`-style file: `<hex>  <name>` or `<hex> *<name>`."""
    try:
        text = checksums.read_text(encoding="utf-8")
    except OSError as exc:
        raise InstallError(f"cannot read {checksums}: {exc}") from None
    for line in text.splitlines():
        m = re.match(r"^([0-9a-fA-F]{64})\s+\*?(.+?)\s*$", line)
        if m and os.path.basename(m.group(2)) == filename:
            return m.group(1).lower()
    return None


def verify(archive: Path, checksums: Path | None = None) -> bool:
    checksums = checksums or archive.with_name("SHA256SUMS")
    want = expected_hash(checksums, archive.name)
    if want is None:
        raise InstallError(f"{archive.name} is not listed in {checksums}")
    got = sha256_file(archive)
    ok = got == want
    print(f"{'OK' if ok else 'MISMATCH'}: {archive.name} sha256 {got}" + ("" if ok else f" (expected {want})"))
    return ok


# ---- installer commands -------------------------------------------------------------------------


def choose_installer(choice: str = "auto") -> str:
    if choice == "uv":
        if not shutil.which("uv"):
            raise InstallError("`uv` not found on PATH; use --installer pip")
        return "uv"
    if choice == "pip":
        return "pip"
    return "uv" if shutil.which("uv") else "pip"


def in_virtualenv() -> bool:
    return sys.prefix != getattr(sys, "base_prefix", sys.prefix)


def install_cmd(
    installer: str, target: Path, *, python: str | None = None, force: bool = False, no_build_isolation: bool = False
) -> list[str]:
    py = python or sys.executable
    if installer == "uv":
        return [
            "uv", "pip", "install", "--python", py,
            *(["--reinstall"] if force else []),
            *(["--no-build-isolation"] if no_build_isolation else []),
            str(target),
        ]
    cmd = [py, "-m", "pip", "install"]
    if no_build_isolation:
        cmd.append("--no-build-isolation")
    if not in_virtualenv():
        cmd.append("--user")
    if force:
        cmd.append("--force-reinstall")
    return [*cmd, str(target)]


def uninstall_cmd(installer: str, package: str, *, python: str | None = None) -> list[str]:
    py = python or sys.executable
    if installer == "uv":
        return ["uv", "pip", "uninstall", "--python", py, package]
    return [py, "-m", "pip", "uninstall", "-y", package]


def is_installed(tool: str) -> bool:
    try:
        return importlib.util.find_spec(MODULE.format(tool)) is not None
    except (ImportError, ValueError):
        return False


Runner = Callable[[list[str]], "subprocess.CompletedProcess[str]"]


def run(cmd: list[str]) -> subprocess.CompletedProcess[str]:
    try:
        return subprocess.run(cmd, capture_output=True, text=True, check=False)
    except OSError as exc:
        return subprocess.CompletedProcess(cmd, 127, "", str(exc))


def _hint(stderr: str) -> str:
    if "externally-managed-environment" in stderr or "externally managed" in stderr:
        return "  hint: this Python is managed by your OS. Create a venv (python -m venv .venv), activate it, run this script again."
    if "No module named pip" in stderr:
        return "  hint: this Python has no pip. Run `python -m ensurepip --user`, or use uv (https://docs.astral.sh/uv/)."
    return ""


# ---- actions ------------------------------------------------------------------------------------


def do_install(
    tools: list[str], source: Path, installer: str, *, force: bool, dry_run: bool, runner: Runner | None = None, out=print, no_build_isolation: bool = False
) -> dict[str, str]:
    runner = runner or run
    results: dict[str, str] = {}
    for n, tool in enumerate(tools, 1):
        target = target_for(source, tool)
        label = f"[{n}/{len(tools)}] {PACKAGE.format(tool)}"
        if target is None:
            out(f"{label}: not found in {source}")
            results[tool] = "missing"
            continue
        cmd = install_cmd(installer, target, force=force, no_build_isolation=no_build_isolation)
        if target.is_dir() and not no_build_isolation and n == 1:
            out(
                "note: installing from source folders; pip downloads the build backend (setuptools) from PyPI. "
                "Use the release wheels, or pre-install setuptools and pass --no-build-isolation, to stay offline."
            )
        if dry_run:
            out(f"{label}: would run {' '.join(cmd)}")
            results[tool] = "planned"
            continue
        out(f"{label}: installing from {target} ...")
        proc = runner(cmd)
        if proc.returncode == 0:
            out(f"{label}: installed")
            results[tool] = "installed"
        else:
            out(f"{label}: FAILED (exit {proc.returncode})")
            for line in (proc.stderr or proc.stdout).strip().splitlines()[-6:]:
                out(f"    {line}")
            hint = _hint(proc.stderr or "")
            if hint:
                out(hint)
            results[tool] = "failed"
    return results


def do_uninstall(
    tools: list[str], installer: str, *, dry_run: bool, hosts: list[str] | None = None, remove_packages: bool = True,
    runner: Runner | None = None, installed: Callable[[str], bool] | None = None, out=print,
) -> dict[str, str]:
    """Remove hooks for the chosen hosts (`python -m prompt_<tool> uninstall [--host]`), then the package. Reverse order."""
    runner = runner or run
    installed = installed or is_installed
    hosts = list(HOSTS) if hosts is None else hosts
    results: dict[str, str] = {}
    ordered = list(reversed(tools))
    for n, tool in enumerate(ordered, 1):
        label = f"[{n}/{len(ordered)}] {PACKAGE.format(tool)}"
        if not installed(tool):
            out(f"{label}: not installed")
            results[tool] = "absent"
            continue
        steps: list[list[str]] = []
        if hosts:
            base = [sys.executable, "-m", MODULE.format(tool), "uninstall", *host_flags(hosts)]
            steps.append(base + (["--keep-packages"] if tool == "suite" else []))
        if remove_packages:
            steps.append(uninstall_cmd(installer, PACKAGE.format(tool)))
        if dry_run:
            for cmd in steps:
                out(f"{label}: would run {' '.join(cmd)}")
            results[tool] = "planned"
            continue
        ok = True
        for cmd in steps:
            proc = runner(cmd)
            if proc.returncode == 0:
                continue
            is_package_step = remove_packages and cmd is steps[-1]
            out(f"{label}: {'package removal' if is_package_step else 'hook removal'} FAILED (exit {proc.returncode})")
            for line in (proc.stderr or proc.stdout).strip().splitlines()[-4:]:
                out(f"    {line}")
            ok = ok and not is_package_step
        done = "removed" if remove_packages else "hooks removed (package kept)"
        out(f"{label}: {done if ok else 'NOT removed'}")
        results[tool] = ("removed" if remove_packages else "hooks-removed") if ok else "failed"
    return results


HOSTS = ("claude", "copilot")
HOST_NAMES = {"claude": "Claude Code", "copilot": "Copilot CLI"}
_OURS_RE = re.compile(r"prompt[-_](?:shield|compact|estimate|telemetry)")


def parse_hosts(value: str | None) -> list[str] | None:
    """`--hosts` value to a host list: claude, copilot, both, none; comma separated. None when unset."""
    if value is None:
        return None
    wanted: list[str] = []
    for part in (v.strip().lower() for v in value.split(",") if v.strip()):
        if part in ("both", "all"):
            wanted += list(HOSTS)
        elif part in HOSTS:
            wanted.append(part)
        elif part != "none":
            raise InstallError(f"unknown host {part!r}; choose from claude, copilot, both, none")
    return [h for h in HOSTS if h in wanted]


def detect_hosts(environ: Mapping[str, str] | None = None) -> list[str]:
    """Hosts that already have our hooks, so an upgrade keeps the earlier choice."""
    env = os.environ if environ is None else environ
    found: list[str] = []
    claude_dir = Path(env.get("CLAUDE_CONFIG_DIR") or Path.home() / ".claude")
    try:
        if _OURS_RE.search((claude_dir / "settings.json").read_text(encoding="utf-8")):
            found.append("claude")
    except OSError:
        pass
    copilot_dir = Path(env.get("COPILOT_HOME") or Path.home() / ".copilot") / "hooks"
    if copilot_dir.is_dir() and any(copilot_dir.glob("prompt_*.json")):
        found.append("copilot")
    return found


def host_flags(hosts: list[str]) -> list[str]:
    """Flags for a tool's own `init`/`uninstall`: one host -> `--<host>`; both (or none) -> no flag."""
    return [f"--{hosts[0]}"] if len(hosts) == 1 else []


def register_hooks(
    *, dry_run: bool, hosts: list[str] | None = None, runner: Runner | None = None, out=print
) -> int:
    runner = runner or run
    hosts = list(HOSTS) if hosts is None else hosts
    cmd = [sys.executable, "-m", "prompt_suite", "init", "--apply"]
    cmd += host_flags(hosts)  # one host only: the other is left untouched
    names = " and ".join(HOST_NAMES[h] for h in hosts)
    if dry_run:
        out(f"would run {' '.join(cmd)}")
        return 0
    out(f"Registering hooks and /promptsuite for {names} ...")
    proc = runner(cmd)
    for line in (proc.stdout or "").strip().splitlines():
        out(f"  {line}")
    if proc.returncode != 0:
        out(f"hook registration FAILED (exit {proc.returncode}): {(proc.stderr or '').strip()[-300:]}")
    return proc.returncode


def toggle_all(
    enable: bool, tools: list[str], *, dry_run: bool, runner: Runner | None = None, out=print
) -> int:
    """Turn every installed tool on or off with `<python> -m prompt_suite on|off --only ...`.

    On/off is a per-tool switch, not per host: it applies to whichever hosts have hooks registered."""
    verb = "on" if enable else "off"
    names = [t for t in tools if t in TOGGLE_TOOLS]
    if not names:
        return 0
    cmd = [sys.executable, "-m", "prompt_suite", verb, "--only", ",".join(names)]
    if dry_run:
        out(f"would run {' '.join(cmd)}")
        return 0
    out(f"Turning {', '.join(names)} {verb} ...")
    proc = (runner or run)(cmd)
    for line in (proc.stdout or "").strip().splitlines():
        out(f"  {line}")
    if proc.returncode != 0:
        out(f"turning tools {verb} FAILED (exit {proc.returncode}): {(proc.stderr or '').strip()[-300:]}")
    return proc.returncode


def choose_hosts(
    mode: str,
    args_hosts: list[str] | None,
    hooks_flag: bool | None,
    *,
    assume_yes: bool,
    input_fn: Callable[[str], str] = input,
    detected: list[str] | None = None,
) -> list[str]:
    """Hosts to act on. Flags win. Otherwise ask per host: install defaults to yes, upgrade defaults to
    what is already registered, uninstall only asks about hosts that have our hooks."""
    if args_hosts is not None:
        return args_hosts
    if hooks_flag is not None:
        return list(HOSTS) if hooks_flag else []
    have = detect_hosts() if detected is None else detected
    candidates = (have or list(HOSTS)) if mode == "uninstall" else list(HOSTS)  # uninstall cleans both if none found
    if assume_yes:  # no questions: upgrade keeps what is registered, install registers both, uninstall removes what exists
        return list(have) if mode == "upgrade" and have else list(candidates)
    chosen = []
    for host in candidates:
        default = True if mode != "upgrade" or not have else host in have
        verb = "Remove hooks and /promptsuite from" if mode == "uninstall" else "Register hooks and /promptsuite for"
        if ask_yes_no(f"{verb} {HOST_NAMES[host]}?", default=default, input_fn=input_fn):
            chosen.append(host)
    return chosen


# ---- prompts ------------------------------------------------------------------------------------


def ask_yes_no(question: str, *, default: bool = False, input_fn: Callable[[str], str] = input) -> bool:
    suffix = " [Y/n] " if default else " [y/N] "
    while True:
        try:
            reply = input_fn(question + suffix).strip().lower()
        except EOFError:
            return default
        if not reply:
            return default
        if reply in ("y", "yes"):
            return True
        if reply in ("n", "no"):
            return False
        print("Please answer y or n.")


def ask_mode(input_fn: Callable[[str], str] = input) -> str:
    """'install', 'upgrade', 'uninstall' or 'quit'."""
    while True:
        try:
            reply = input_fn("Install (i), upgrade all (g), uninstall all (u), or quit (q)? ").strip().lower()
        except EOFError:
            return "quit"
        for word, mode in (("i", "install"), ("g", "upgrade"), ("u", "uninstall"), ("q", "quit")):
            if reply in (word, mode):
                return mode
        print("Please answer i, g, u or q.")


# ---- main ---------------------------------------------------------------------------------------


def parse_tools(only: str | None) -> list[str]:
    if not only:
        return list(TOOLS)
    wanted = [t.strip().removeprefix("prompt-") for t in only.split(",") if t.strip()]
    bad = [t for t in wanted if t not in TOOLS]
    if bad:
        raise InstallError(f"unknown tool(s): {', '.join(bad)}; choose from {', '.join(TOOLS)}")
    return [t for t in TOOLS if t in wanted]


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="install.py", description="Install or uninstall PromptSuite tools (no exe, no uv required).")
    mode = p.add_mutually_exclusive_group()
    mode.add_argument("--install", action="store_true", help="install without choosing from the menu")
    mode.add_argument("--upgrade", action="store_true", help="upgrade every tool (reinstall from --source) and refresh hooks")
    mode.add_argument("--uninstall", action="store_true", help="uninstall without choosing from the menu")
    p.add_argument("-y", "--yes", action="store_true", help="do not ask for confirmation (default mode: install)")
    p.add_argument("--only", help="comma-separated tools (telemetry,compact,library,shield,estimate,suite)")
    p.add_argument("--source", help="folder with tools/<name> directories or prompt_*.whl files")
    p.add_argument("--installer", choices=("auto", "uv", "pip"), default="auto")
    p.add_argument("--force", action="store_true", help="reinstall even if already installed")
    p.add_argument(
        "--no-build-isolation", action="store_true",
        help="source installs: build with the setuptools already installed instead of downloading it from PyPI",
    )
    p.add_argument("--hosts", metavar="LIST", help="hosts to act on: claude, copilot, both or none (comma separated); skips the questions")
    toggle = p.add_mutually_exclusive_group()
    toggle.add_argument("--enable-all", action="store_true", help="after install or upgrade, turn every installed tool on (telemetry, compact, shield, estimate)")
    toggle.add_argument("--disable-all", action="store_true", help="after install or upgrade, turn every installed tool off")
    p.add_argument("--keep-packages", action="store_true", help="uninstall: remove hooks but keep the Python packages")
    p.add_argument("--hooks", dest="hooks", action="store_true", default=None, help="same as --hosts both")
    p.add_argument("--no-hooks", dest="hooks", action="store_false", help="same as --hosts none")
    p.add_argument("--dry-run", action="store_true", help="print the commands without running them")
    p.add_argument("--verify", metavar="ARCHIVE", help="check an archive's SHA-256 against SHA256SUMS (hashlib) and exit")
    p.add_argument("--checksums", metavar="FILE", help="checksum file for --verify (default: SHA256SUMS next to the archive)")
    return p


def main(argv: list[str] | None = None, *, input_fn: Callable[[str], str] = input) -> int:
    args = build_parser().parse_args(argv)
    try:
        if sys.version_info < MIN_PYTHON:
            raise InstallError(f"Python {MIN_PYTHON[0]}.{MIN_PYTHON[1]}+ required (this is {sys.version.split()[0]})")
        if args.verify:
            return 0 if verify(Path(args.verify), Path(args.checksums) if args.checksums else None) else 1
        tools = parse_tools(args.only)
        installer = choose_installer(args.installer)
        mode = (
            "uninstall" if args.uninstall else "upgrade" if args.upgrade
            else "install" if (args.install or args.yes) else ask_mode(input_fn)
        )
        if mode == "quit":
            print("Nothing changed.")
            return 0

        print(f"Python:    {sys.executable}")
        print(f"Installer: {'uv pip' if installer == 'uv' else 'python -m pip'}  (no console-script exes are created or used)")
        print(f"Tools:     {', '.join(PACKAGE.format(t) for t in tools)}")

        hosts_arg = parse_hosts(args.hosts)
        detected = detect_hosts()

        if mode == "uninstall" and (args.enable_all or args.disable_all):
            raise InstallError("--enable-all and --disable-all apply to install or upgrade, not uninstall")

        if mode == "uninstall":
            hosts = choose_hosts(
                "uninstall", hosts_arg, args.hooks, assume_yes=args.yes, input_fn=input_fn, detected=detected
            )
            left = [h for h in detected if h not in hosts]
            remove_packages = not args.keep_packages and not left
            if left and not args.keep_packages:
                print(f"Hooks stay for {' and '.join(HOST_NAMES[h] for h in left)}, so the packages are kept.")
            what = ", ".join(HOST_NAMES[h] for h in hosts) or "no host"
            if not (
                args.yes
                or ask_yes_no(
                    f"Remove hooks for {what}{' and the tools' if remove_packages else ''} (your data stays)?",
                    input_fn=input_fn,
                )
            ):
                print("Nothing changed.")
                return 0
            results = do_uninstall(
                tools, installer, dry_run=args.dry_run, hosts=hosts, remove_packages=remove_packages
            )
            bad = [t for t, r in results.items() if r == "failed"]
            print("Done." if not bad else f"Some tools could not be removed: {', '.join(bad)}")
            return 1 if bad else 0

        upgrade = mode == "upgrade"
        source = find_source(args.source)
        print(f"Source:    {source}")
        question = "Upgrade these tools now (hooks are refreshed, your data stays)?" if upgrade else "Install these tools now?"
        if not (args.yes or ask_yes_no(question, default=True, input_fn=input_fn)):
            print("Nothing changed.")
            return 0
        results = do_install(
            tools, source, installer, force=args.force or upgrade, dry_run=args.dry_run,
            no_build_isolation=args.no_build_isolation,
        )
        failed = [t for t, r in results.items() if r in ("failed", "missing")]
        rc = 1 if failed else 0
        if any(r in ("installed", "planned") for r in results.values()):
            hosts = choose_hosts(
                mode, hosts_arg, args.hooks, assume_yes=args.yes, input_fn=input_fn, detected=detected
            )
            if hosts and (args.dry_run or is_installed("suite")):
                rc = register_hooks(dry_run=args.dry_run, hosts=hosts) or rc
            elif hosts:
                print("prompt-suite is not installed, so hooks were not registered. Install it, then run: "
                      f"{py_cmd('prompt_suite', 'init', '--apply', *host_flags(hosts))}")
            else:
                print("Hooks were not registered. Later: " f"{py_cmd('prompt_suite', 'init', '--apply')} [--claude|--copilot]")
        toggled = None
        if args.enable_all or args.disable_all:
            toggled = args.enable_all
        elif not args.yes and not args.dry_run and any(r == "installed" for r in results.values()):
            toggled = True if ask_yes_no(
                "Turn all tools on now? (telemetry then records prompts; you can turn them off any time)",
                default=False, input_fn=input_fn,
            ) else None
        if toggled is not None and (args.dry_run or is_installed("suite")):
            installed_tools = [t for t in tools if results.get(t) in ("installed", "planned") or is_installed(t)]
            rc = toggle_all(toggled, installed_tools, dry_run=args.dry_run) or rc
        elif toggled is not None:
            print(f"prompt-suite is not installed, so tools were not turned {'on' if toggled else 'off'}.")
        print(ROUTER_NOTE)
        print(f"Next: {py_cmd('prompt_suite', 'on')}   (turns tools on; `off` turns them off)   |   /promptsuite shield on   (inside Claude Code or Copilot)")
        if failed:
            print(f"Failed or missing: {', '.join(failed)}")
        return rc
    except InstallError as exc:
        print(f"install.py: {exc}", file=sys.stderr)
        return 2
    except KeyboardInterrupt:  # pragma: no cover
        print("\nInterrupted.", file=sys.stderr)
        return 130


if __name__ == "__main__":
    raise SystemExit(main())
