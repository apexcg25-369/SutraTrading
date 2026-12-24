"""
SutraFlow Trading Desk — Commercial Release Packager & License Generator
Builds a sanitized, zero-secret, zero-personal-data distributable ZIP (Rule 5 & Rule 7).
Usage:
  python package_release.py                  -> Builds dist/SutraFlow_Trading_Desk_v2.8_BYOK.zip
  python package_release.py --gen-license PRO -> Mints a valid commercial license key
"""

import argparse
import os
import sys
import zipfile

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(BASE_DIR, "engine"))

from byok_vault import generate_license_key

VERSION = "v2.9_BYOK"
DIST_DIR = os.path.join(BASE_DIR, "dist")

INCLUDE_FILES = [
    "LAUNCH_SUTRAFLOW_DESK.bat",
    "START_TRADING_WEBHOOK_SERVER.bat",
    "requirements.txt",
    ".env.example",
    "tradingview_hud.html",
    "sutra_order_flow_tape.html",
    "sutra_ai_briefing.html",
    "docs/EULA_AND_DISCLAIMER.md",
    "docs/SUTRAFLOW_NIGHTLY_RESEARCH_LOOP_BLUEPRINT.md",
    "scripts/cron_example.txt",
    "scripts/setup_windows_tasks.ps1",
    "assets/sutra-logo.png",
    "assets/sutra_theme.css",
    "assets/gearbox.css",
    "assets/gearbox.js",
    "assets/ai_chat_panel.css",
    "assets/ai_chat_panel.js",
    "assets/manifest.json",
]

QUICKSTART_MD = """# SutraFlow Trading Desk (Sovereign BYOK Edition)

## Quick Start (60 Seconds)
1. Double-click **`LAUNCH_SUTRAFLOW_DESK.bat`**.
   - On first run, it automatically creates a local `.venv` and installs required packages.
   - Your browser opens automatically to `http://127.0.0.1:8787/`.
2. Click **`Vault` (Gear icon)** in the top-right bar to create your **AES-256-GCM Zero-Knowledge BYOK Vault**:
   - Enter your account email, a strong Master Passphrase (8+ chars), and optional License Key.
   - Acknowledge the Software Risk Disclaimer.
3. Paste your own API keys (Alpaca Paper/Live, IBKR, Tradovate, Webull, Groq/OpenAI, Massive, ntfy/Telegram) and click **`Test`** to verify live connectivity.

## Security Guarantee
- All API keys are encrypted locally using **AES-256-GCM + 600,000-round PBKDF2-HMAC-SHA256** (`cache/sutra_vault.enc`).
- Zero cloud custody: your broker keys never leave your computer.
- Export an encrypted backup anytime via **Vault -> Account & License -> Download Encrypted Backup**.

## TradingView Webhook Tunnel (Optional)
To receive external TradingView alerts into `http://127.0.0.1:8787/tv-webhook`, run:
```bash
cloudflared tunnel --url http://127.0.0.1:8787
```

## Legal Disclaimer
SutraFlow Trading Desk is self-hosted analytical and order-routing software only. It is not a registered investment advisor, CTA, or broker-dealer. Always test strategies in Paper mode before enabling live execution.
"""


def build_zip() -> str:
    os.makedirs(DIST_DIR, exist_ok=True)
    out_zip = os.path.join(DIST_DIR, f"SutraFlow_Trading_Desk_{VERSION}.zip")
    root_prefix = f"SutraFlow_Trading_Desk_{VERSION}"
    included = 0

    with zipfile.ZipFile(out_zip, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for rel in INCLUDE_FILES:
            full = os.path.join(BASE_DIR, rel.replace("/", os.sep))
            if os.path.exists(full):
                zf.write(full, f"{root_prefix}/{rel}")
                included += 1

        engine_dir = os.path.join(BASE_DIR, "engine")
        for fname in sorted(os.listdir(engine_dir)):
            if fname.endswith(".py"):
                full = os.path.join(engine_dir, fname)
                zf.write(full, f"{root_prefix}/engine/{fname}")
                included += 1

        zf.writestr(f"{root_prefix}/README_QUICKSTART.md", QUICKSTART_MD.strip() + "\n")
        included += 1

    size_kb = os.path.getsize(out_zip) / 1024.0
    print(f"[OK] Built sanitized commercial package: {out_zip}")
    print(f"[OK] Files bundled: {included} | Size: {size_kb:.1f} KB")
    print("[OK] Excluded: cache/*.db, cache/*.enc, logs/*, __pycache__/*, personal PDFs/reports")
    return out_zip


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="SutraFlow Commercial Release Packager")
    parser.add_argument("--gen-license", metavar="TIER", help="Mint a valid license key (PRO, DESK, FOUNDER, TRIAL)")
    args = parser.parse_args()
    if args.gen_license:
        print(generate_license_key(args.gen_license))
    else:
        build_zip()
