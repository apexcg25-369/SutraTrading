"""
SutraFlow Phone Alert Dispatcher (ntfy.sh Push + Telegram Bot)
Includes SQLite deduplication so each unusual contract alerts only once.
"""

import json
import os
import sqlite3
import subprocess
import urllib.request
from datetime import date

from env_loader import ensure_env_loaded

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CACHE_DB = os.path.join(BASE_DIR, "cache", "market_cache.db")
os.makedirs(os.path.dirname(CACHE_DB), exist_ok=True)


def _get_env(name: str, default: str = "") -> str:
    """Cross-platform env lookup (.env -> process env -> optional Windows User env)."""
    ensure_env_loaded()
    val = os.environ.get(name)
    if not val and os.name == "nt":
        try:
            val = subprocess.check_output(
                ["powershell", "-NoProfile", "-Command", f'[Environment]::GetEnvironmentVariable("{name}", "User")'],
                text=True,
            ).strip()
        except Exception:
            val = ""
    return val or default


def _was_alerted(alert_key: str) -> bool:
    conn = sqlite3.connect(CACHE_DB)
    conn.execute("CREATE TABLE IF NOT EXISTS sent_alerts (alert_key TEXT PRIMARY KEY, sent_date TEXT NOT NULL)")
    cur = conn.execute("SELECT 1 FROM sent_alerts WHERE alert_key=?", (alert_key,))
    found = cur.fetchone() is not None
    conn.close()
    return found


def _mark_alerted(alert_key: str):
    conn = sqlite3.connect(CACHE_DB)
    conn.execute("CREATE TABLE IF NOT EXISTS sent_alerts (alert_key TEXT PRIMARY KEY, sent_date TEXT NOT NULL)")
    conn.execute("INSERT OR REPLACE INTO sent_alerts (alert_key, sent_date) VALUES (?,?)", (alert_key, date.today().isoformat()))
    conn.commit()
    conn.close()


def send_ntfy_push(title: str, message: str, topic: str = "", priority: str = "high") -> dict:
    tpc = (topic or _get_env("NTFY_TOPIC")).strip()
    if not tpc:
        return {"ok": False, "error": "No NTFY_TOPIC configured."}
    req = urllib.request.Request(
        f"https://ntfy.sh/{tpc}",
        data=message.encode("utf-8"),
        method="POST",
        headers={"Title": title, "Priority": priority, "Tags": "chart_with_upwards_trend"},
    )
    with urllib.request.urlopen(req, timeout=8) as r:
        return {"ok": True, "provider": "ntfy.sh", "topic": tpc, "status": r.status}


def send_telegram_alert(message: str) -> dict:
    token = _get_env("TELEGRAM_BOT_TOKEN")
    chat_id = _get_env("TELEGRAM_CHAT_ID")
    if not token or not chat_id:
        return {"ok": False, "error": "Missing TELEGRAM_BOT_TOKEN or TELEGRAM_CHAT_ID."}
    payload = json.dumps({"chat_id": chat_id, "text": message, "parse_mode": "Markdown"}).encode("utf-8")
    req = urllib.request.Request(
        f"https://api.telegram.org/bot{token}/sendMessage",
        data=payload,
        method="POST",
        headers={"Content-Type": "application/json"},
    )
    with urllib.request.urlopen(req, timeout=8) as r:
        return {"ok": True, "provider": "telegram", "status": r.status}


def dispatch_flow_alerts(tape: list[dict], topic: str = "", min_notional: float = 500_000.0, min_vol_oi: float = 3.0) -> list[dict]:
    """Send deduplicated phone push alerts for high-conviction unusual option flow."""
    tpc = (topic or _get_env("NTFY_TOPIC")).strip()
    has_tg = bool(_get_env("TELEGRAM_BOT_TOKEN") and _get_env("TELEGRAM_CHAT_ID"))
    if not tpc and not has_tg:
        return []

    sent = []
    for item in tape:
        if item.get("kind") != "OPT":
            continue
        notional = float(item.get("notional") or 0)
        vol_oi = float(item.get("vol_oi") or 0)
        if notional < min_notional or vol_oi < min_vol_oi:
            continue
        key = f"{date.today().isoformat()}:{item['ticker']}:{item['side']}:{item['exp_or_time']}:{item['strike_or_px']}"
        if _was_alerted(key):
            continue

        title = f"SutraFlow {item['ticker']} {item['side']} ({vol_oi:.1f}x Vol/OI)"
        msg = f"{item['ticker']} {item['side']} | Exp {item['exp_or_time']} | {item['strike_or_px']} | Est ${notional:,.0f} | Vol/OI {vol_oi}x"
        res = send_ntfy_push(title, msg, topic=tpc) if tpc else send_telegram_alert(msg)
        if res.get("ok"):
            _mark_alerted(key)
            sent.append({"key": key, "res": res})
    return sent
