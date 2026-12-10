"""Resolve Prompt Suite install sources (bundle, repo, HTTPS archive, GitHub release) and stage router files."""

from __future__ import annotations

import hashlib
import hmac
import json
import os
import re
import shutil
import sys
import tarfile
import urllib.error
import urllib.parse
import urllib.request
import zipfile
from dataclasses import dataclass
from pathlib import Path, PureWindowsPath
from typing import Any

from . import paths, registry

DEFAULT_REPO = "emrekaplan/prompt-suite"
_CLAUDE_REPO_ITEMS = (
    ".claude-plugin/plugin.json",
    "agents",
    "skills",
    "strategies",
    "calculation_details.md",
    "settings.json",
)
_COPILOT_REPO_ITEMS = (
    "plugin.json",
    "calculation_details.md",
    "com.github.copilot",
    "skills",
    "strategies",
)
_DIR_VER_RE = re.compile(r"(\d+\.\d+\.\d+(?:[.\w+-]*)?)$")


class SourceError(RuntimeError):
    """Raised when an install source cannot be resolved, verified, or extracted safely."""


@dataclass(frozen=True)
class ResolvedSource:
    """Resolved local directory holding Python module targets and router plugin files."""

    kind: str  # "bundle" | "repo"
    root: Path
    version: str | None
    wheels: dict[str, Path]
    router_claude: Path | None
    router_copilot: Path | None


def _validate_rel_parts(member_name: str) -> None:
    if not member_name or member_name.startswith(("/", "\\")):
        raise SourceError(f"unsafe archive entry path: {member_name!r}")
    win = PureWindowsPath(member_name)
    if win.drive or win.is_absolute():
        raise SourceError(f"unsafe archive entry path: {member_name!r}")
    parts = [p for p in member_name.replace("\\", "/").split("/") if p]
    if any(part == ".." for part in parts):
        raise SourceError(f"unsafe path traversal in archive entry: {member_name!r}")


def _unwrap_extracted(dest: Path) -> Path:
    entries = list(dest.iterdir())
    if len(entries) == 1 and entries[0].is_dir():
        return entries[0]
    return dest


def _extract_zip(archive: Path, dest: Path) -> Path:
    if dest.exists():
        shutil.rmtree(dest)
    dest.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(archive) as zf:
        for info in zf.infolist():
            _validate_rel_parts(info.filename)
            if (info.external_attr >> 16) & 0o170000 == 0o120000:
                raise SourceError(f"unsafe symlink in zip archive: {info.filename!r}")
        zf.extractall(dest)
    return _unwrap_extracted(dest)


def _extract_tar(archive: Path, dest: Path) -> Path:
    if dest.exists():
        shutil.rmtree(dest)
    dest.mkdir(parents=True, exist_ok=True)
    with tarfile.open(archive, "r:*") as tf:
        for member in tf.getmembers():
            _validate_rel_parts(member.name)
            if member.issym() or member.islnk() or not (member.isfile() or member.isdir()):
                raise SourceError(f"unsafe archive member {member.name!r}")
        tf.extractall(dest, filter="data")
    return _unwrap_extracted(dest)


def extract_archive(archive: Path, dest: Path) -> Path:
    """Safely extract a `.zip` or `.tar.gz`/`.tgz` bundle archive into `dest`."""
    lower = archive.name.lower()
    if lower.endswith(".zip"):
        return _extract_zip(archive, dest)
    if lower.endswith(".tar.gz") or lower.endswith(".tgz"):
        return _extract_tar(archive, dest)
    raise SourceError(f"unsupported archive format: {archive.name} (expected .zip or .tar.gz)")


def _fetch_bytes(url: str) -> bytes:
    if not url.startswith("https://"):
        raise SourceError(f"refusing non-HTTPS URL: {url}")
    req = urllib.request.Request(url, headers={"User-Agent": "prompt-suite"})
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            return resp.read()
    except (urllib.error.URLError, OSError) as exc:
        raise SourceError(f"download failed for {url}: {exc}") from exc


def _fetch_json(url: str) -> dict[str, Any]:
    raw = _fetch_bytes(url)
    try:
        parsed = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, ValueError) as exc:
        raise SourceError(f"invalid JSON from {url}: {exc}") from exc
    if not isinstance(parsed, dict):
        raise SourceError(f"unexpected JSON payload from {url}")
    return parsed


def verify_sha256sums(archive: Path, sums_text: str) -> None:
    """Verify `archive` against an expected entry inside `SHA256SUMS`."""
    expected: str | None = None
    for line in sums_text.splitlines():
        parts = line.strip().split(None, 1)
        if len(parts) != 2:
            continue
        digest, name = parts[0].lower(), parts[1].lstrip("*").strip()
        if Path(name).name == archive.name and re.fullmatch(r"[0-9a-f]{64}", digest):
            expected = digest
            break
    if expected is None:
        raise SourceError(f"no SHA-256 entry for {archive.name} in SHA256SUMS")
    actual = hashlib.sha256(archive.read_bytes()).hexdigest().lower()
    if not hmac.compare_digest(actual, expected):
        raise SourceError(
            f"SHA-256 mismatch for {archive.name}: expected {expected}, got {actual}"
        )


def _download_github_release(
    *, version: str | None, repo: str | None
) -> Path:
    slug = repo or os.environ.get("PROMPT_SUITE_REPO") or DEFAULT_REPO
    if version:
        clean = version.lstrip("v")
        api_url = f"https://api.github.com/repos/{slug}/releases/tags/v{clean}"
    else:
        api_url = f"https://api.github.com/repos/{slug}/releases/latest"
    release = _fetch_json(api_url)
    tag = str(release.get("tag_name") or (f"v{version.lstrip('v')}" if version else "latest"))
    assets = release.get("assets")
    if not isinstance(assets, list):
        raise SourceError(f"release {tag} has no assets list")
    archive_asset: dict[str, Any] | None = None
    sums_asset: dict[str, Any] | None = None
    for asset in assets:
        if not isinstance(asset, dict):
            continue
        name = str(asset.get("name") or "")
        if name.startswith("prompt-suite-") and name.endswith(".tar.gz"):
            archive_asset = asset
        elif name == "SHA256SUMS":
            sums_asset = asset
    if not archive_asset or not sums_asset:
        raise SourceError(
            f"release {tag} is missing prompt-suite-*.tar.gz or SHA256SUMS"
        )
    archive_url = str(archive_asset.get("browser_download_url") or "")
    sums_url = str(sums_asset.get("browser_download_url") or "")
    stage = paths.cache_dir() / f"github-{tag}"
    stage.mkdir(parents=True, exist_ok=True)
    archive_path = stage / str(archive_asset["name"])
    archive_path.write_bytes(_fetch_bytes(archive_url))
    sums_text = _fetch_bytes(sums_url).decode("utf-8", errors="replace")
    verify_sha256sums(archive_path, sums_text)
    return extract_archive(archive_path, stage / "unpacked")


def _resolve_bundle(bundle_dir: Path) -> ResolvedSource:
    wheels: dict[str, Path] = {}
    for mod in registry.PYTHON_MODULES:
        stem = registry.MODULE_META[mod]["wheel"]
        matches = sorted(bundle_dir.glob(f"{stem}-*.whl"))
        if not matches:
            matches = sorted(bundle_dir.glob(f"{stem}-*.tar.gz"))
        if matches:
            wheels[mod] = matches[-1]
    claude_dirs = sorted(p for p in bundle_dir.glob("prompt-router-claude-*") if p.is_dir())
    copilot_dirs = sorted(p for p in bundle_dir.glob("prompt-router-copilot-*") if p.is_dir())
    router_claude = claude_dirs[-1] if claude_dirs else None
    router_copilot = copilot_dirs[-1] if copilot_dirs else None
    if not wheels and not router_claude and not router_copilot:
        raise SourceError(f"directory {bundle_dir} contains no Prompt Suite packages or router bundles")
    version: str | None = None
    if router_claude:
        m = _DIR_VER_RE.search(router_claude.name)
        if m:
            version = m.group(1)
    if version is None and wheels:
        first = next(iter(wheels.values())).name
        parts = first.split("-")
        if len(parts) >= 2:
            version = parts[1].removesuffix(".tar.gz")
    return ResolvedSource(
        kind="bundle",
        root=bundle_dir,
        version=version,
        wheels=wheels,
        router_claude=router_claude,
        router_copilot=router_copilot,
    )


def _resolve_repo(repo_dir: Path) -> ResolvedSource:
    ver_file = repo_dir / "VERSION"
    version = ver_file.read_text(encoding="utf-8").strip() if ver_file.is_file() else None
    wheels = {
        mod: repo_dir / "modules" / mod
        for mod in registry.PYTHON_MODULES
        if (repo_dir / "modules" / mod).is_dir()
    }
    router_dir = repo_dir / "modules" / "router"
    router_path = router_dir if router_dir.is_dir() else None
    return ResolvedSource(
        kind="repo",
        root=repo_dir,
        version=version,
        wheels=wheels,
        router_claude=router_path,
        router_copilot=router_path,
    )


def resolve_source(
    from_arg: str | None = None,
    github_version: str | None = None,
    *,
    use_github: bool = False,
    repo: str | None = None,
    cwd: str | Path | None = None,
) -> ResolvedSource:
    """Resolve install source from `--from`, `--github`, or auto-detected local folder."""
    if from_arg:
        if "://" in from_arg:
            parsed = urllib.parse.urlparse(from_arg)
            filename = Path(parsed.path).name or "bundle.tar.gz"
            dl_dir = paths.cache_dir() / "downloads"
            dl_dir.mkdir(parents=True, exist_ok=True)
            archive_path = dl_dir / filename
            archive_path.write_bytes(_fetch_bytes(from_arg))
            root = extract_archive(archive_path, paths.cache_dir() / "unpacked" / archive_path.stem)
            return _resolve_bundle(root)
        local = Path(from_arg).expanduser().resolve()
        if local.is_file():
            root = extract_archive(local, paths.cache_dir() / "unpacked" / local.stem)
            return _resolve_bundle(root)
        if not local.is_dir():
            raise SourceError(f"source path not found: {local}")
        if paths.is_repo_dir(local):
            return _resolve_repo(local)
        return _resolve_bundle(local)

    if use_github or github_version:
        root = _download_github_release(version=github_version, repo=repo)
        return _resolve_bundle(root)

    detected = paths.detect_local_source(cwd)
    if detected is None:
        raise SourceError(
            "could not detect a local Prompt Suite bundle or repository checkout; "
            "pass `--from <path-or-url>` or `--github [version]`"
        )
    kind, root = detected
    return _resolve_repo(root) if kind == "repo" else _resolve_bundle(root)


def _copy_items(src: Path, dst: Path, items: tuple[str, ...]) -> None:
    for rel in items:
        s = src / rel
        d = dst / rel
        if s.is_dir():
            shutil.copytree(s, d, dirs_exist_ok=True)
        elif s.is_file():
            d.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(s, d)


def _replace_dir(src_tmp: Path, target: Path) -> None:
    if target.exists():
        shutil.rmtree(target)
    os.replace(src_tmp, target)


def stage_router(source: ResolvedSource, *, dry_run: bool = False) -> dict[str, Any]:
    """Stage Claude and Copilot router plugin directories under `suite_home()/router/`."""
    claude_dest = paths.router_claude_dir()
    copilot_dest = paths.router_copilot_dir()
    if dry_run:
        return {
            "staged": False,
            "dry_run": True,
            "claude_dir": str(claude_dest),
            "copilot_dir": str(copilot_dest),
            "version": source.version,
        }
    stage_root = paths.router_stage_dir()
    stage_root.mkdir(parents=True, exist_ok=True)
    if source.router_claude and source.router_claude.is_dir():
        tmp_c = stage_root / ".tmp-claude"
        if tmp_c.exists():
            shutil.rmtree(tmp_c)
        if source.kind == "repo":
            tmp_c.mkdir(parents=True, exist_ok=True)
            _copy_items(source.router_claude, tmp_c, _CLAUDE_REPO_ITEMS)
        else:
            shutil.copytree(source.router_claude, tmp_c)
        _replace_dir(tmp_c, claude_dest)
    if source.router_copilot and source.router_copilot.is_dir():
        tmp_p = stage_root / ".tmp-copilot"
        if tmp_p.exists():
            shutil.rmtree(tmp_p)
        if source.kind == "repo":
            tmp_p.mkdir(parents=True, exist_ok=True)
            _copy_items(source.router_copilot, tmp_p, _COPILOT_REPO_ITEMS)
        else:
            shutil.copytree(source.router_copilot, tmp_p)
        _replace_dir(tmp_p, copilot_dest)
    return {
        "staged": True,
        "dry_run": False,
        "claude_dir": str(claude_dest) if claude_dest.exists() else None,
        "copilot_dir": str(copilot_dest) if copilot_dest.exists() else None,
        "version": source.version,
    }


def detect_installer(choice: str = "auto") -> str:
    """Return 'uv' or 'pip' according to `choice` and available executables."""
    if choice == "uv":
        if not shutil.which("uv"):
            raise SourceError("`uv` not found on PATH; use `--installer pip` or install uv")
        return "uv"
    if choice == "pip":
        return "pip"
    return "uv" if shutil.which("uv") else "pip"


def build_install_cmd(installer: str, target: Path, *, force: bool = False) -> list[str]:
    if installer == "uv":
        cmd = ["uv", "tool", "install"]
        if force:
            cmd.append("--force")
        cmd.append(str(target))
        return cmd
    cmd = [sys.executable, "-m", "pip", "install"]
    if force:
        cmd.append("--force-reinstall")
    cmd.append(str(target))
    return cmd


def build_uninstall_cmd(installer: str, package_name: str) -> list[str]:
    if installer == "uv":
        return ["uv", "tool", "uninstall", package_name]
    return [sys.executable, "-m", "pip", "uninstall", "-y", package_name]
