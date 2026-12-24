# SutraFlow Trading Desk v2.9 — Trust, Security & Compliance One-Pager

**Edition:** Sovereign BYOK Edition  
**Classification:** Public Architecture & Compliance Summary  
**Contact:** `support@sutraflow.app`

---

## Executive Summary

SutraFlow Trading Desk v2.9 is a **self-hosted, local-first software workstation** engineered for active traders and small desks who require direct custody of their credentials, deterministic execution safety rails, and auditable quantitative research. Mirroring SutraFlow's zero-trust legal and clinic architecture, the Trading Desk isolates sensitive credentials on user-controlled hardware, separates read-only research from live order routing, and enforces strict human-in-the-loop gating.

**Software Only Statement:** SutraFlow is a technology vendor. SutraFlow is **not** a Registered Investment Adviser (RIA), Commodity Trading Advisor (CTA), or broker-dealer, and does not manage client funds, execute discretionary trades on behalf of customers, or provide trade signals.

---

## 1. Zero-Custody Security Architecture

| Layer | Security Control | Operational Guarantee |
| :--- | :--- | :--- |
| **Credential Storage (BYOK)** | Local encryption with **AES-256-GCM** + **600,000-iteration PBKDF2** | Broker API keys are encrypted locally on the user's PC and **never leave the user's hardware** in plaintext. |
| **Cloud Envelope Isolation** | Supabase with strict **Row-Level Security (RLS)** | Supabase stores **only encrypted vault envelopes** scoped per account—never raw broker credentials. |
| **Broker Connectivity** | Direct user-to-broker routing | Connects using user-supplied keys across **Alpaca Paper/Live (live)**, **IBKR TWS/Gateway**, **Tradovate Futures**, and **Webull OpenAPI**. |
| **Research Air-Gap** | Read-only historical bar ingestion | The nightly quantitative research loop operates strictly on read-only historical bars and cannot place live orders. |

---

## 2. Deterministic Execution Safety Rails

Every order path through the multi-broker OCO router is governed by explicit, user-configurable engineering safeguards:

- **Unified Single-Position OCO Consolidation:** Prevents fragmented bracket state and orphaned exit legs.
- **Opposite-Direction Auto-Flatten:** Clears opposing exposure cleanly before flipping directional state.
- **20% Equity Notional Cap:** Hard upper bound on position notional relative to account equity.
- **Intraday VWAP + 20-EMA Gate:** Requires intraday structural alignment before execution clearance.
- **SPY/QQQ Correlation Guard:** Monitors broad-market correlation exposure prior to entry routing.
- **Daily Loss Lockout (DLL):** Automatically halts further entries once the configured daily loss threshold is reached.
- **60-Second Heartbeat Watchdog:** Continuously verifies runtime health and connectivity.

---

## 3. Research Integrity & Anti-Overfitting Controls

SutraFlow Trading Desk v2.9 replaces opaque backtest marketing with transparent rejection logging:

- **Deterministic 70/30 Out-of-Sample (OOS) Split:** Separates in-sample tuning from unseen out-of-sample evaluation.
- **3-Window Walk-Forward Check:** Tests stability across three sequential windows rather than a single static slice.
- **Parameter-Cliff Check:** Flags brittle parameter islands that degrade sharply under small perturbations.
- **5 bps Friction Assumption:** Incorporates transaction friction into evaluation runs.
- **Full Rejected-Trial Logging:** Logs **all** rejected trials to prevent survivorship bias.

**Verified Diagnostic Example:** On 90 days of 5-minute Alpaca IEX bars, the v2.9 research loop automatically paused **7 of 8 tickers** (`AVGO`, `SPY`, `QQQ`, `META`, `MRVL`, `AMD`, `NVDA`) and gated only **`SITM`** to `SEEK_APPROVAL` (`OOS PF 1.84`, `WF 2/3`, `Cliff OK`)—demonstrating disciplined filtering rather than indiscriminate automation.

---

## 4. Operational Transparency & Governance

The **06:00 PT Morning Digest** (delivered via `ntfy.sh` or Telegram) provides operators with a daily pre-market audit trail:
- FIFO journal P&L and profit factor (PF)
- Overnight research loop results
- Explicit watchlist gating (`FULL_AUTO` / `SEEK_APPROVAL` / `PAUSED`)
- Sector breadth and GEX walls

---

## 5. Broker Support & Deployment Scope

| Broker / Venue | Status / Interface |
| :--- | :--- |
| **Alpaca** | Paper / Live (`live`) |
| **Interactive Brokers (IBKR)** | TWS / Gateway |
| **Tradovate** | Futures |
| **Webull** | OpenAPI |

**Draft Tier Reference:** Community/Trial (14-day Paper) · PRO ($49–$99/mo) · DESK / Multi-Broker + Onboarding ($199–$299/mo or $499–$1,500 one-time setup).

---

## 6. Regulatory & Risk Disclosure

SutraFlow Trading Desk v2.9 (Sovereign BYOK Edition) is self-hosted software only. SutraFlow is **not** a Registered Investment Adviser (RIA), Commodity Trading Advisor (CTA), introducing broker, or broker-dealer. Nothing in this document or in the software constitutes investment advice, recommendations, trading signals, or assurances of profit or passive income. All users retain sole responsibility for API key custody, strategy parameters, broker compliance, regulatory obligations, and live risk decisions. Out-of-sample and historical research metrics are strictly diagnostic and do not guarantee future performance. Trading equities, options, and futures involves substantial risk of loss.

**Security & Onboarding Inquiries:** `support@sutraflow.app`
