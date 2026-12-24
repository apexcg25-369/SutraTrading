# SutraFlow Trading Desk: System Architecture & Master TODO

**Vault Location:** `G:\My Drive\.GENIEFLOW_MASTER\01_TRADING\`  
**Live Local Server:** `http://127.0.0.1:8787/` (`ThreadingHTTPServer` — `engine/tv_webhook_server.py`)  
**Current Version:** `v2.8 BYOK` (live) → `v2.9 Nightly Research Loop` (blueprinted)  
**Last Updated:** December 23, 2026

> **Key Companion Docs**
> - [`docs/COMMERCIAL_READINESS_AUDIT.md`](docs/COMMERCIAL_READINESS_AUDIT.md) — P0/P1/P2 audit before selling as a commercial service
> - [`docs/SUTRAFLOW_NIGHTLY_RESEARCH_LOOP_BLUEPRINT.md`](docs/SUTRAFLOW_NIGHTLY_RESEARCH_LOOP_BLUEPRINT.md) — `v2.9` Nightly Research Loop & Morning Digest spec
> - [`SUTRA_ORDER_FLOW_ROADMAP.md`](SUTRA_ORDER_FLOW_ROADMAP.md) — Order flow & paid data upgrade roadmap
> - [`SESSION_HANDOFF_12.07.2026.md`](SESSION_HANDOFF_12.07.2026.md) — `v2.8` build notes *(do not commit to Git; contains founder info)*

---

## 1. System Architecture (`v2.8` Live + `v2.9` Planned Add-on)

```mermaid
flowchart TD
    UI1["Main Cockpit (tradingview_hud.html)<br/>Dual Chart + Drawing Engine + Pinned Drag TP/SL + Dock Resizer"] <-->|BroadcastChannel| UI2["Pop-Out Dock (?popout=1)<br/>Positions | Orders | Flow | Waves | History"]
    UI1 <--> HTTP["Multi-Threaded Server (:8787)<br/>engine/tv_webhook_server.py"]
    UI3["Order Flow Tape (/flow-tape)<br/>Breadth (SPY/QQQ/IWM/DIA/SMH + 11 Sectors)"] <--> HTTP
    UI4["AI Desk Briefing (/ai-report)<br/>+ Right Split-Panel AI Co-Pilot (ai_chat_copilot.py)"] <--> HTTP
    UI5["Vault & Login Gate (gearbox.js)<br/>AES-256-GCM BYOK + Multi-Tenant Isolation"] <--> HTTP

    HTTP --> VAULT["Security & Auth Layer (v2.8)<br/>byok_vault.py + master_auth.py + env_loader.py<br/>supabase_sync.py (Zero-Knowledge RLS)"]
    HTTP --> MKT["Market, Flow & Breadth Engine<br/>sutra_market_engine.py + gex_engine.py + sector_breadth.py<br/>Extended-Hours 5s Ticks + 1-Call Breadth (60s TTL)"]
    HTTP --> TA["Pattern, OB & Seasonality Scanners<br/>technical_scanner.py + order_blocks.py + seasonality.py"]
    HTTP --> AI["Multi-LLM Router & Analyst (v2.8)<br/>llm_router.py + ai_analyst.py + agent_desk.py<br/>ai_feed_worker.py + news_and_catalysts.py"]
    HTTP --> AUTO["Auto-Trader & Bot Fleet<br/>auto_trader.py + bot_fleet.py (5 Bots)<br/>bot_overlays.py (AI Gatekeeper + Auto-BE + VWAP)"]
    HTTP --> RISK["Session Risk Guard (cache/market_cache.db)<br/>DLL Auto-Flatten + Lockout + Trade Journal"]

    AUTO --> ROUTER["Unified Multi-Broker Router (broker_bridge.py)<br/>Single-Position OCO Consolidation"]
    HTTP --> ROUTER
    ROUTER --> B1["Alpaca Paper (LIVE)"]
    ROUTER --> B2["IBKR TWS/Gateway (broker_ibkr.py)"]
    ROUTER --> B3["Tradovate Futures (broker_tradovate.py)"]
    ROUTER --> B4["Webull OpenAPI (broker_webull.py)"]

    subgraph V29["v2.9 Planned — Air-Gapped Nightly Research Loop"]
        RL["engine/research_loop.py<br/>(NO broker_bridge import)"] -->|read-only OHLCV| RISK
        RL --> RDB["engine/research_store.py<br/>(cache/research_log.duckdb)"]
        RL --> AI
        MD["engine/morning_digest.py<br/>(06:00 PT Digest)"] --> RDB
        MD --> ALERTS["alert_dispatcher.py (ntfy.sh / Telegram)"]
    end
```

### Core Engineering Guarantees
- **Unified Single-Position Consolidation (`broker_bridge.py` & `broker_ibkr.py`):** Scaling/averaging into an open position cancels fragmented TP/SL legs and attaches **1 unified OCO** covering 100% of shares. Opposite-direction orders auto-flatten before entering the new bracket.
- **5-Point Bot Fleet Hardening (`bot_fleet.py` + `bot_overlays.py`):** Hard `20%` equity notional cap, intraday VWAP + 20-EMA trend gate, `SPY`/`QQQ` correlation guard, tightened signal quality (Bot 1–5), and 4 global safety rails (DLL lockout, max open positions, no duplicate symbol, 30-min signal dedupe).
- **Zero-Knowledge Local Vault (`byok_vault.py`):** AES-256-GCM + 600,000-round PBKDF2-HMAC-SHA256 (`cache/sutra_vault.enc` and per-user `cache/vaults/<hash>.enc`).
- **v2.9 Research Isolation:** `research_loop.py` has **zero execution authority** — read-only OHLCV from `cache/market_cache.db`, dedicated `cache/research_log.duckdb`, deterministic math, skeptical LLM audit via `llm_router.py`.

---

## 2. Completed Milestones

### v2.7 — Cockpit, Charting, Breadth & Bot Fleet (Dec 1, 2026)
- [x] Multi-threaded `:8787` server with SQLite-persisted `RISK_STATE` and TTL caches
- [x] Dual-mode Chart (`TV Chart` + `Lightweight Charts` Bracket Chart) with pinned drag TP/SL handles, `Auto-Sync: OFF/ON`, Full Screen, collapsible bars, and full Drawing Engine (with OHLC Magnet)
- [x] Dual-Monitor `BroadcastChannel('sutraflow_cockpit')` sync (`?popout=1`)
- [x] Order Flow Tape (`/flow-tape`) with `SPY/QQQ/IWM/DIA/SMH` + 11 SPDR sectors and auto-synced Ticker Drill-Down
- [x] Bot Fleet (Bots 1–5) + AI Pre-Trade Gatekeeper + Auto-Breakeven Trailing Stop
- [x] Multi-Broker Router (`ALPACA_PAPER` connected; `IBKR`, `TRADOVATE`, `WEBULL` implemented)
- [x] 5-Yr Seasonality Overlay + 5m Order Blocks + Live Order-Flow Tape + Windows SSL Yahoo Options client

### v2.8 — Sovereign BYOK, AI Co-Pilot & Commercial Packaging (Dec 7–8, 2026)
- [x] Encrypted BYOK Vault & Login Gate (`engine/byok_vault.py`, `assets/gearbox.css`, `assets/gearbox.js`)
- [x] Multi-tenant vault isolation (`engine/master_auth.py`)
- [x] Right Split-Panel AI Co-Pilot (`engine/ai_chat_copilot.py`, `assets/ai_chat_panel.css`, `assets/ai_chat_panel.js`)
- [x] Multi-LLM Router (`engine/llm_router.py`), `.env` loader (`engine/env_loader.py`), and `engine/agent_desk.py`
- [x] Live Extended-Hours Bracket Chart (5s tick + Pre/After-Hours) & Resizable Bottom Dock (`#dockResizer`)
- [x] Supabase Zero-Knowledge Schema (`supabase/schema.sql`) & Sync Client (`engine/supabase_sync.py`)
- [x] Commercial Packager (`package_release.py`) and strict `.gitignore`

---

## 3. Master TODO (Prioritized for Commercial Launch)

### P0 — Sell-as-a-Service Blockers (See `docs/COMMERCIAL_READINESS_AUDIT.md`)
- [x] **Remove hardcoded master email** from `engine/master_auth.py`, `engine/supabase_sync.py`, and `engine/sutra_market_engine.py`.
- [x] **Replace client-side license checksum** (`engine/byok_vault.py`) with `SUTRA_LICENSE_SECRET` HMAC + server-side `redeem_sutra_license` Supabase RPC hook.
- [x] **Lock down `supabase/schema.sql` `UPDATE`/`INSERT` triggers** on `sutra_profiles` so users cannot self-promote `role` or `license_tier`.
- [x] **Remove `SUPABASE_SERVICE_ROLE_KEY`** from `.env.example` and client-side `engine/supabase_sync.py` (keep strictly server-side).
- [x] **Keep founder handoff notes out of Git** (`SESSION_HANDOFF_*.md` added to `.gitignore`).
- [ ] **Review git diff & push `main`** to `apexcg25-369/SutraTrading.git`.
- [x] **Add EULA / Terms / non-RIA disclaimer** ([`docs/EULA_AND_DISCLAIMER.md`](docs/EULA_AND_DISCLAIMER.md)) and bundle into release ZIP.
- [x] **Rebuild sanitized release ZIP:** `dist/SutraFlow_Trading_Desk_v2.9_BYOK.zip` (50 files, 242.3 KB, P0 fixes + EULA + v2.9 research loop + scheduling scripts).

### P1 — `v2.9` Nightly Research Loop & Morning Digest
- [x] Add `duckdb>=1.0.0` to `requirements.txt` (install when setting up fresh `.venv`).
- [x] Add `engine/research_store.py` managing **`cache/research_log.duckdb`** (with SQLite fallback at `cache/research_log.db` when `duckdb` isn't installed).
- [x] Implement `engine/research_loop.py` (strict read-only `mode=ro` on `cache/market_cache.db`, zero `broker_bridge` import) + first **Bot 3 proxy 8-ticker sweep** run and verified (prefers `ohlcv_5m`, falls back to `1D`).
- [x] Switch `engine/alert_dispatcher.py` env lookup to `engine/env_loader.py` for Linux/Ubuntu compatibility.
- [x] Implement `engine/morning_digest.py` (`06:00 PT` via `ntfy.sh` / Telegram) with pre-market/prior-close labels — dry-run verified against real FIFO journal & breadth data.
- [x] **Backfill 90 days of 5m intraday bars** (`engine/backfill_5m.py` -> **41,014 Alpaca IEX bars** across 8 tickers in `ohlcv_5m`) and run full 5m Bot 3 VWAP+EMA+Session+Walk-Forward+Cliff sweep (**`SITM` → `SEEK_APPROVAL` at `1.84` OOS PF, `WF=2/3`, `Cliff=OK`**; rest `PAUSED`).
- [x] **Add auto-gating watchlist state** (`cache/watchlist_state.json`) wired into `morning_digest.py`.
- [x] **Add heartbeat watchdog** (`engine/watchdog.py` — dead-man's switch for `:8787` + `watchlist_state.json` freshness).
- [x] Add scheduling scripts (`scripts/cron_example.txt`, `scripts/setup_windows_tasks.ps1`).
- [ ] Run `scripts/setup_windows_tasks.ps1` (or install `scripts/cron_example.txt`) after setting `NTFY_TOPIC` / Telegram keys.

### P2 — Strategy, Infrastructure & Live Broker Activation
- [ ] **Supabase Setup:** Apply hardened `supabase/schema.sql` in Supabase SQL Editor.
- [ ] **Broker Live Credentials Activation (User Action):**
  - [ ] Enable IBKR TWS/Gateway API Socket (`7497` Paper / `7496` Live) and click `↻ Test All`
  - [ ] Add `TRADOVATE_USER`, `TRADOVATE_PASS`, `TRADOVATE_CID`, `TRADOVATE_SEC` when ready for Futures
  - [ ] Add `WEBULL_APP_KEY`, `WEBULL_APP_SECRET` after `developer.webull.com` approval
- [ ] **RTX 4090 Home Training Sync (Optional):** Fold latest trading `.md` notes into `sutraflow_universal_dataset.jsonl`.

### P3 — Paid Data Upgrades (Future)
- [ ] OPRA tick sweeps (Stage 4) + IBKR Nasdaq TotalView L2 DOM / Databento L3 MBO (Stage 5) to overcome Alpaca IEX's ~2–3% US equity volume coverage.
