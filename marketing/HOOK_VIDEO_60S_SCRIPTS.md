# SutraFlow Trading Desk v2.9 — 60-Second Hook Video Scripts

**Edition:** Sovereign BYOK Edition  
**Formats:** YouTube Shorts / X / LinkedIn / TikTok (9:16 vertical, 60s target)  
**Compliance Standard:** Software only — no profit promises, no trade signals, no passive income claims. Include closing disclaimer frame on every edit.

---

## Script A: "Why I Never Give a Trading SaaS My Broker Keys"
**Angle:** Zero-Custody BYOK Security & Local-First Sovereignty  
**Target Runtime:** 58 seconds

| Time | Voiceover (VO) | On-Screen Visual Cue |
| :--- | :--- | :--- |
| **0:00–0:05** | Most cloud trading platforms start with the same pitch: paste your live broker API keys into their dashboard. Hard pass. | **Hook text card (white on charcoal):** *Never paste live broker keys into someone else's cloud.* Quick flash of a blurred API key input box stamped with a red `DENIED` bar. |
| **0:05–0:15** | If a multi-tenant server gets breached, your execution keys are sitting in someone else's database. That is custody risk disguised as convenience. | Split diagram: **Cloud SaaS** (keys floating into a shared box) vs. **Local-First PC** (padlocked vault inside a workstation outline). |
| **0:15–0:30** | SutraFlow Trading Desk v2.9 is built around zero-custody BYOK. Your broker API keys are encrypted locally on your own machine using AES-256-GCM and 600,000-iteration PBKDF2. They never leave your PC. | Terminal/architecture animation showing: `Local Key -> AES-256-GCM + 600k PBKDF2 -> Stays on Local Host`. |
| **0:30–0:42** | Supabase only stores encrypted vault envelopes under strict Row-Level Security. And when your desk routes orders, it talks directly to Alpaca, IBKR TWS/Gateway, Tradovate, or Webull from your hardware. | Diagram highlights `Supabase: Encrypted Vault Envelopes Only (Strict RLS)` with broker logos/labels connecting directly from the local node. |
| **0:42–0:53** | Even locally, safety rails stay on: 20% equity notional cap, daily loss lockout, opposite-direction auto-flatten, and a 60-second heartbeat watchdog. | Dark-mode status strip ticking cleanly: `NOTIONAL CAP: 20%` · `DLL: ARMED` · `AUTO-FLATTEN: ON` · `WATCHDOG: 60s OK`. |
| **0:53–0:58** | Your keys. Your machine. Your risk controls. Test SutraFlow Trading Desk v2.9 in the 14-day Paper trial — reach `support@sutraflow.app`. | End card: **SutraFlow Trading Desk v2.9 (Sovereign BYOK Edition)** · CTA: *Start the 14-Day Paper Trial — support@sutraflow.app*. Footer disclaimer: *Software only. Not an RIA, CTA, or broker-dealer. Trading involves risk of loss.* |

**Single CTA:** Start the 14-day Paper trial (`support@sutraflow.app`).

---

## Script B: "My Nightly Research Loop Just Paused 7 of 8 Tickers"
**Angle:** Anti-Overfitting Honesty & Survivorship-Bias Prevention  
**Target Runtime:** 60 seconds

| Time | Voiceover (VO) | On-Screen Visual Cue |
| :--- | :--- | :--- |
| **0:00–0:06** | My nightly research loop ran across eight major tickers and paused seven of them. That is the feature. | **Hook text card:** *7 of 8 Tickers Auto-Paused Overnight.* Dark-mode grid of 8 ticker badges flipping to amber/red `PAUSED`. |
| **0:06–0:16** | Most retail backtesters show you the one parameter combo that looked great in hindsight and hide the hundred runs that blew up. That is survivorship bias. | Animated ledger rapidly scrolling blurred trial rows marked `REJECTED — LOGGED` instead of being deleted. |
| **0:16–0:32** | SutraFlow Trading Desk v2.9 runs an air-gapped, read-only nightly loop. Every candidate faces a deterministic 70/30 out-of-sample split, 3-window walk-forward check, a parameter-cliff test, and 5 basis points of friction. Every rejected trial is logged. | Clean horizontal pipeline graphic: `Read-Only Bars -> 70/30 OOS Split -> 3-Window WF -> Cliff Check -> 5 bps Friction -> Log ALL Trials`. |
| **0:32–0:47** | On a real run of 90 days of 5-minute Alpaca IEX bars, the loop auto-paused AVGO, SPY, QQQ, META, MRVL, AMD, and NVDA. Only SITM cleared to `SEEK_APPROVAL` — out-of-sample profit factor 1.84, walk-forward 2 of 3, cliff check OK. Not auto-traded — gated for human review. | Actual gating table on screen: **PAUSED:** `AVGO · SPY · QQQ · META · MRVL · AMD · NVDA` \| **SEEK_APPROVAL:** `SITM (OOS PF 1.84 | WF 2/3 | Cliff OK)`. |
| **0:47–0:54** | Disciplined filtering beats curve-fit hype. No signals. No magic. Just transparent math and hard gates. | Close-up on `SEEK_APPROVAL` badge beside a subtle lock icon. Caption: *Historical research output only. Not indicative of future results.* |
| **0:54–0:60** | Run it yourself on Paper for 14 days. Reach `support@sutraflow.app` for SutraFlow Trading Desk v2.9. | End card: **SutraFlow Trading Desk v2.9** · CTA: *Request the 14-Day Paper Trial — support@sutraflow.app*. Footer disclaimer: *Software only. Not an RIA, CTA, or broker-dealer. Trading involves risk of loss.* |

**Single CTA:** Request the 14-day Paper trial (`support@sutraflow.app`).

---

## Script C: "My 6:00 AM PT Trading Desk Briefing on One Screen"
**Angle:** Morning Digest + Execution Watchdog Cockpit  
**Target Runtime:** 58 seconds

| Time | Voiceover (VO) | On-Screen Visual Cue |
| :--- | :--- | :--- |
| **0:00–0:05** | At 6:00 AM Pacific, before the opening bell, my entire trading desk lands in one push alert. | Smartphone lock screen mock on dark desk surface showing `06:00 PT` and a single crisp `ntfy.sh / Telegram` notification card. |
| **0:05–0:18** | No jumping across six browser tabs. The SutraFlow v2.9 Morning Digest delivers FIFO journal P&L and profit factor, overnight research results, sector breadth, and GEX walls in one structured readout. | Clean vertical scroll through modular digest cards: `FIFO Journal P&L / PF` · `Overnight Research` · `Sector Breadth` · `GEX Walls`. |
| **0:18–0:30** | Every ticker on the watchlist comes pre-gated into three buckets: `FULL_AUTO`, `SEEK_APPROVAL`, or `PAUSED`. You immediately see what passed the nightly out-of-sample checks and what got sidelined. | Three-column status pill bar animating into place: `FULL_AUTO` (muted cyan) · `SEEK_APPROVAL` (amber) · `PAUSED` (slate/red). |
| **0:30–0:44** | Once the session opens, the execution router enforces unified single-position OCO consolidation, an intraday VWAP plus 20-EMA gate, a SPY/QQQ correlation guard, a daily loss lockout, and a 60-second heartbeat watchdog. | Dark-mode cockpit strip showing the five guardrails toggling `ACTIVE` with clean monochrome UI lines. |
| **0:44–0:53** | You build the rules. The desk enforces the rails. Built for active traders who want infrastructure, not noise. | Wide shot of a minimalist dual-pane terminal silhouette in dark slate and amber accents. |
| **0:53–0:58** | Try SutraFlow Trading Desk v2.9 on a 14-day Paper trial — email `support@sutraflow.app`. | End card: **SutraFlow Trading Desk v2.9 (Sovereign BYOK Edition)** · CTA: *Start the 14-Day Paper Trial — support@sutraflow.app*. Footer disclaimer: *Software only. Not an RIA, CTA, or broker-dealer. Trading involves risk of loss.* |

**Single CTA:** Start the 14-day Paper trial (`support@sutraflow.app`).

---

*Disclaimer: SutraFlow Trading Desk v2.9 is self-hosted software infrastructure only. SutraFlow is not a Registered Investment Adviser (RIA), Commodity Trading Advisor (CTA), or broker-dealer. Nothing in this content constitutes investment advice, trade signals, or a guarantee of profit or future performance. Historical research outputs are for diagnostic testing only. Trading equities, options, and futures involves substantial risk of loss.*
