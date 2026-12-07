# SutraFlow Order Flow Engine: Institutional Roadmap

**Location:** `I:\My Drive\.GENIEFLOW_MASTER\01_TRADING\` (Mirrored to `H:\.genieflowai.brain\01_TRADING\`)  
**Date:** December 1, 2026

---

## Stage 1: Dealer GEX (Gamma Exposure), Breadth Switching & Ticker Drill-Down (`gex_engine.py`, `sector_breadth.py`) — ✅ LIVE
- Compute Black-Scholes Gamma × Open Interest × 100 across all active strikes for `SPY`, `QQQ`, `NVDA`, `SITM`, `AVGO`, `AMD`, and any drilled-down ticker.
- Display **Call Wall (Resistance)**, **Put Wall (Support)**, **Zero-Gamma Flip Level**, and **Max Pain** directly on the Flow Tape & Main Cockpit (`/api/gex`).
- **Interactive Market & Sector Breadth (`sector_breadth.py`):** 1-call batched Alpaca IEX snapshot (`60s` TTL) covering **`SPY`**, **`QQQ`**, **`IWM (Russell 2000)`**, **`DIA (Dow Jones)`**, **`SMH`**, and all 11 S&P 500 sectors, with click-to-switch Drill-Down and **`Scan <ETF> Leaders`**.
- **Auto-Sync Ticker Drill-Down (`sutra_order_flow_tape.html`):** Syncs with `Ticker:` filter, row clicks, breadth tiles, and `⚡ GEX Walls` to display live per-ticker Flow Split, GEX, 5m Order Blocks, Active Wave Setups, 5Y Seasonality, and News/Catalysts.

## Stage 2: 1-Click "Trade This Flow" → Alpaca Paper OCO Bracket — ✅ LIVE
- **`Trade`** button on every Flow Tape row jumps to the Main Cockpit (`/`), loads the ticker on TradingView, runs `Scan`, and pre-populates an **Alpaca Paper OCO Bracket** (`BUY`/`SELL` + Stop-Loss + Take-Profit).
- **Pseudo-Live Stream Converter (`/api/live-tape`):** Polls Alpaca IEX latest trades + bid/ask quotes every 4s (`AT ASK` / `AT BID` aggressor classification) and diffs options contract volume every 18s (`ΔVol > 0`) to flash new timestamped prints at the top of `sutra_order_flow_tape.html`.

## Stage 3: Instant Phone Alerts (`alert_dispatcher.py`) — ✅ LIVE
Three clean options (recommended: **`ntfy.sh`** first):
1. **`ntfy.sh` Push (Free, 60-Second Setup):** Install the free `ntfy` app on iOS/Android, subscribe to a private topic, and Python fires `POST https://ntfy.sh/<topic>` with priority + ticker + strike + `Vol/OI` + notional `$` in <1 second.
2. **Telegram Bot (Free, Rich Formatting):** Store `TELEGRAM_BOT_TOKEN` and `TELEGRAM_CHAT_ID` in Windows User Env; sends formatted Markdown flow alerts + GEX levels.
3. **Twilio SMS (Optional):** Carrier SMS fallback if preferred over push.
- **Anti-Spam Deduplication:** Cache alerted contract IDs in SQLite (`market_cache.db`) so each contract alerts only once per threshold breach (e.g., `Notional ≥ $500K` and `Vol/OI ≥ 3.0x`).

## Stage 3.5: Multi-Broker Execution & Unified Single-Position OCO — ✅ LIVE
- **Multi-Broker Router (`broker_bridge.py`):** Supports **Alpaca Paper**, **Interactive Brokers (`broker_ibkr.py` via `ib_async :7497/:7496`)**, **Tradovate Futures (`broker_tradovate.py` `/order/placeOSO`)**, and **Webull OpenAPI (`broker_webull.py`)**, with live `/api/brokers` health checks.
- **Unified Single-Position Consolidation:** Scaling/averaging into an open position wipes fragmented TP/SL legs and replaces them with **1 unified OCO** controlling 100% of total shares.
- **Pinned Drag-on-Chart TP/SL + `Auto-Sync: OFF/ON`:** Handles stay pinned on-screen during zoom/pan with optional instant drag-to-broker updates.

## Stage 3.6: Auto-Trader & Multi-Strategy Bot Fleet — ✅ CORE LIVE / 🚧 FLEET NEXT
- **Core Auto-Trader (`auto_trader.py`) — ✅ LIVE:** Supports `ALERT_CONFIRM` (Top Cockpit Banner + 1-Click `TAKE POSITION (OCO)`) and `FULL_AUTO` Paper Autonomy with 4 hard safety rails (Session Lockout/DLL, Max Positions, No Duplicate Symbol, 30m Dedupe).
- **Bot Fleet Expansion — 🚧 TODO (see [TRADING_ARCHITECTURE_AND_TODO.md](./TRADING_ARCHITECTURE_AND_TODO.md)):** Multi-bot runner (`bot_fleet.py`) with per-bot `SEEK_APPROVAL` / `FULL_AUTO` switches, GEX Wall Bounce Bot, Order-Flow Tilt Spike Bot, AI Pre-Trade Gatekeeper, and Auto-Breakeven Trailing Stop.

## Stage 4: True Tick-by-Tick OPRA Sweep & Aggressor Side (Planned Paid Feed)
- Upgrade from `yfinance` snapshot volume/OI to live OPRA tick data (**Massive/Polygon Options Starter `~$29/mo`**, **Tradier**, or **ThetaData `~$40/mo`**) to detect **Bought at Ask** vs. **Sold at Bid** and multi-exchange **SWEEP** vs. **BLOCK** prints.

## Stage 5: Level 2 DOM, Level 3 MBO & Composite Institutional Stack (Planned Paid Feed)
*(Note: Exchanges stop at Level 3 MBO; "Level 4" is a composite stack combining L2/L3 depth + OPRA sweeps + Dark Pool + Dealer GEX.)*
- **Level 2 (Market Depth / DOM — Market-by-Price):** Connect **Interactive Brokers (`IBKR`) + Nasdaq TotalView (`~$16.50/mo` non-pro)** via `ib_insync` (hooks already in `broker_bridge.py`) to render a live DOM Ladder & Liquidity Walls panel in `tradingview_hud.html`.
- **Level 3 (MBO — Market-by-Order / Individual Order IDs):** Connect **Databento** (`databento.com`, Python SDK `databento`) for true **Nasdaq TotalView ITCH (Level 3 MBO)** and **CME Futures MBO** to render institutional liquidity heatmaps and queue-position tracking.
- **Composite Institutional ("Level 4") Stack:** Unify **Level 2/3 DOM** + **Stage 4 OPRA Sweeps** + **Dark Pool/ATS Prints** + **Stage 1 Dealer GEX Walls (`gex_engine.py`)** on one live SutraFlow Cockpit.
