"""
SutraFlow v2.9 Nightly Research Store
Persists every research experiment (CANDIDATE, REJECTED, AUDIT_FLAGGED) to prevent
selection bias and track total trial count.

Primary backend: DuckDB at cache/research_log.duckdb
Fallback backend: SQLite at cache/research_log.db (when duckdb is not installed)
"""

from __future__ import annotations

import json
import os
import sqlite3
from datetime import datetime, timezone
from typing import Any

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CACHE_DIR = os.path.join(BASE_DIR, "cache")
DUCKDB_PATH = os.path.join(CACHE_DIR, "research_log.duckdb")
SQLITE_PATH = os.path.join(CACHE_DIR, "research_log.db")

try:
    import duckdb  # type: ignore

    _HAS_DUCKDB = True
except ImportError:
    duckdb = None
    _HAS_DUCKDB = False

SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS experiments (
    experiment_id       VARCHAR PRIMARY KEY,
    run_timestamp       TIMESTAMP,
    trial_number        INTEGER,
    bot_or_hypothesis   VARCHAR,
    symbol              VARCHAR,
    timeframe           VARCHAR,
    params_json         VARCHAR,
    in_sample_start     DATE,
    in_sample_end       DATE,
    oos_start           DATE,
    oos_end             DATE,
    is_trades           INTEGER,
    is_profit_factor    DOUBLE,
    is_win_rate         DOUBLE,
    is_max_dd           DOUBLE,
    oos_trades          INTEGER,
    oos_profit_factor   DOUBLE,
    oos_win_rate        DOUBLE,
    oos_expectancy      DOUBLE,
    oos_max_dd          DOUBLE,
    fees_slippage_bps   DOUBLE,
    status              VARCHAR,
    rejection_reason    VARCHAR,
    llm_audit_notes     VARCHAR
);
"""

COLUMNS = [
    "experiment_id",
    "run_timestamp",
    "trial_number",
    "bot_or_hypothesis",
    "symbol",
    "timeframe",
    "params_json",
    "in_sample_start",
    "in_sample_end",
    "oos_start",
    "oos_end",
    "is_trades",
    "is_profit_factor",
    "is_win_rate",
    "is_max_dd",
    "oos_trades",
    "oos_profit_factor",
    "oos_win_rate",
    "oos_expectancy",
    "oos_max_dd",
    "fees_slippage_bps",
    "status",
    "rejection_reason",
    "llm_audit_notes",
]


def get_backend_info() -> dict[str, Any]:
    return {
        "backend": "duckdb" if _HAS_DUCKDB else "sqlite_fallback",
        "path": DUCKDB_PATH if _HAS_DUCKDB else SQLITE_PATH,
        "duckdb_installed": _HAS_DUCKDB,
    }


def _connect():
    os.makedirs(CACHE_DIR, exist_ok=True)
    if _HAS_DUCKDB:
        conn = duckdb.connect(DUCKDB_PATH)
        conn.execute(SCHEMA_SQL)
        return conn, "duckdb"
    conn = sqlite3.connect(SQLITE_PATH)
    conn.execute(SCHEMA_SQL.replace("DOUBLE", "REAL"))
    return conn, "sqlite"


def next_trial_number() -> int:
    conn, kind = _connect()
    try:
        row = conn.execute("SELECT COALESCE(MAX(trial_number), 0) FROM experiments").fetchone()
        return int(row[0] or 0) + 1
    finally:
        conn.close()


def log_experiment(record: dict[str, Any]) -> str:
    """Insert or replace one experiment row and return its experiment_id."""
    conn, kind = _connect()
    try:
        params = record.get("params")
        params_json = record.get("params_json") or json.dumps(params or {}, sort_keys=True)
        ts = record.get("run_timestamp") or datetime.now(timezone.utc).replace(tzinfo=None).isoformat(sep=" ", timespec="seconds")
        exp_id = str(record["experiment_id"])

        row = {
            "experiment_id": exp_id,
            "run_timestamp": ts,
            "trial_number": int(record.get("trial_number", 0)),
            "bot_or_hypothesis": str(record.get("bot_or_hypothesis", "")),
            "symbol": str(record.get("symbol", "")).upper(),
            "timeframe": str(record.get("timeframe", "1D")),
            "params_json": params_json,
            "in_sample_start": record.get("in_sample_start"),
            "in_sample_end": record.get("in_sample_end"),
            "oos_start": record.get("oos_start"),
            "oos_end": record.get("oos_end"),
            "is_trades": int(record.get("is_trades", 0)),
            "is_profit_factor": float(record.get("is_profit_factor", 0.0)),
            "is_win_rate": float(record.get("is_win_rate", 0.0)),
            "is_max_dd": float(record.get("is_max_dd", 0.0)),
            "oos_trades": int(record.get("oos_trades", 0)),
            "oos_profit_factor": float(record.get("oos_profit_factor", 0.0)),
            "oos_win_rate": float(record.get("oos_win_rate", 0.0)),
            "oos_expectancy": float(record.get("oos_expectancy", 0.0)),
            "oos_max_dd": float(record.get("oos_max_dd", 0.0)),
            "fees_slippage_bps": float(record.get("fees_slippage_bps", 5.0)),
            "status": str(record.get("status", "REJECTED")),
            "rejection_reason": str(record.get("rejection_reason", "")),
            "llm_audit_notes": str(record.get("llm_audit_notes", "")),
        }

        placeholders = ", ".join(["?"] * len(COLUMNS))
        col_sql = ", ".join(COLUMNS)
        verb = "INSERT OR REPLACE"
        values = [row[c] for c in COLUMNS]
        conn.execute(f"{verb} INTO experiments ({col_sql}) VALUES ({placeholders})", values)
        if kind == "sqlite":
            conn.commit()
        return exp_id
    finally:
        conn.close()


def get_recent_experiments(limit: int = 25) -> list[dict[str, Any]]:
    conn, _ = _connect()
    try:
        col_sql = ", ".join(COLUMNS)
        rows = conn.execute(
            f"SELECT {col_sql} FROM experiments ORDER BY run_timestamp DESC LIMIT ?",
            [int(limit)],
        ).fetchall()
        return [dict(zip(COLUMNS, r)) for r in rows]
    finally:
        conn.close()


def get_overnight_summary(hours: int = 24) -> dict[str, Any]:
    """Summarize experiments logged in the last N hours for the Morning Digest."""
    rows = get_recent_experiments(limit=200)
    cutoff = datetime.now(timezone.utc).replace(tzinfo=None).timestamp() - (hours * 3600)
    recent: list[dict[str, Any]] = []
    for r in rows:
        raw_ts = r.get("run_timestamp")
        try:
            if isinstance(raw_ts, datetime):
                ts = raw_ts.timestamp()
            else:
                ts = datetime.fromisoformat(str(raw_ts).replace("Z", "")).timestamp()
            if ts >= cutoff:
                recent.append(r)
        except Exception:
            recent.append(r)

    candidates = [r for r in recent if r.get("status") == "CANDIDATE"]
    rejected = [r for r in recent if r.get("status") == "REJECTED"]
    flagged = [r for r in recent if r.get("status") == "AUDIT_FLAGGED"]
    top = max(candidates, key=lambda x: (float(x.get("oos_profit_factor") or 0), float(x.get("oos_expectancy") or 0)), default=None)

    return {
        "backend": get_backend_info()["backend"],
        "total": len(recent),
        "candidates": len(candidates),
        "rejected": len(rejected),
        "flagged": len(flagged),
        "top_candidate": top,
    }


if __name__ == "__main__":
    info = get_backend_info()
    print(f"[OK] Research store initialized: {info}")
