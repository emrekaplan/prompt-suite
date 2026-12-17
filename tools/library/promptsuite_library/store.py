"""Layered plain-file template discovery, authoring, and offline bundle export/import."""

from __future__ import annotations

import io
import tarfile
from importlib import resources
from pathlib import Path, PureWindowsPath
from typing import Any

from . import config
from .model import (
    ID_RE,
    Template,
    TemplateParseError,
    VarSpec,
    load_template_file,
    parse_template,
    serialize_template,
)

SCOPES = ("project", "user", "builtin")
MAX_IMPORT_FILES = 500
MAX_IMPORT_FILE_BYTES = 256 * 1024
MAX_IMPORT_TOTAL_BYTES = 5 * 1024 * 1024
MAX_ARCHIVE_MEMBERS = 2000


def _is_safe_archive_member(name: str) -> bool:
    if not name or "\\" in name or name.startswith("/") or "\x00" in name:
        return False
    if PureWindowsPath(name).drive:
        return False
    parts = [p for p in name.split("/") if p]
    if any(part == ".." for part in parts):
        return False
    return not parts[-1].startswith(".")


def load_builtin_templates() -> list[Template]:
    """Load all bundled starter templates shipped with promptsuite_library."""
    out: list[Template] = []
    root = resources.files("promptsuite_library").joinpath("builtins")
    entries = sorted((p for p in root.iterdir() if p.name.endswith(".md")), key=lambda p: p.name)
    for entry in entries:
        raw = entry.read_text(encoding="utf-8")
        stem = entry.name[:-3]
        out.append(parse_template(raw, scope="builtin", source=f"builtin:{stem}", fallback_id=stem))
    return out


def _load_dir_templates(directory: Path | None, *, scope: str) -> tuple[list[Template], list[tuple[str, str]]]:
    if directory is None or not directory.is_dir():
        return [], []
    loaded: list[Template] = []
    errors: list[tuple[str, str]] = []
    for path in sorted(directory.glob("*.md")):
        try:
            loaded.append(load_template_file(path, scope=scope))
        except (OSError, TemplateParseError) as e:
            errors.append((str(path), str(e)))
    return loaded, errors


def collect_templates(
    *,
    scope: str | None = None,
    include_builtins: bool = True,
    include_project: bool = True,
    cwd: str | None = None,
) -> tuple[list[Template], list[tuple[str, str]]]:
    """Collect templates with layered precedence: project > user > builtin.

    When `scope` is None, returns one resolved Template per ID (higher-priority scope wins).
    When `scope` is specified (`project`, `user`, or `builtin`), returns only that layer.
    """
    errors: list[tuple[str, str]] = []
    if scope == "builtin":
        return load_builtin_templates(), []
    if scope == "user":
        return _load_dir_templates(config.user_templates_dir(), scope="user")
    if scope == "project":
        return _load_dir_templates(config.find_project_dir(cwd), scope="project")

    resolved: dict[str, Template] = {}
    if include_builtins:
        for tpl in load_builtin_templates():
            resolved[tpl.id] = tpl
    user_tpls, u_errs = _load_dir_templates(config.user_templates_dir(), scope="user")
    errors.extend(u_errs)
    for tpl in user_tpls:
        resolved[tpl.id] = tpl
    if include_project:
        proj_tpls, p_errs = _load_dir_templates(config.find_project_dir(cwd), scope="project")
        errors.extend(p_errs)
        for tpl in proj_tpls:
            resolved[tpl.id] = tpl

    return sorted(resolved.values(), key=lambda t: t.id), errors


def get_template(
    template_id: str,
    *,
    scope: str | None = None,
    cwd: str | None = None,
) -> Template | None:
    """Resolve a single template by ID (case-insensitive)."""
    needle = template_id.strip().lower()
    templates, _ = collect_templates(scope=scope, include_builtins=True, cwd=cwd)
    for tpl in templates:
        if tpl.id == needle:
            return tpl
    return None


def filter_templates(
    templates: list[Template],
    *,
    tag: str | None = None,
    query: str | None = None,
) -> list[Template]:
    """Filter templates by exact tag and/or case-insensitive substring query."""
    out = templates
    if tag:
        needle_tag = tag.strip().lower()
        out = [t for t in out if needle_tag in t.tags]
    if query:
        q = query.strip().lower()
        out = [
            t
            for t in out
            if q in t.id.lower()
            or q in t.title.lower()
            or q in t.description.lower()
            or any(q in tg for tg in t.tags)
            or q in t.body.lower()
        ]
    return out


def _target_dir_for_write(scope: str, cwd: str | None = None) -> Path:
    if scope == "project":
        return config.project_root(cwd) / config.PROJECT_DIR_NAME
    if scope == "user":
        return config.user_templates_dir()
    raise ValueError(f"cannot write to scope {scope!r} (expected 'user' or 'project')")


def create_template(
    template_id: str,
    *,
    scope: str = "user",
    title: str | None = None,
    description: str = "Describe when to use this prompt template",
    tags: list[str] | None = None,
    body: str | None = None,
    overwrite: bool = False,
    cwd: str | None = None,
) -> Path:
    """Scaffold a new Markdown template file in user or project scope."""
    tid = template_id.strip().lower()
    if not ID_RE.match(tid):
        raise ValueError(f"invalid template id {template_id!r} (expected lowercase letters, digits, -, _)")
    tdir = _target_dir_for_write(scope, cwd=cwd)
    path = tdir / f"{tid}.md"
    if path.exists() and not overwrite:
        raise FileExistsError(f"template already exists: {path} (use --force to overwrite)")
    tpl = Template(
        id=tid,
        title=title or tid.replace("-", " ").title(),
        description=description,
        tags=tuple(t.strip().lower() for t in (tags or ["custom"]) if t.strip()),
        version=1,
        vars={
            "task": VarSpec(name="task", required=True, description="Primary task or input"),
            "context": VarSpec(name="context", required=False, description="Optional extra context"),
        },
        body=body
        or (
            "Complete the following request concisely and accurately:\n\n"
            "{{task}}\n\n"
            "{{#if context}}\n"
            "Additional context:\n"
            "{{context}}\n"
            "{{/if}}\n"
        ),
        scope=scope,
        source=str(path),
    )
    config.atomic_write_text(path, serialize_template(tpl))
    return path


def fork_template(
    source_id: str,
    *,
    new_id: str | None = None,
    scope: str = "user",
    overwrite: bool = False,
    cwd: str | None = None,
) -> Path:
    """Copy an existing template (builtin/user/project) into user or project scope for editing."""
    src = get_template(source_id, cwd=cwd)
    if src is None:
        raise KeyError(f"template not found: {source_id!r}")
    target_id = (new_id or src.id).strip().lower()
    if not ID_RE.match(target_id):
        raise ValueError(f"invalid target template id {target_id!r}")
    tdir = _target_dir_for_write(scope, cwd=cwd)
    path = tdir / f"{target_id}.md"
    if path.exists() and not overwrite:
        raise FileExistsError(f"template already exists: {path} (use --force to overwrite)")
    cloned = Template(
        id=target_id,
        title=src.title,
        description=src.description,
        body=src.body,
        scope=scope,
        tags=src.tags,
        version=src.version,
        vars=dict(src.vars),
        source=str(path),
    )
    config.atomic_write_text(path, serialize_template(cloned))
    return path


def delete_template(template_id: str, *, scope: str = "user", cwd: str | None = None) -> Path:
    """Delete a user or project template file by ID."""
    tid = template_id.strip().lower()
    if not ID_RE.fullmatch(tid):
        raise ValueError(f"invalid template id: {template_id!r}")
    tdir = _target_dir_for_write(scope, cwd=cwd)
    path = tdir / f"{tid}.md"
    if path.resolve().parent != tdir.resolve():
        raise ValueError(f"unsafe template path: {template_id!r}")
    if not path.exists():
        raise FileNotFoundError(f"no {scope} template found at {path}")
    path.unlink()
    return path


def export_bundle(
    destination: Path,
    *,
    scope: str | None = None,
    tag: str | None = None,
    include_builtins: bool = False,
    cwd: str | None = None,
) -> list[str]:
    """Export selected templates to a `.tar.gz` archive or a directory of `.md` files."""
    templates, _ = collect_templates(scope=scope, include_builtins=include_builtins, cwd=cwd)
    selected = filter_templates(templates, tag=tag)
    exported_ids = [t.id for t in selected]

    if destination.name.endswith((".tar.gz", ".tgz")):
        destination.parent.mkdir(parents=True, exist_ok=True)
        with tarfile.open(destination, "w:gz") as tf:
            for tpl in selected:
                data = serialize_template(tpl).encode("utf-8")
                info = tarfile.TarInfo(name=f"{tpl.id}.md")
                info.size = len(data)
                tf.addfile(info, io.BytesIO(data))
        return exported_ids

    destination.mkdir(parents=True, exist_ok=True)
    for tpl in selected:
        config.atomic_write_text(destination / f"{tpl.id}.md", serialize_template(tpl))
    return exported_ids


def import_bundle(
    source: Path,
    *,
    scope: str = "user",
    overwrite: bool = False,
    cwd: str | None = None,
) -> dict[str, Any]:
    """Import `.md` templates offline from a `.tar.gz` archive or a local directory."""
    tdir = _target_dir_for_write(scope, cwd=cwd)
    imported: list[str] = []
    skipped: list[str] = []
    errors: list[str] = []

    raw_items: list[tuple[str, str]] = []
    total_bytes = 0
    if source.is_dir():
        for p in sorted(source.glob("*.md")):
            if p.is_symlink() or not p.is_file():
                continue
            if len(raw_items) >= MAX_IMPORT_FILES:
                raise ValueError(f"too many templates in bundle (max {MAX_IMPORT_FILES})")
            data = p.read_bytes()
            if len(data) > MAX_IMPORT_FILE_BYTES or total_bytes + len(data) > MAX_IMPORT_TOTAL_BYTES:
                raise ValueError("import bundle exceeds size limits")
            total_bytes += len(data)
            try:
                raw_items.append((p.name, data.decode("utf-8")))
            except UnicodeDecodeError:
                errors.append(f"rejected non-UTF-8 template: {p.name}")
    elif source.is_file() and source.name.endswith((".tar.gz", ".tgz")):
        try:
            with tarfile.open(source, "r:gz") as tf:
                seen_members = 0
                while (member := tf.next()) is not None:
                    seen_members += 1
                    if seen_members > MAX_ARCHIVE_MEMBERS:
                        raise ValueError(f"archive exceeds maximum member count ({MAX_ARCHIVE_MEMBERS})")
                    if member.type == tarfile.GNUTYPE_SPARSE or any(
                        k.startswith("GNU.sparse") for k in member.pax_headers
                    ):
                        errors.append(f"rejected unsafe archive member: {member.name}")
                        continue
                    if not member.isfile() or not member.name.endswith(".md"):
                        continue
                    if not _is_safe_archive_member(member.name):
                        errors.append(f"rejected unsafe archive member: {member.name}")
                        continue
                    if len(raw_items) >= MAX_IMPORT_FILES:
                        raise ValueError(f"too many templates in archive (max {MAX_IMPORT_FILES})")
                    fh = tf.extractfile(member)
                    if fh is None:  # pragma: no cover
                        continue
                    chunk = fh.read(MAX_IMPORT_FILE_BYTES + 1)
                    if len(chunk) > MAX_IMPORT_FILE_BYTES or total_bytes + len(chunk) > MAX_IMPORT_TOTAL_BYTES:
                        raise ValueError(f"archive member exceeds size limit: {member.name}")
                    total_bytes += len(chunk)
                    base = Path(member.name).name
                    try:
                        raw_items.append((base, chunk.decode("utf-8")))
                    except UnicodeDecodeError:
                        errors.append(f"rejected non-UTF-8 archive member: {member.name}")
        except (tarfile.TarError, EOFError, OSError) as exc:
            raise ValueError(f"invalid or corrupted archive {source}: {exc}") from exc
    else:
        raise FileNotFoundError(f"import source must be a directory or .tar.gz archive: {source}")

    for filename, content in raw_items:
        stem = filename[:-3]
        try:
            tpl = parse_template(content, scope=scope, source=filename, fallback_id=stem)
        except TemplateParseError as e:
            errors.append(f"{filename}: {e}")
            continue
        target = tdir / f"{tpl.id}.md"
        if target.exists() and not overwrite:
            skipped.append(tpl.id)
            continue
        config.atomic_write_text(target, serialize_template(tpl))
        imported.append(tpl.id)

    return {"imported": imported, "skipped": skipped, "errors": errors, "target_dir": str(tdir)}
