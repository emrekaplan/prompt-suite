"""Resolve PromptSuite install sources (bundle, repo, HTTPS archive, GitHub release) and stage router files."""

from __future__ import annotations

import hashlib
import hmac
import ipaddress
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
import zlib
from dataclasses import dataclass
from pathlib import Path, PureWindowsPath
from typing import Any

from . import paths, registry

DEFAULT_REPO = "lunaai-lab/prompt-suite"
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
_REPO_SLUG_RE = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")
_VERSION_ARG_RE = re.compile(r"^v?[0-9A-Za-z][0-9A-Za-z._+-]{0,63}$")
_SAFE_SEG_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._+-]{0,127}$")
MAX_DOWNLOAD_BYTES = 100 * 1024 * 1024
MAX_ARCHIVE_MEMBERS = 2000
MAX_EXTRACT_BYTES = 200 * 1024 * 1024


class SourceError(RuntimeError):
    """Raised when an install source cannot be resolved, verified, or extracted safely."""


@dataclass(frozen=True)
class ResolvedSource:
    """Resolved local directory holding Python tool targets and router plugin files."""

    kind: str  # "bundle" | "repo"
    root: Path
    version: str | None
    wheels: dict[str, Path]
    router_claude: Path | None
    router_copilot: Path | None


def _validate_rel_parts(member_name: str) -> list[str]:
    if not member_name or "\x00" in member_name or member_name.startswith(("/", "\\")):
        raise SourceError(f"unsafe archive entry path: {member_name!r}")
    win = PureWindowsPath(member_name)
    if win.drive or win.is_absolute():
        raise SourceError(f"unsafe archive entry path: {member_name!r}")
    parts = [p for p in member_name.replace("\\", "/").split("/") if p]
    if any(part == ".." for part in parts):
        raise SourceError(f"unsafe path traversal in archive entry: {member_name!r}")
    return parts


def _unwrap_extracted(dest: Path) -> Path:
    entries = list(dest.iterdir())
    if len(entries) == 1 and entries[0].is_dir():
        return entries[0]
    return dest


def _extract_zip(archive: Path, dest: Path) -> Path:
    if dest.exists():
        shutil.rmtree(dest)
    dest.mkdir(parents=True, exist_ok=True)
    dest_resolved = dest.resolve()
    try:
        with zipfile.ZipFile(archive) as zf:
            infos = zf.infolist()
            if len(infos) > MAX_ARCHIVE_MEMBERS:
                raise SourceError(f"zip archive exceeds maximum member count ({MAX_ARCHIVE_MEMBERS})")
            total_bytes = 0
            for info in infos:
                parts = _validate_rel_parts(info.filename)
                if (info.external_attr >> 16) & 0o170000 == 0o120000:
                    raise SourceError(f"unsafe symlink in zip archive: {info.filename!r}")
                target = dest_resolved.joinpath(*parts)
                if not target.resolve().is_relative_to(dest_resolved):
                    raise SourceError(f"unsafe zip extraction path: {info.filename!r}")
                if info.is_dir():
                    target.mkdir(parents=True, exist_ok=True)
                    continue
                target.parent.mkdir(parents=True, exist_ok=True)
                with zf.open(info, "r") as src, target.open("wb") as dst:
                    while True:
                        chunk = src.read(65536)
                        if not chunk:
                            break
                        total_bytes += len(chunk)
                        if total_bytes > MAX_EXTRACT_BYTES:
                            raise SourceError(
                                f"zip archive exceeds maximum extracted size ({MAX_EXTRACT_BYTES} bytes)"
                            )
                        dst.write(chunk)
    except (zipfile.BadZipFile, OSError, EOFError, zlib.error) as exc:
        raise SourceError(f"failed to extract zip archive {archive}: {exc}") from exc
    return _unwrap_extracted(dest)


def _extract_tar(archive: Path, dest: Path) -> Path:
    if dest.exists():
        shutil.rmtree(dest)
    dest.mkdir(parents=True, exist_ok=True)
    dest_resolved = dest.resolve()
    try:
        with tarfile.open(archive, "r:*") as tf:
            members = tf.getmembers()
            if len(members) > MAX_ARCHIVE_MEMBERS:
                raise SourceError(f"tar archive exceeds maximum member count ({MAX_ARCHIVE_MEMBERS})")
            total_bytes = 0
            for member in members:
                parts = _validate_rel_parts(member.name)
                if member.issym() or member.islnk() or not (member.isfile() or member.isdir()):
                    raise SourceError(f"unsafe archive member {member.name!r}")
                if member.size < 0:
                    raise SourceError(f"invalid archive member size for {member.name!r}")
                total_bytes += member.size
                if total_bytes > MAX_EXTRACT_BYTES:
                    raise SourceError(
                        f"tar archive exceeds maximum extracted size ({MAX_EXTRACT_BYTES} bytes)"
                    )
                if not dest_resolved.joinpath(*parts).resolve().is_relative_to(dest_resolved):
                    raise SourceError(f"unsafe tar extraction path: {member.name!r}")
            tf.extractall(dest, filter="data")
    except (tarfile.TarError, OSError, EOFError) as exc:
        raise SourceError(f"failed to extract tar archive {archive}: {exc}") from exc
    return _unwrap_extracted(dest)


def extract_archive(archive: Path, dest: Path) -> Path:
    """Safely extract a `.zip` or `.tar.gz`/`.tgz` bundle archive into `dest`."""
    lower = archive.name.lower()
    if lower.endswith(".zip"):
        return _extract_zip(archive, dest)
    if lower.endswith(".tar.gz") or lower.endswith(".tgz"):
        return _extract_tar(archive, dest)
    raise SourceError(f"unsupported archive format: {archive.name} (expected .zip or .tar.gz)")


def _validate_https_url(url: str) -> str:
    parsed = urllib.parse.urlparse(url)
    if parsed.scheme.lower() != "https" or not parsed.hostname:
        raise SourceError(f"refusing non-HTTPS URL: {url}")
    host = parsed.hostname.lower().rstrip(".")
    if host == "localhost" or host.endswith(".localhost"):
        raise SourceError(f"refusing localhost URL: {url}")
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        ip = None
    if ip is not None and (not ip.is_global or ip.is_multicast):
        raise SourceError(f"refusing private or non-routable IP URL: {url}")
    return url


class _HttpsRedirectHandler(urllib.request.HTTPRedirectHandler):
    def redirect_request(
        self,
        req: urllib.request.Request,
        fp: Any,
        code: int,
        msg: str,
        headers: Any,
        newurl: str,
    ) -> urllib.request.Request | None:
        resolved = urllib.parse.urljoin(req.full_url, newurl)
        _validate_https_url(resolved)
        return super().redirect_request(req, fp, code, msg, headers, resolved)


def _open_url(req: urllib.request.Request, *, timeout: int = 30) -> Any:
    return urllib.request.build_opener(_HttpsRedirectHandler).open(req, timeout=timeout)


def _fetch_bytes(url: str, *, max_bytes: int = MAX_DOWNLOAD_BYTES) -> bytes:
    _validate_https_url(url)
    req = urllib.request.Request(url, headers={"User-Agent": "prompt-suite"})
    try:
        with _open_url(req, timeout=30) as resp:
            buf = bytearray()
            while True:
                chunk = resp.read(65536)
                if not chunk:
                    break
                buf.extend(chunk)
                if len(buf) > max_bytes:
                    raise SourceError(f"download exceeded maximum size ({max_bytes} bytes): {url}")
            return bytes(buf)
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
    with archive.open("rb") as f:
        actual = hashlib.file_digest(f, "sha256").hexdigest().lower()
    if not hmac.compare_digest(actual, expected):
        raise SourceError(
            f"SHA-256 mismatch for {archive.name}: expected {expected}, got {actual}"
        )


def _download_github_release(
    *, version: str | None, repo: str | None
) -> Path:
    slug = repo or os.environ.get("PROMPT_SUITE_REPO") or DEFAULT_REPO
    if ".." in slug or not _REPO_SLUG_RE.fullmatch(slug):
        raise SourceError(f"invalid GitHub repository slug: {slug!r}")
    if version:
        if ".." in version or not _VERSION_ARG_RE.fullmatch(version):
            raise SourceError(f"invalid release version: {version!r}")
        clean = version.lstrip("v")
        api_url = f"https://api.github.com/repos/{slug}/releases/tags/v{clean}"
    else:
        api_url = f"https://api.github.com/repos/{slug}/releases/latest"
    release = _fetch_json(api_url)
    tag = str(release.get("tag_name") or (f"v{version.lstrip('v')}" if version else "latest"))
    if ".." in tag or not _SAFE_SEG_RE.fullmatch(tag):
        raise SourceError(f"unsafe release tag_name: {tag!r}")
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
    asset_name = str(archive_asset["name"])
    if ".." in asset_name or not _SAFE_SEG_RE.fullmatch(asset_name):
        raise SourceError(f"unsafe release asset name: {asset_name!r}")
    archive_url = str(archive_asset.get("browser_download_url") or "")
    sums_url = str(sums_asset.get("browser_download_url") or "")
    stage = paths.cache_dir() / f"github-{tag}"
    stage.mkdir(parents=True, exist_ok=True)
    archive_path = stage / asset_name
    try:
        archive_path.write_bytes(_fetch_bytes(archive_url))
        sums_text = _fetch_bytes(sums_url).decode("utf-8", errors="replace")
        verify_sha256sums(archive_path, sums_text)
        return extract_archive(archive_path, stage / "unpacked")
    except BaseException:
        archive_path.unlink(missing_ok=True)
        raise


def _resolve_bundle(bundle_dir: Path) -> ResolvedSource:
    wheels: dict[str, Path] = {}
    for tool in registry.PYTHON_TOOLS:
        stem = registry.TOOL_META[tool]["wheel"]
        matches = sorted(bundle_dir.glob(f"{stem}-*.whl"))
        if not matches:
            matches = sorted(bundle_dir.glob(f"{stem}-*.tar.gz"))
        if matches:
            wheels[tool] = matches[-1]
    claude_dirs = sorted(p for p in bundle_dir.glob("prompt-router-claude-*") if p.is_dir())
    copilot_dirs = sorted(p for p in bundle_dir.glob("prompt-router-copilot-*") if p.is_dir())
    router_claude = claude_dirs[-1] if claude_dirs else None
    router_copilot = copilot_dirs[-1] if copilot_dirs else None
    if not wheels and not router_claude and not router_copilot:
        raise SourceError(f"directory {bundle_dir} contains no PromptSuite packages or router bundles")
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
        tool: repo_dir / "tools" / tool
        for tool in registry.PYTHON_TOOLS
        if (repo_dir / "tools" / tool).is_dir()
    }
    router_dir = repo_dir / "tools" / "router"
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
            raw_name = Path(parsed.path).name
            if not raw_name:
                filename = "bundle.tar.gz"
            elif ".." in raw_name or not _SAFE_SEG_RE.fullmatch(raw_name):
                raise SourceError(f"unsafe archive filename in URL: {raw_name!r}")
            else:
                filename = raw_name
            data = _fetch_bytes(from_arg)
            dl_dir = paths.cache_dir() / "downloads"
            dl_dir.mkdir(parents=True, exist_ok=True)
            archive_path = dl_dir / filename
            archive_path.write_bytes(data)
            try:
                root = extract_archive(archive_path, paths.cache_dir() / "unpacked" / archive_path.stem)
            except BaseException:
                archive_path.unlink(missing_ok=True)
                raise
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
            "could not detect a local PromptSuite bundle or repository checkout; "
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
    """Swap `src_tmp` into `target`, restoring the previous directory if the swap fails."""
    backup = target.with_name(target.name + ".old")
    if backup.exists():
        shutil.rmtree(backup)
    had_previous = target.exists()
    if had_previous:
        os.replace(target, backup)
    try:
        os.replace(src_tmp, target)
    except BaseException:
        if had_previous:
            os.replace(backup, target)
        raise
    if had_previous:
        shutil.rmtree(backup, ignore_errors=True)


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


def _pip_missing() -> bool:
    import importlib.util

    return importlib.util.find_spec("pip") is None


def build_install_cmd(installer: str, target: Path, *, force: bool = False) -> list[str]:
    if installer == "uv":
        cmd = ["uv", "tool", "install"]
        if force:
            cmd.append("--force")
        cmd.append(str(target))
        return cmd
    if _pip_missing() and shutil.which("pipx"):
        # pipx-installed suite: its venv has no pip, and sibling tools must land
        # on PATH, so give each its own pipx app.
        cmd = ["pipx", "install"]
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
    if _pip_missing() and shutil.which("pipx"):
        return ["pipx", "uninstall", package_name]
    return [sys.executable, "-m", "pip", "uninstall", "-y", package_name]
