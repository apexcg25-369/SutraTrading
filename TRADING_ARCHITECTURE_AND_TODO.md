# SutraFlow Trading Desk: System Architecture & Active TODO

**Vault Location:** `I:\My Drive\.GENIEFLOW_MASTER\01_TRADING\`  
**Live Local Server:** `http://127.0.0.1:8787/` (`ThreadingHTTPServer` — `engine/tv_webhook_server.py`)  
**Last Updated:** December 1, 2026

---

## 1. Live System Architecture (v2.7 — Interactive Charting, Breadth Switching & Multi-Broker)

```mermaid
flowchart TD
    UI1["Main Cockpit (tradingview_hud.html)<br/>Dual Chart + Drawing Engine (Rays, Shapes, OHLC Magnet, Line Adjust)<br/>Pinned Drag TP/SL + Auto-Sync + Full Screen + Collapsible Bars"] <-->|BroadcastChannel| UI2["Pop-Out Dock (?popout=1)<br/>Positions | Orders | Flow (% Split) | Waves | History"]
    UI1 <--> HTTP["Multi-Threaded Server (:8787)<br/>engine/tv_webhook_server.py"]
    UI3["Order Flow Tape (/flow-tape)<br/>Interactive Sector/Index Breadth (SPY/QQQ/IWM/DIA)<br/>Auto-Sync Ticker Drill-Down (Flow, GEX, OB, TA, News, Seasonality)"] <--> HTTP
    UI4["AI Desk Briefing (/ai-report)"] <--> HTTP

    HTTP --> MKT["Market, Flow & Breadth Engine<br/>sutra_market_engine.py + gex_engine.py + sector_breadth.py<br/>Alpaca IEX 4s Prints + Candles + GEX Walls + 1-Call Breadth (60s TTL)"]
    HTTP --> TA["Pattern, OB & Seasonality Scanners<br/>technical_scanner.py + order_blocks.py + seasonality.py<br/>ABC Waves (AB=CD) | H&S | 5m Order Blocks | 5Y Seasonality"]
    HTTP --> AI["AI Co-Pilot & Groq Analyst<br/>ai_analyst.py (openai/gpt-oss-120b)<br/>ai_feed_worker.py + news_and_catalysts.py"]
    HTTP --> AUTO["Auto-Trader & Bot Fleet<br/>auto_trader.py + bot_fleet.py (5 Bots)<br/>bot_overlays.py (AI Gatekeeper + Auto-BE + VWAP)"]
    HTTP --> RISK["Session Risk Guard (SQLite)<br/>DLL Auto-Flatten + Lockout + Journal"]

    AUTO --> ROUTER["Unified Multi-Broker Router<br/>broker_bridge.py<br/>Single-Position OCO Consolidation"]
    HTTP --> ROUTER
    ROUTER --> B1["Alpaca Paper (LIVE)<br/>Native OCO & Bracket"]
    ROUTER --> B2["IBKR TWS/Gateway<br/>broker_ibkr.py (ib_async :7497/:7496)"]
    ROUTER --> B3["Tradovate Futures<br/>broker_tradovate.py (/order/placeOSO)"]
    ROUTER --> B4["Webull OpenAPI<br/>broker_webull.py (HMAC-SHA1)"]
```

### Core Engineering Guarantees
- **Unified Single-Position Consolidation (`broker_bridge.py` & `broker_ibkr.py`):** Scaling/averaging into an open position automatically cancels fragmented TP/SL legs and attaches **1 unified OCO** covering 100% of total combined shares. Opposite-direction orders (`LONG -> SELL` / `SHORT -> BUY`) auto-flatten the opposite leg cleanly before entering the new bracket.
- **Always-Visible Pinned TP/SL Handles (`tradingview_hud.html`):** Off-screen TP/SL pills pin to the top (`▲`) or bottom (`▼`) edge of the chart so you can grab and adjust them at any time; **`Auto-Sync: OFF / ON`** toggles between manual `Apply Live OCO` approval and instant drag-release broker updates.
- **5-Point Institutional Bot Fleet Hardening (`bot_fleet.py` + `bot_overlays.py`):**
  1. **Hard `20%` Equity Notional Cap (`_calc_qty`):** Prevents single-trade margin blowouts.
  2. **Intraday VWAP + 20-EMA Trend Gate:** Blocks knife-catching LONGs below VWAP; aligns Whale Spikes with VWAP.
  3. **Index Correlation Guard:** Blocks holding both `SPY` and `QQQ` in the same direction.
  4. **Tightened Signal Quality + Bot 5:** `0.6%` GEX wall + `>=60%` Tilt; `+0.60%` VWAP-reclaim Dip-Hunter; Bot 5 (`15m EMA 14/30 + VWAP`).
  5. **4 Global Safety Rails:** Session Lockout/DLL gate, Max Open Positions cap, No duplicate symbol, 30-minute signal deduplication.
- **Zero-Secret & Read-Only Compliance:** All API keys (`ALPACA_*`, `GROQ_API_KEY`, `MASSIVE_API_KEY`, `TRADOVATE_*`, `WEBULL_*`) stay strictly in Windows User Environment Variables.

---

## 2. Active TODO & Roadmap

### Completed (Live & Verified)
- [x] Multi-threaded Port `8787` server (`ThreadingHTTPServer`) with SQLite-persisted `RISK_STATE` and TTL caches
- [x] Dual-mode Chart (`TV Chart` + `Lightweight Charts` Bracket Chart) with live `$` / `%` P&L on dragged TP/SL lines
- [x] Always-on-page pinned TP/SL handles + `Auto-Sync: OFF/ON` toggle
- [x] Unified Single-Position OCO Consolidation on scale-in / average-in
- [x] Dual-Monitor `BroadcastChannel('sutraflow_cockpit')` sync between `?popout=1` and Main Cockpit
- [x] Groq AI Analyst (`openai/gpt-oss-120b`) + Vault `.md`-guided Desk Report (`/ai-report`) + Breaking News & Earnings Guard
- [x] Multi-Broker Router: `ALPACA_PAPER` (connected), `IBKR_PAPER/LIVE` (`ib_async 2.1.0` installed), `TRADOVATE_DEMO/LIVE`, `WEBULL`
- [x] Core Auto-Trader (`auto_trader.py`) with `ALERT_CONFIRM` (Top Cockpit Banner + 1-Click `TAKE POSITION (OCO)`) and `FULL_AUTO` Paper Autonomy

### Multi-Strategy Trading Bot Fleet (Approval + Auto-Run) — ✅ LIVE (Hardened v2.6)
- [x] **Bot Fleet Manager (`engine/bot_fleet.py` + `engine/bot_overlays.py`):** Single shared daemon thread with TTL caches (GEX `180s`, Tilt `45s`, TA `30s`) + `<1ms` `/api/bots` snapshot; per-bot `PAUSED` / `SEEK_APPROVAL` / `FULL_AUTO` controls.
- [x] **Bot 1 — Wave & Pattern Breakout Bot:** Confirmed `AB=CD` (with `161.8%` stretch fallback) / H&S / Double Top-Bottom setups meeting `Min R:R`.
- [x] **Bot 2 — GEX Wall Bounce Bot:** `0.6%` Dealer Put/Call Wall + `>=60%` Tilt + VWAP/20-EMA trend gate.
- [x] **Bot 3 — Flow Tilt + Whale Spike Bot:** `>=2.2x` institutional volume spikes + `>=64%` Tilt aligned with VWAP (**NVDA 30-day backtest: `61.9%` WR, `2.00` PF, `+$3,398.31`, MaxDD `-$941.70`, `15/22` green days**).
- [x] **Bot 4 — Dip-Hunter & Scale-In Bot:** `+0.60%` bounce + `>=58%` Tilt + confirmed VWAP/20-EMA reclaim with Unified Single-Position OCO consolidation.
- [x] **Bot 5 — `15m` EMA 14/30 + VWAP Bot:** `15m` 14/30 EMA crossover gated by intraday VWAP (`1.5%` SL / `3.0%` TP).
- [x] **Overlay A — AI Pre-Trade Gatekeeper (`openai/gpt-oss-120b`):** `<2s` earnings + GEX wall veto check.
- [x] **Overlay B — Auto-Breakeven Trailing Stop:** Auto-locks unified OCO SL to breakeven at `+1.5%` unrealized gain.
- [x] **Backtest Validation (Nov 20–23, 2026):** 6-month (`180` cal days / `126` trading days) 8-ticker backtest verified Bot 5 (`+$3,061`, `PF 1.08`) and Bot 3 on `NVDA/SITM/SPY` (`+$7,996` combined; `NVDA PF 1.31`).
- [x] **Right Icon Rail Expansion & Work-PC SSL Fix (Nov 23, 2026):** Added **Live All-Market Order-Flow Tape (`stream` icon — 50 liquid leaders, `1s/3s/5s`, Gold Flash + `★` Whales)**, **5-Yr Seasonal Tendencies Overlay + AI Order Blocks (`calendar_month` icon — `seasonality.py` + `order_blocks.py`)**, and native Windows SSL `urllib` Yahoo Options client (`_yahoo_options_raw`).
- [x] **Cockpit UI, Interactive Charting & Breadth Upgrade (Dec 1, 2026 — v2.7):**
  - High-contrast Light & Dark mode tokens across `#chartTfBar`, `.bracket-legend`, `.pos-table th`, and `#fcd34d` stretch targets.
  - **Full Screen (`Full / Exit`)** toggle + independent collapsible bars (**Tape**, **Tickers**, **Risk**, **`» / « Controls`** on the chart OCO strip, and **`‹ / ✎`** on the left drawing rail), all persisted in `localStorage`.
  - **Interactive Chart Drawing Engine (`tradingview_hud.html`):** Trend Line, Extended Ray, Horizontal Ray, Horizontal Level, Rectangle/Zone, Circle, Arrow, Freehand Brush, Text Label, and **Magnetic OHLC Anchor**. Click any drawing in Cursor mode to select, drag endpoints (with Magnet snap) or body, change color/width/dash in `#drawInspector`, or press `Delete`/`Backspace`.
  - **Big Stock Blocks `%` Split:** Shows `Buy XX.X% ($...) | Sell XX.X% ($...)` matching Unusual Options Flow (note: top `TILT` bar tracks stock order-flow delta only).
  - **Order Flow Tape Breadth & Drill-Down (`sutra_order_flow_tape.html` + `sector_breadth.py`):** Added **Russell 2000 (`IWM`)** & **Dow Jones (`DIA`)** alongside `SPY`, `QQQ`, `SMH` and clickable 11-sector tiles (`Scan <ETF> Leaders` / `Filter <ETF>`). Auto-synced **Ticker Drill-Down** to `Ticker:` filter, `⚡ GEX Walls`, row clicks, and direct header input, with live per-ticker Flow Split, GEX, 5m Order Blocks, Active Setups, 5Y Seasonality, and News/Catalysts.

---

## 3. Operator Instructions & Quick Reference (v2.7)

### Main Cockpit (`tradingview_hud.html`)
- **Workspace Layout & Collapsible Bars:**
  - Top-right bar: toggle **`Tape`**, **`Tickers`**, **`Risk`**, **`Full / Exit`** (fullscreen), and **`Light / Dark`** theme.
  - On the Bracket Chart top strip: click **`»` / `« Controls`** next to `1D` to hide or show `Big Orders / GEX / Qty / Apply Live OCO / Auto-Sync / BUY OCO / SELL OCO`.
  - On the left edge of the Bracket Chart: click **`‹` / `✎`** at the top of the drawing rail to collapse or expand drawing tools.
- **Chart Drawing & Line Adjustment:**
  - Toggle **Magnet** (`attractions` icon) ON to snap new points and dragged endpoints to the nearest candle's **Open / High / Low / Close**.
  - Tools: **Cursor (`Esc`)**, **Trend Line**, **Extended Ray**, **Horizontal Ray** (1-click from pivot), **Horizontal Level**, **Rectangle**, **Circle**, **Arrow**, **Freehand Brush**, **Text Label**.
  - **Adjusting Existing Lines/Shapes:** Switch to **Cursor** (`Esc`), click any drawing to select it, drag its white circular **handles** to adjust angle/length/price, or drag its **body** to reposition. Use the bottom-left **Inspector** to change color, thickness (`1px–4px`), or style (`Solid / Dashed / Dotted`), or press **`Delete` / `Backspace`** to remove it.
  - Drawings anchor to `(time/bar, price)` so they scale with pan/zoom and auto-save per ticker + timeframe.
- **Order Flow Interpretation:**
  - **Top `TILT` bar** = Stock-only institutional Buy/Sell `%` and Net Delta `$` for the active ticker.
  - **Bottom `Flow` tab** = Left table shows **Big Stock Blocks** (`Buy % | Sell %`); right table shows **Unusual Options Flow** (`Calls % | Puts %`).

### Order Flow Tape (`http://127.0.0.1:8787/flow-tape`)
- **Market & Sector Breadth:** Click **`SPY`**, **`QQQ`**, **`IWM (RUT)`**, **`DIA (DOW)`**, **`SMH`**, or any of the 11 sector tiles to drill down on that ETF and reveal **`Scan <ETF> Leaders`** (loads that sector's top stocks into the tape) or **`Filter <ETF>`**.
- **Ticker Drill-Down:** Auto-updates whenever you type a ticker in `Ticker:`, click a tape row, click a breadth tile, click `⚡ GEX Walls`, or enter a symbol directly in the Drill-Down header (`Sym` + `Go` / `Enter`; click `📈` to open it in the Main Cockpit).

### Performance & Zero-Bottleneck Architecture Notes
- **Breadth (`sector_breadth.py`):** All 16 symbols (`SPY`, `QQQ`, `IWM`, `DIA`, `SMH`, + 11 SPDR sectors) run in **1 batched Alpaca IEX snapshot (~220ms)** with a **60s TTL cache**.
- **Drill-Down (`sutra_order_flow_tape.html`):** Fetches GEX, Order Blocks, Seasonality, News, and 30s-cached TA setups in parallel (`Promise.all`), debounced `350ms` on typing, with a sequence-ID guard (`_drillReqId`) so rapid ticker switching never displays stale responses.
- **Chart Drawings (`tradingview_hud.html`):** Event-driven canvas redraw (zero idle animation loop) with an in-memory drawing cache (`_drawCacheList`) that commits to `localStorage` on `mouseup` rather than every `mousemove` frame.

---

### Remaining User & Future TODOs
- [ ] **Run Bot 3 (`5m Whale Spike + VWAP + Auto-BE`) 8-Ticker Backtest:** Filter watchlist to `PF > 1.5` names.
- [ ] **RTX 4090 Home Training Sync:** Run `START_4090_OFFLINE_TRAINING.bat` (or `python src\build_4090_training_datasets.py`) on the home 4090 rig to fold latest trading/legal `.md` files into `sutraflow_universal_dataset.jsonl`.
- [ ] **Broker Live Credentials Activation (User Action):**
  - [ ] Enable IBKR TWS/Gateway API Socket (`7497` Paper / `7496` Live) and click `↻ Test All`
  - [ ] Add `TRADOVATE_USER`, `TRADOVATE_PASS`, `TRADOVATE_CID`, `TRADOVATE_SEC` when ready for Futures
  - [ ] Add `WEBULL_APP_KEY`, `WEBULL_APP_SECRET` after `developer.webull.com` approval
- [ ] **Paid Data Upgrades (Optional Future):** OPRA tick sweeps (Stage 4) + IBKR Nasdaq TotalView L2 DOM / Databento L3 MBO (Stage 5)
