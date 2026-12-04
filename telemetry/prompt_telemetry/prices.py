import csv
import hashlib
import os

_TERMINATORS = ("", "-", "@", "[")
# conn id -> (conn, rows). The entry keeps the connection alive, so its id cannot be recycled
# for a different connection while cached; lookups also check identity.
_cache: dict[int, tuple] = {}
_CACHE_MAX = 16


def csv_path() -> str:
    return os.path.join(os.path.dirname(__file__), "prices.csv")


def override_path() -> str:
    """Optional user prices in the data directory; rows win over the shipped table."""
    home = os.environ.get("PROMPT_TELEMETRY_HOME") or os.path.expanduser("~/.local/share/prompt_telemetry")
    return os.path.join(home, "prices.override.csv")


def csv_digest(path: str | None = None) -> str:
    with open(path or csv_path(), "rb") as f:
        return hashlib.sha256(f.read()).hexdigest()


def current_digest() -> str:
    """Digest of the shipped table plus the override file, so editing either reprices stored calls."""
    digest = csv_digest()
    try:
        return digest + ":" + csv_digest(override_path())
    except FileNotFoundError:
        return digest


def reload_prices(conn) -> int:
    """Replace the price table with the shipped rows, then the override rows. A bad override file is
    logged and skipped, so a typo cannot leave every call unpriced."""
    conn.execute("UPDATE llm_calls SET price_id=NULL WHERE price_id IS NOT NULL")
    conn.execute("DELETE FROM prices")
    n = load_prices(conn)
    path = override_path()
    if os.path.exists(path):
        conn.execute("SAVEPOINT override")
        try:
            n += load_prices(conn, path)
            conn.execute("RELEASE override")
        except (OSError, ValueError, KeyError, TypeError) as e:
            conn.execute("ROLLBACK TO override")
            conn.execute("RELEASE override")
            _cache.pop(id(conn), None)
            from .db import log_error
            log_error(f"ignored {path}: {e!r}")
    return n


def load_prices(conn, path: str | None = None) -> int:
    n = 0
    with open(path or csv_path(), newline="", encoding="utf-8") as f:
        for r in csv.DictReader(f):
            conn.execute(
                """INSERT INTO prices (model_prefix, effective_from, min_prompt_tokens, in_per_m, out_per_m,
                       cache_write_5m_per_m, cache_write_1h_per_m, cache_read_per_m)
                   VALUES (?,?,?,?,?,?,?,?)
                   ON CONFLICT(model_prefix, effective_from, min_prompt_tokens) DO UPDATE SET
                       in_per_m=excluded.in_per_m, out_per_m=excluded.out_per_m,
                       cache_write_5m_per_m=excluded.cache_write_5m_per_m,
                       cache_write_1h_per_m=excluded.cache_write_1h_per_m,
                       cache_read_per_m=excluded.cache_read_per_m""",
                (r["model_prefix"].strip(), r["effective_from"].strip(), int(r["min_prompt_tokens"]),
                 float(r["in_per_m"]), float(r["out_per_m"]), float(r["cache_write_5m_per_m"]),
                 float(r["cache_write_1h_per_m"]), float(r["cache_read_per_m"])),
            )
            n += 1
    _cache.pop(id(conn), None)
    return n


def _rows(conn):
    entry = _cache.get(id(conn))
    rows = entry[1] if entry and entry[0] is conn else None
    if rows is None:
        rows = conn.execute(
            """SELECT price_id, model_prefix, effective_from, min_prompt_tokens, in_per_m, out_per_m,
                      cache_write_5m_per_m, cache_write_1h_per_m, cache_read_per_m FROM prices"""
        ).fetchall()
        if len(_cache) >= _CACHE_MAX:
            _cache.clear()
        _cache[id(conn)] = (conn, rows)
    return rows


_COLS = ("model_prefix", "effective_from", "min_prompt_tokens", "in_per_m", "out_per_m",
         "cache_write_5m_per_m", "cache_write_1h_per_m", "cache_read_per_m")


def file_rows() -> list:
    """Price rows straight from the CSV files (shipped, then overrides), shaped like the DB rows.
    Used when there is no SQLite. Later rows with the same key win; a bad override is skipped."""
    rows: dict = {}
    for path in (csv_path(), override_path()):
        if not os.path.exists(path):
            continue
        try:
            with open(path, newline="", encoding="utf-8") as f:
                parsed = [(r["model_prefix"].strip(), r["effective_from"].strip(), int(r["min_prompt_tokens"]),
                           *(float(r[c]) for c in _COLS[3:])) for r in csv.DictReader(f)]
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            if path == csv_path():
                raise
            continue
        for r in parsed:
            rows[r[:3]] = r
    return [(i, *r) for i, r in enumerate(rows.values(), 1)]


def lookup(conn, model: str | None, date: str | None, prompt_tokens: int = 0, rows=None):
    """Longest matching prefix, then latest effective_from <= date, then highest tier reached.
    `rows` (from file_rows) replaces the database table when given."""
    if not model:
        return None
    # Copilot reports ids like claude-sonnet-4.5; prices use dashes.
    m = model.lower().replace(".", "-")
    date = (date or "9999")[:10]
    best = None
    for r in (_rows(conn) if rows is None else rows):
        prefix = r[1]
        if not m.startswith(prefix) or m[len(prefix):len(prefix) + 1] not in _TERMINATORS:
            continue
        if r[2] > date or r[3] > prompt_tokens:
            continue
        key = (len(prefix), r[2], r[3])
        if best is None or key > best[0]:
            best = (key, r)
    return best[1] if best else None


def price_call(conn, model, ts, inp, out, cr, cw, cw1h=0, rows=None):
    """Returns (cost_usd, price_id); (None, None) for unknown models."""
    r = lookup(conn, model, ts, inp + cr + cw, rows)
    if r is None:
        return None, None
    _, _, _, _, p_in, p_out, p_cw5, p_cw1, p_cr = r
    cw1h = min(cw1h, cw)
    cost = (inp * p_in + out * p_out + (cw - cw1h) * p_cw5 + cw1h * p_cw1 + cr * p_cr) / 1e6
    return cost, r[0]
