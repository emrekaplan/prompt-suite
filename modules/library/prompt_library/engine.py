"""Declarative template renderer, variable analyzer, and CI-friendly linter.

Supports:
- `{{name}}` — required variable (unless a default is declared in frontmatter `vars:`)
- `{{name|default value}}` — variable with inline default
- `{{#if name}}...{{/if}}` — optional section included only when `name` is non-empty

Purely declarative: never executes code or reads external files from template syntax.
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass

from .model import VAR_NAME_RE, Template

_TOKEN_RE = re.compile(r"\{\{(#if\s+[^}]+|/if|[^}]+)\}\}")


class RenderError(ValueError):
    """Raised when rendering fails due to missing required variables or syntax errors."""


@dataclass(frozen=True)
class LintIssue:
    """One lint error or warning for a template."""

    template_id: str
    source: str
    severity: str  # "error" | "warning"
    code: str
    message: str


def estimate_tokens(text: str) -> int:
    if not text:
        return 0
    return max(1, math.ceil(len(text) / 4))


def _parse_expr(expr: str) -> tuple[str, str, str | None]:
    """Classify a `{{...}}` expression into (kind, name, inline_default)."""
    raw = expr.strip()
    if raw == "/if":
        return ("endif", "", None)
    if raw.startswith("#if"):
        cond = raw[3:].strip()
        if not cond or not VAR_NAME_RE.match(cond):
            raise RenderError(f"invalid #if condition: {expr!r}")
        return ("if", cond, None)
    if "|" in raw:
        name, default = raw.split("|", 1)
        name = name.strip()
        if not VAR_NAME_RE.match(name):
            raise RenderError(f"invalid variable name: {name!r}")
        return ("var", name, default.strip())
    if not VAR_NAME_RE.match(raw):
        raise RenderError(f"invalid variable placeholder: {expr!r}")
    return ("var", raw, None)


def analyze_body(body: str) -> tuple[set[str], set[str], list[str]]:
    """Inspect a template body and return (referenced_vars, conditional_vars, syntax_errors)."""
    referenced: set[str] = set()
    conditional: set[str] = set()
    errors: list[str] = []
    depth = 0

    for match in _TOKEN_RE.finditer(body):
        expr = match.group(1)
        try:
            kind, name, _ = _parse_expr(expr)
        except RenderError as e:
            errors.append(str(e))
            continue
        if kind == "if":
            depth += 1
            conditional.add(name)
            referenced.add(name)
        elif kind == "endif":
            if depth == 0:
                errors.append("unexpected '{{/if}}' without matching '{{#if ...}}'")
            else:
                depth -= 1
        else:
            referenced.add(name)

    if depth > 0:
        errors.append(f"unclosed '{{#if ...}}' block ({depth} missing '{{{{/if}}}}')")
    return referenced, conditional, errors


def required_variables(tpl: Template) -> list[str]:
    """Return ordered list of variables that have no default and are required to render."""
    referenced, conditional, _ = analyze_body(tpl.body)
    inline_defaults: set[str] = set()
    for match in _TOKEN_RE.finditer(tpl.body):
        try:
            kind, name, default = _parse_expr(match.group(1))
        except RenderError:
            continue
        if kind == "var" and default is not None:
            inline_defaults.add(name)

    req: list[str] = []
    seen: set[str] = set()
    # Explicit frontmatter required vars first
    for vname, spec in tpl.vars.items():
        if spec.required and spec.default is None and vname not in inline_defaults:
            req.append(vname)
            seen.add(vname)
    # Implicit body vars not guarded solely by #if and lacking any default
    for match in _TOKEN_RE.finditer(tpl.body):
        try:
            kind, name, default = _parse_expr(match.group(1))
        except RenderError:
            continue
        if kind != "var" or name in seen:
            continue
        var_spec = tpl.vars.get(name)
        has_default = default is not None or (var_spec is not None and var_spec.default is not None)
        is_optional_only = name in conditional and (var_spec is None or not var_spec.required)
        if not has_default and not is_optional_only:
            req.append(name)
            seen.add(name)
    return req


def render_template(tpl: Template, values: dict[str, str] | None = None) -> str:
    """Render `tpl` with `values`, resolving defaults, conditionals, and required checks."""
    provided = {k: v for k, v in (values or {}).items()}
    missing: list[str] = []

    def _lookup(name: str, inline_default: str | None) -> str | None:
        if name in provided and provided[name] != "":
            return provided[name]
        if inline_default is not None:
            return inline_default
        spec = tpl.vars.get(name)
        if spec is not None and spec.default is not None:
            return spec.default
        return None

    # Validate explicit required vars up front
    for vname, spec in tpl.vars.items():
        if spec.required and _lookup(vname, None) is None:
            missing.append(vname)

    out: list[str] = []
    active_stack: list[bool] = [True]
    pos = 0

    for match in _TOKEN_RE.finditer(tpl.body):
        start, end = match.span()
        if active_stack[-1]:
            out.append(tpl.body[pos:start])
        kind, name, inline_default = _parse_expr(match.group(1))
        if kind == "if":
            cond_val = _lookup(name, None)
            active_stack.append(active_stack[-1] and bool(cond_val and cond_val.strip()))
        elif kind == "endif":
            if len(active_stack) <= 1:
                raise RenderError("unexpected '{{/if}}' without matching '{{#if ...}}'")
            active_stack.pop()
        else:
            if active_stack[-1]:
                resolved = _lookup(name, inline_default)
                if resolved is None:
                    if name not in missing:
                        missing.append(name)
                else:
                    out.append(resolved)
        pos = end

    if len(active_stack) > 1:
        raise RenderError("unclosed '{{#if ...}}' block")
    if active_stack[-1]:
        out.append(tpl.body[pos:])

    if missing:
        raise RenderError(f"missing required variable(s) for '{tpl.id}': {', '.join(missing)}")

    rendered = "".join(out)
    # Clean up excessive blank lines left by omitted {{#if}} blocks
    rendered = re.sub(r"\n{3,}", "\n\n", rendered).strip()
    return rendered + ("\n" if rendered else "")


def lint_template(tpl: Template, *, max_tokens: int | None = None) -> list[LintIssue]:
    """Validate template body syntax, frontmatter consistency, and optional token budget."""
    issues: list[LintIssue] = []

    if not tpl.body.strip():
        issues.append(LintIssue(tpl.id, tpl.source, "error", "empty-body", "template body is empty"))

    referenced, _, syntax_errors = analyze_body(tpl.body)
    for err in syntax_errors:
        issues.append(LintIssue(tpl.id, tpl.source, "error", "syntax", err))

    if not tpl.description:
        issues.append(
            LintIssue(tpl.id, tpl.source, "warning", "missing-description", "missing frontmatter 'description'")
        )

    declared = set(tpl.vars.keys())
    for undeclared in sorted(referenced - declared):
        issues.append(
            LintIssue(
                tpl.id,
                tpl.source,
                "warning",
                "undeclared-var",
                f"variable '{undeclared}' used in body is not declared in frontmatter 'vars'",
            )
        )
    for unused in sorted(declared - referenced):
        issues.append(
            LintIssue(
                tpl.id,
                tpl.source,
                "warning",
                "unused-var",
                f"variable '{unused}' declared in frontmatter 'vars' is never used in body",
            )
        )

    if max_tokens is not None and max_tokens > 0:
        est = estimate_tokens(tpl.body)
        if est > max_tokens:
            issues.append(
                LintIssue(
                    tpl.id,
                    tpl.source,
                    "warning",
                    "token-budget",
                    f"template body is ~{est} tokens (exceeds budget of {max_tokens})",
                )
            )
    return issues
