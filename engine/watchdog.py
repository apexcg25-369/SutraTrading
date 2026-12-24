"""
SutraFlow v2.9 Heartbeat Watchdog (Dead-Man's Switch)
Monitors:
1. Local cockpit server health (http://127.0.0.1:8787/)
2. Nightly research watchlist freshness (cache/watchlist_state.json)

Fires a high-priority ntfy.sh / Telegram alert if a check fails (with dedupe).

Usage:
  python engine/watchdog.py --once --dry-run
  python engine/watchdog.py --interval 60
"""

from __future__ import annotations

import argparse
import json
import os
import time
import urllib.request
from datetime import datetime, timezone

from alert_dispatcher import _mark_alerted, _was_alerted, send_ntfy_push, send_telegram_alert

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
WATCHLIST_STATE_PATH = os.path.join(BASE_DIR, "cache", "watchlist_state.json")
DEFAULT_HEALTH_URL = "http://127.0.0.1:8787/"


def check_health(health_url: str = DEFAULT_HEALTH_URL, max_state_age_hours: float = 36.0) -> dict:
    issues: list[str] = []
    server_ok = False
    try:
        with urllib.request.urlopen(health_url, timeout=4) as resp:
            server_ok = 200 <= resp.status < 500
    except Exception as exc:
        issues.append(f"Server unreachable ({health_url}): {exc}")

    state_ok = False
    state_age_h = None
    if os.path.exists(WATCHLIST_STATE_PATH):
        try:
            with open(WATCHLIST_STATE_PATH, "r", encoding="utf-8") as fh:
                data = json.load(fh)
            updated = datetime.fromisoformat(str(data.get("updated_at", "")).replace("Z", "+00:00"))
            state_age_h = round((datetime.now(timezone.utc) - updated).total_seconds() / 3600.0, 1)
            state_ok = state_age_h <= max_state_age_hours
            if not state_ok:
                issues.append(f"watchlist_state.json is stale ({state_age_h}h > {max_state_age_hours}h)")
        except Exception as exc:
            issues.append(f"watchlist_state.json unreadable: {exc}")
    else:
        issues.append("watchlist_state.json missing (run research_loop.py)")

    return {
        "ok": server_ok and state_ok,
        "server_ok": server_ok,
        "state_ok": state_ok,
        "state_age_hours": state_age_h,
        "issues": issues,
        "checked_at": datetime.now(timezone.utc).isoformat(),
    }


def _notify_issues(issues: list[str], dry_run: bool = False) -> None:
    if not issues or dry_run:
        return
    hour_bucket = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H")
    key = f"watchdog:{hour_bucket}:{'|'.join(sorted(issues))[:80]}"
    if _was_alerted(key):
        return
    msg = "SutraFlow Watchdog Alert:\n- " + "\n- ".join(issues)
    res = send_ntfy_push("SutraFlow Watchdog ALERT", msg, priority="urgent")
    if not res.get("ok"):
        res = send_telegram_alert(msg)
    if res.get("ok"):
        _mark_alerted(key)


def main() -> None:
    parser = argparse.ArgumentParser(description="SutraFlow v2.9 Heartbeat Watchdog")
    parser.add_argument("--url", default=DEFAULT_HEALTH_URL, help="Server health URL")
    parser.add_argument("--max-age-hours", type=float, default=36.0, help="Max allowed watchlist_state.json age")
    parser.add_argument("--interval", type=int, default=60, help="Polling interval in seconds")
    parser.add_argument("--once", action="store_true", help="Run a single check and exit")
    parser.add_argument("--dry-run", action="store_true", help="Do not send push notifications")
    args = parser.parse_args()

    while True:
        res = check_health(args.url, max_state_age_hours=args.max_age_hours)
        print(json.dumps(res))
        if not res["ok"]:
            _notify_issues(res["issues"], dry_run=args.dry_run)
        if args.once:
            break
        time.sleep(max(10, args.interval))


if __name__ == "__main__":
    main()
