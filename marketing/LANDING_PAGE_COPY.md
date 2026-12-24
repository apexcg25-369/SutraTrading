# SutraFlow Trading Desk v2.9 (Sovereign BYOK Edition)
## Landing Page Copy

---

### [HERO SECTION]

**Eyebrow:** `SOVEREIGN BYOK EDITION · v2.9`

# Your Keys. Your Machine. Institutional Rails Without Cloud Custody.

A self-hosted, local-first trading terminal, order-flow cockpit, multi-broker OCO execution router, and air-gapped nightly quantitative research loop. Designed for disciplined active traders and small desks who refuse to hand broker keys to a multi-tenant SaaS.

**Primary CTA:** Start 14-Day Paper Trial  
**Secondary CTA:** Read the Trust & Architecture Sheet

**Micro-line below CTA:** *Software only — not an RIA, CTA, or broker-dealer. Supports Alpaca Paper/Live, IBKR TWS/Gateway, Tradovate Futures, and Webull OpenAPI.*

---

### [PROBLEM SECTION]

## Most Trading Platforms Ask You to Trade Away Control.

If you run automated or semi-automated execution today, you usually get stuck picking between two bad compromises:

1. **Cloud Custody Risk:** Multi-tenant SaaS tools want your live broker API keys sitting on servers you do not control.
2. **Curve-Fit Theater:** Retail backtesters surface the prettiest parameter run and quietly delete the rejected trials—feeding survivorship bias straight into live risk.
3. **Fragmented Safety Controls:** Separate scripts for execution, risk caps, journaling, and pre-market prep leave gaps when volatility hits.

SutraFlow Trading Desk v2.9 replaces cloud dependence and hype with local cryptography, deterministic research gates, and hard-coded execution guardrails.

---

### [3 PILLARS SECTION]

## Built on Three Non-Negotiable Engineering Standards

### 1. Zero-Custody Sovereignty
Your broker API keys are encrypted locally on your own PC using **AES-256-GCM + 600,000-iteration PBKDF2**. Keys never leave your hardware. Supabase stores only encrypted vault envelopes under strict Row-Level Security (RLS).

### 2. Hard Execution Safety Rails
Every order routed through the unified multi-broker engine passes deterministic risk checks before it reaches the market—unified single-position OCO consolidation, opposite-direction auto-flatten, a 20% equity notional cap, intraday VWAP + 20-EMA gating, a SPY/QQQ correlation guard, daily loss lockout (DLL), and a 60-second heartbeat watchdog.

### 3. Anti-Overfitting Research Discipline
The air-gapped nightly quantitative research loop reads historical bars in read-only mode, applies a deterministic 70/30 out-of-sample split, 3-window walk-forward validation, a parameter-cliff check, and 5 bps friction—and logs **every** rejected trial to prevent survivorship bias.

---

### [FEATURE GRID]

| Capability | What SutraFlow v2.9 Delivers |
| :--- | :--- |
| **Order-Flow Cockpit** | Self-hosted, local-first terminal for structured intraday execution and state visibility. |
| **Multi-Broker OCO Router** | Unified single-position OCO consolidation across **Alpaca Paper/Live (live)**, **IBKR TWS/Gateway**, **Tradovate Futures**, and **Webull OpenAPI**. |
| **Encrypted BYOK Vault** | Local AES-256-GCM + 600k PBKDF2 key encryption; Supabase holds encrypted envelopes only under strict RLS. |
| **Automated Safety Rails** | Opposite-direction auto-flatten, 20% equity notional cap, intraday VWAP + 20-EMA gate, SPY/QQQ correlation guard, daily loss lockout (DLL), and 60-second heartbeat watchdog. |
| **Air-Gapped Research Loop** | Read-only historical bar evaluation with 70/30 OOS split, 3-window walk-forward, parameter-cliff check, 5 bps friction, and full logging of rejected trials. |
| **06:00 PT Morning Digest** | Automated push briefing via **ntfy.sh / Telegram** covering FIFO journal P&L/PF, overnight research results, `FULL_AUTO` / `SEEK_APPROVAL` / `PAUSED` watchlist gating, sector breadth, and GEX walls. |

---

### [REAL RESEARCH GATE PROOF]

## Proof of Restraint, Not Hype.

In a representative run of the v2.9 nightly research loop on **90 days of 5-minute Alpaca IEX bars**, the gate evaluated 8 widely traded tickers under its deterministic 70/30 out-of-sample split, 3-window walk-forward check, parameter-cliff check, and 5 bps friction model:

| Gate Status | Tickers | Diagnostic Outcome |
| :--- | :--- | :--- |
| **PAUSED (Auto-Sidelined)** | `AVGO`, `SPY`, `QQQ`, `META`, `MRVL`, `AMD`, `NVDA` | 7 of 8 failed strict OOS / robustness criteria and were logged and paused automatically. |
| **SEEK_APPROVAL (Human Review)** | `SITM` | Cleared to human approval queue: **OOS PF 1.84**, **WF 2/3**, **Cliff OK**. |

No hidden discards. No cherry-picked screenshots. When conditions fail the filter, the desk pauses them.

*Note: Historical diagnostic output is shown solely to illustrate how SutraFlow's research filter rejects candidates. Historical backtest/OOS results do not predict or guarantee future performance.*

---

### [PRICING TABLE (DRAFT)]

| Tier | Pricing (Draft) | Best For | Key Scope |
| :--- | :--- | :--- | :--- |
| **Community / Trial** | **14-Day Paper** | Evaluators & cautious traders | Paper-trading sandbox on local host, BYOK vault, research loop diagnostics, and Morning Digest preview. |
| **PRO** | **$49–$99 / mo** | Active individual traders | Full local-first terminal, encrypted BYOK vault, safety rails, nightly anti-overfitting research loop, and 06:00 PT Morning Digest (`ntfy.sh` / Telegram). |
| **DESK** | **$199–$299 / mo** *(or **$499–$1,500** one-time setup)* | Multi-broker operators & small desks | Multi-broker routing (Alpaca, IBKR TWS/Gateway, Tradovate Futures, Webull OpenAPI) plus guided onboarding. |

*Draft pricing shown for launch evaluation. Confirm final billing terms at `support@sutraflow.app`.*

---

### [FAQ]

**Does SutraFlow ever see or store my plaintext broker API keys?**  
No. Keys are encrypted locally on your PC using AES-256-GCM and 600k-iteration PBKDF2. They never leave your machine in plaintext. Supabase stores only encrypted vault envelopes protected by strict Row-Level Security (RLS).

**Is SutraFlow a signal service or investment advisor?**  
No. SutraFlow Trading Desk v2.9 is software infrastructure only. It is not an RIA, CTA, or broker-dealer, and it does not issue trade signals, personalized investment advice, or profit guarantees.

**Which brokers are supported?**  
Alpaca Paper/Live (live), IBKR TWS/Gateway, Tradovate Futures, and Webull OpenAPI.

**How does the nightly research loop handle failed strategies?**  
Every rejected trial is logged alongside passing candidates. With a deterministic 70/30 OOS split, 3-window walk-forward, parameter-cliff check, and 5 bps friction, the loop is designed to prevent survivorship bias rather than flatter your ego.

**What arrives in the Morning Digest?**  
An automated 06:00 PT push alert sent to `ntfy.sh` or Telegram with FIFO journal P&L/PF, overnight research results, `FULL_AUTO` / `SEEK_APPROVAL` / `PAUSED` watchlist gating, sector breadth, and GEX walls.

**Can I test it before committing to live execution?**  
Yes. Start with the 14-day Community/Trial Paper tier.

---

### [NON-RIA & RISK DISCLAIMER]

SutraFlow Trading Desk v2.9 (Sovereign BYOK Edition) is self-hosted software tooling for order routing, risk gating, and quantitative research workflows. SutraFlow is **not** a Registered Investment Adviser (RIA), Commodity Trading Advisor (CTA), or broker-dealer. Nothing on this page or within the software constitutes financial advice, solicitation, trade signals, or any promise of profits or passive income. Historical or out-of-sample research metrics (including the cited 90-day Alpaca IEX diagnostic run) reflect past simulated data only and do not guarantee future results. Trading equities, options, and futures carries substantial risk of financial loss.

---

### [FOOTER CTA]

## Build Your Own Rules. Keep Your Own Keys.

Start your 14-day Paper trial of SutraFlow Trading Desk v2.9 today.

**Email / Onboarding:** `support@sutraflow.app`  
**Product:** SutraFlow Trading Desk v2.9 (Sovereign BYOK Edition)
