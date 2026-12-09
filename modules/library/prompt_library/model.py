"""Template data model and stdlib YAML-subset frontmatter parser/serializer."""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

ID_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,63}$")
VAR_NAME_RE = re.compile(r"^[a-zA-Z_][a-zA-Z0-9_-]*$")


class TemplateParseError(ValueError):
    """Raised when a template file has invalid frontmatter or metadata."""


@dataclass(frozen=True)
class VarSpec:
    """Metadata for a single template variable declared in frontmatter."""

    name: str
    required: bool = False
    default: str | None = None
    description: str = ""


@dataclass(frozen=True)
class Template:
    """A parsed Markdown prompt template."""

    id: str
    title: str
    description: str
    body: str
    scope: str  # "project" | "user" | "builtin"
    tags: tuple[str, ...] = ()
    version: int = 1
    vars: dict[str, VarSpec] = field(default_factory=dict)
    source: str = ""  # filesystem path or builtin:<id>

    @property
    def content_hash(self) -> str:
        raw = serialize_template(self)
        return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:16]


def _unquote(val: str) -> str:
    s = val.strip()
    if len(s) >= 2 and s[0] == s[-1] and s[0] in ('"', "'"):
        inner = s[1:-1]
        if s[0] == '"':
            return inner.replace('\\"', '"').replace("\\n", "\n").replace("\\\\", "\\")
        return inner
    return s


def _quote_yaml(val: str) -> str:
    if not val:
        return '""'
    if any(ch in val for ch in (":", "#", '"', "\n", "[", "]", "{", "}", ",")) or val != val.strip():
        escaped = val.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n")
        return f'"{escaped}"'
    return val


def _parse_inline_list(val: str) -> list[str]:
    inner = val.strip()[1:-1].strip()
    if not inner:
        return []
    return [_unquote(part) for part in inner.split(",") if _unquote(part)]


def parse_frontmatter(raw: str) -> tuple[dict[str, Any], str]:
    """Parse a clean YAML-subset frontmatter block (`--- ... ---`) and return (meta, body)."""
    normalized = raw.replace("\r\n", "\n")
    lines = normalized.splitlines()
    if not lines or lines[0].strip() != "---":
        raise TemplateParseError("template must start with '---' frontmatter fence")
    end_idx: int | None = None
    for idx in range(1, len(lines)):
        if lines[idx].strip() == "---":
            end_idx = idx
            break
    if end_idx is None:
        raise TemplateParseError("unterminated frontmatter fence (missing closing '---')")

    fm_lines = lines[1:end_idx]
    body = "\n".join(lines[end_idx + 1 :]).lstrip("\n")
    meta: dict[str, Any] = {}
    i = 0
    n = len(fm_lines)
    while i < n:
        line = fm_lines[i]
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            i += 1
            continue
        if line.startswith((" ", "\t")):
            raise TemplateParseError(f"unexpected indentation in frontmatter: {line!r}")
        if ":" not in line:
            raise TemplateParseError(f"invalid frontmatter line: {line!r}")
        key, rest = line.split(":", 1)
        key = key.strip()
        val = rest.strip()
        if key == "tags":
            if val.startswith("[") and val.endswith("]"):
                meta["tags"] = _parse_inline_list(val)
                i += 1
            elif not val:
                items: list[str] = []
                i += 1
                while i < n and fm_lines[i].startswith((" ", "\t")):
                    item = fm_lines[i].strip()
                    if item.startswith("- "):
                        items.append(_unquote(item[2:]))
                    i += 1
                meta["tags"] = items
            else:
                meta["tags"] = [_unquote(val)]
                i += 1
        elif key == "vars":
            if val:
                raise TemplateParseError("'vars' must be a nested mapping")
            vars_map: dict[str, Any] = {}
            i += 1
            while i < n:
                vline = fm_lines[i]
                if not vline.strip() or vline.strip().startswith("#"):
                    i += 1
                    continue
                if not vline.startswith(("  ", "\t")):
                    break
                if vline.startswith("    "):
                    raise TemplateParseError(f"unexpected indentation under vars: {vline!r}")
                if ":" not in vline:
                    raise TemplateParseError(f"invalid var entry: {vline!r}")
                vname, vrest = vline.strip().split(":", 1)
                vname = vname.strip()
                vrest = vrest.strip()
                if vrest:
                    vars_map[vname] = _unquote(vrest)
                    i += 1
                else:
                    sub: dict[str, Any] = {}
                    i += 1
                    while i < n:
                        sline = fm_lines[i]
                        if not sline.strip() or sline.strip().startswith("#"):
                            i += 1
                            continue
                        if not sline.startswith("    "):
                            break
                        if ":" not in sline:
                            raise TemplateParseError(f"invalid var attribute: {sline!r}")
                        sk, sv = sline.strip().split(":", 1)
                        svs = sv.strip()
                        if svs.lower() in ("true", "false"):
                            sub[sk.strip()] = svs.lower() == "true"
                        else:
                            sub[sk.strip()] = _unquote(svs)
                        i += 1
                    vars_map[vname] = sub
            meta["vars"] = vars_map
        else:
            meta[key] = _unquote(val)
            i += 1
    return meta, body


def parse_template(raw: str, *, scope: str, source: str, fallback_id: str | None = None) -> Template:
    """Parse raw Markdown template text into a validated Template object."""
    meta, body = parse_frontmatter(raw)
    tid = str(meta.get("id") or fallback_id or "").strip().lower()
    if not tid or not ID_RE.match(tid):
        raise TemplateParseError(f"invalid template id {tid!r} (expected lowercase letters, digits, -, _)")

    title = str(meta.get("title") or tid.replace("-", " ").title()).strip()
    description = str(meta.get("description") or "").strip()
    raw_version = meta.get("version", "1")
    try:
        version = int(raw_version)
    except ValueError:
        raise TemplateParseError(f"invalid version {raw_version!r} (must be a positive integer)") from None
    if version <= 0:
        raise TemplateParseError(f"invalid version {version!r} (must be positive)")

    raw_tags = meta.get("tags", [])
    tags = tuple(dict.fromkeys(str(t).strip().lower() for t in raw_tags if str(t).strip()))

    vars_spec: dict[str, VarSpec] = {}
    raw_vars = meta.get("vars", {})
    if isinstance(raw_vars, dict):
        for vname, entry in raw_vars.items():
            if not VAR_NAME_RE.match(vname):
                raise TemplateParseError(f"invalid variable name {vname!r}")
            if isinstance(entry, str):
                vars_spec[vname] = VarSpec(name=vname, required=False, default=entry)
            elif isinstance(entry, dict):
                req = bool(entry.get("required", False))
                default_val = entry.get("default")
                default_str = None if default_val is None else str(default_val)
                desc = str(entry.get("description") or "").strip()
                vars_spec[vname] = VarSpec(name=vname, required=req, default=default_str, description=desc)

    return Template(
        id=tid,
        title=title,
        description=description,
        body=body.rstrip() + ("\n" if body.strip() else ""),
        scope=scope,
        tags=tags,
        version=version,
        vars=vars_spec,
        source=source,
    )


def load_template_file(path: Path, *, scope: str) -> Template:
    return parse_template(path.read_text(encoding="utf-8"), scope=scope, source=str(path), fallback_id=path.stem)


def serialize_template(tpl: Template) -> str:
    """Serialize a Template back to clean Markdown with YAML-subset frontmatter."""
    lines = [
        "---",
        f"id: {tpl.id}",
        f"title: {_quote_yaml(tpl.title)}",
        f"description: {_quote_yaml(tpl.description)}",
        f"tags: [{', '.join(tpl.tags)}]",
        f"version: {tpl.version}",
    ]
    if tpl.vars:
        lines.append("vars:")
        for vname, spec in tpl.vars.items():
            if not spec.required and not spec.description and spec.default is not None:
                lines.append(f"  {vname}: {_quote_yaml(spec.default)}")
            else:
                lines.append(f"  {vname}:")
                if spec.required:
                    lines.append("    required: true")
                if spec.default is not None:
                    lines.append(f"    default: {_quote_yaml(spec.default)}")
                if spec.description:
                    lines.append(f"    description: {_quote_yaml(spec.description)}")
    lines.append("---")
    lines.append("")
    body = tpl.body.rstrip()
    if body:
        lines.append(body)
        lines.append("")
    return "\n".join(lines)
