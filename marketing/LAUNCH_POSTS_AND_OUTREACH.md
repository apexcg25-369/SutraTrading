# SutraFlow Trading Desk v2.9 — Launch Posts & B2B Outreach Pack

**Edition:** Sovereign BYOK Edition  
**Support / Onboarding:** `support@sutraflow.app`  
**Compliance Standard:** Software only — zero profit promises, zero signals, zero passive income claims.

---

## Part 1: 3 X / LinkedIn Launch Posts

### Post 1 — Zero-Custody Security (The BYOK Angle)
Most trading SaaS products start with the same ask: *"Paste your live broker API keys into our cloud dashboard."*

No thanks.

When we built **SutraFlow Trading Desk v2.9 (Sovereign BYOK Edition)**, we treated broker keys the way serious infrastructure treats private signing keys:

- Encrypted **locally on your PC** with **AES-256-GCM + 600k PBKDF2**
- Keys never leave your hardware
- Supabase stores **only encrypted vault envelopes** under strict RLS
- Direct routing across **Alpaca Paper/Live**, **IBKR TWS/Gateway**, **Tradovate Futures**, and **Webull OpenAPI**

On top of that, execution runs behind hard guardrails: unified single-position OCO consolidation, opposite-direction auto-flatten, 20% equity notional cap, intraday VWAP + 20-EMA gate, SPY/QQQ correlation guard, daily loss lockout (DLL), and a 60-second heartbeat watchdog.

Your keys. Your machine. Your risk controls.

Try the 14-day Paper trial: `support@sutraflow.app`

*Software only — not an RIA, CTA, or broker-dealer. Trading involves substantial risk of loss.*

---

### Post 2 — Anti-Overfitting Honesty (The 7-of-8 Paused Angle)
Our nightly research loop just auto-paused **7 out of 8 tickers**.

We consider that the product working as intended.

Most retail backtesting tools show you the single curve-fit winner and quietly discard every failed run. That is survivorship bias packaged as software.

In **SutraFlow Trading Desk v2.9**, the air-gapped nightly quantitative research loop runs read-only historical bars through:
1. Deterministic **70/30 out-of-sample split**
2. **3-window walk-forward** validation
3. **Parameter-cliff check**
4. **5 bps friction**
5. **Full logging of ALL rejected trials**

Real diagnostic run on 90 days of 5-minute Alpaca IEX bars:
- **PAUSED (7/8):** `AVGO`, `SPY`, `QQQ`, `META`, `MRVL`, `AMD`, `NVDA`
- **SEEK_APPROVAL (1/8):** `SITM` (`OOS PF 1.84`, `WF 2/3`, `Cliff OK`)

Even the sole survivor was gated for human review—not blindly fired live.

Want to test the loop on Paper for 14 days? Email `support@sutraflow.app`.

*Historical diagnostic data only; does not guarantee future performance. Software only — not an RIA, CTA, or broker-dealer.*

---

### Post 3 — The 06:00 AM PT Morning Digest (Workflow Angle)
Before the bell at **06:00 AM PT**, one push alert (`ntfy.sh` / Telegram) summarizes the entire desk:

- FIFO journal P&L and profit factor (PF)
- Overnight anti-overfitting research results
- Watchlist gating: `FULL_AUTO` / `SEEK_APPROVAL` / `PAUSED`
- Sector breadth & GEX walls

One screen. No tab sprawl. Built for active traders and small desks who want self-hosted execution infrastructure—not signals or noise.

Draft tiers: 14-day Paper Trial · PRO ($49–$99/mo) · DESK / Multi-Broker + Onboarding ($199–$299/mo or $499–$1,500 one-time setup).

Details: `support@sutraflow.app`

*Software only — not an RIA, CTA, or broker-dealer. No trade signals or profit promises. Trading involves risk of loss.*

---

## Part 2: Reddit / TradingView Community Demo Post (Value-First, Non-Spammy)

**Title:** I built a self-hosted, zero-custody trading desk because I refused to paste broker keys into a cloud SaaS — here is the architecture (and why it just paused 7 of 8 tickers)

**Body:**

Sharing an architectural breakdown for anyone else who builds their own execution and research tooling locally instead of renting a black-box cloud bot.

Two problems pushed me to design **SutraFlow Trading Desk v2.9 (Sovereign BYOK Edition)** this way:

1. **Key custody:** Giving a third-party multi-tenant web app live broker API keys feels backwards.
2. **Survivorship bias in backtests:** Most retail tools delete failed parameter runs and highlight the prettiest equity curve.

**How the stack is wired:**
- **Zero-custody BYOK:** Broker API keys are encrypted locally on the PC with `AES-256-GCM` + `600k PBKDF2`. Keys never leave the machine. Supabase holds only encrypted vault envelopes under strict RLS.
- **Execution guardrails:** Unified single-position OCO consolidation, opposite-direction auto-flatten, 20% equity notional cap, intraday VWAP + 20-EMA gate, SPY/QQQ correlation guard, daily loss lockout (DLL), and a 60-second heartbeat watchdog.
- **Broker layer:** Alpaca Paper/Live (live), IBKR TWS/Gateway, Tradovate Futures, Webull OpenAPI.
- **Air-gapped nightly research loop:** Runs read-only on historical bars with a deterministic 70/30 OOS split, 3-window walk-forward, parameter-cliff check, and 5 bps friction. It logs **every** rejected trial so nothing gets swept under the rug.
- **06:00 PT Morning Digest:** Push alert via `ntfy.sh` or Telegram with FIFO journal P&L/PF, overnight research results, `FULL_AUTO` / `SEEK_APPROVAL` / `PAUSED` gating, sector breadth, and GEX walls.

**Recent real diagnostic example:**  
On 90 days of 5m Alpaca IEX bars, the loop auto-paused 7 of 8 tickers (`AVGO`, `SPY`, `QQQ`, `META`, `MRVL`, `AMD`, `NVDA`) and only passed `SITM` into `SEEK_APPROVAL` (`OOS PF 1.84`, `WF 2/3`, `Cliff OK`). For me, that restraint is the whole point of automating research.

Happy to answer architecture questions in the comments—especially around local key-vault patterns, OCO consolidation edge cases, or walk-forward friction assumptions. If anyone wants to test a 14-day Paper build, feel free to ping `support@sutraflow.app`.

*Quick disclaimer: This is strictly self-hosted software infrastructure—not an RIA, CTA, broker-dealer, or signal service. Historical diagnostic outputs are not indicative of future performance, and trading involves substantial risk of loss.*

---

## Part 3: 3-Touch CAN-SPAM-Compliant B2B Cold Email Sequence
**Audience:** Small trading desks, prop-style operators, and active multi-broker traders  
**Sender Hygiene:** Send from a dedicated outreach domain with valid sender identity, physical mailing address, and working opt-out line in every touch.

---

### Touch 1 — Security & Custody Hook (Day 1)
**Subject:** Local-first execution without handing over broker keys

Hi {{FirstName}},

If your desk runs automated or semi-automated orders across Alpaca, IBKR, Tradovate, or Webull, you already know the biggest gap in most retail tooling: cloud custody of API keys and weak pre-trade rails.

We built **SutraFlow Trading Desk v2.9 (Sovereign BYOK Edition)** as self-hosted, local-first software:
- **Zero-custody BYOK:** Keys stay encrypted on your PC (`AES-256-GCM` + `600k PBKDF2`). Supabase stores encrypted vault envelopes only under strict RLS.
- **Hard execution rails:** Unified single-position OCO consolidation, opposite-direction auto-flatten, 20% equity notional cap, VWAP + 20-EMA gate, SPY/QQQ correlation guard, DLL, and a 60-second heartbeat watchdog.

Open to a quick look at our 1-page architecture & compliance sheet, or trying a 14-day Paper sandbox?

Best,  
{{SenderName}}  
SutraFlow Trading Desk  
`support@sutraflow.app`  

---
*SutraFlow is software infrastructure only — not an RIA, CTA, or broker-dealer. No trade signals or profit guarantees. Trading involves risk of loss.*  
*{{CompanyLegalName}} | {{PhysicalMailingAddress}}*  
*Not interested? Reply "UNSUBSCRIBE" or click {{UnsubscribeLink}} to opt out immediately.*

---

### Touch 2 — Anti-Overfitting Research Gate Proof (Day 4)
**Subject:** Re: Local-first execution (why our loop paused 7/8 tickers)

Hi {{FirstName}},

One concrete detail from SutraFlow Trading Desk v2.9 that active desks usually appreciate:

Our air-gapped nightly research loop runs read-only historical bars through a deterministic **70/30 OOS split, 3-window walk-forward, parameter-cliff check, and 5 bps friction**—and logs **every rejected trial** to prevent survivorship bias.

On a real run of 90 days of 5-minute Alpaca IEX bars:
- **PAUSED (7 of 8):** `AVGO`, `SPY`, `QQQ`, `META`, `MRVL`, `AMD`, `NVDA`
- **SEEK_APPROVAL (1 of 8):** `SITM` (`OOS PF 1.84`, `WF 2/3`, `Cliff OK`)

Every morning at **06:00 PT**, the digest (`ntfy.sh` / Telegram) delivers FIFO journal P&L/PF, overnight research results, watchlist gating (`FULL_AUTO` / `SEEK_APPROVAL` / `PAUSED`), sector breadth, and GEX walls.

Reply if you would like the 14-day Paper trial link (`support@sutraflow.app`).

Best,  
{{SenderName}}  
SutraFlow Trading Desk  

---
*Historical diagnostic outputs are for software evaluation only and do not guarantee future performance. SutraFlow is software only — not an RIA, CTA, or broker-dealer. Trading involves risk of loss.*  
*{{CompanyLegalName}} | {{PhysicalMailingAddress}}*  
*To opt out, reply "UNSUBSCRIBE" or visit {{UnsubscribeLink}}.*

---

### Touch 3 — Clean Close + Draft Tier Options (Day 8)
**Subject:** Closing the loop — 14-day Paper trial / Desk onboarding

Hi {{FirstName}},

I will keep this short so I do not clutter your inbox.

If you ever want to test **SutraFlow Trading Desk v2.9** locally with your own Paper keys, here are our draft tiers:
- **Community / Trial:** 14-day Paper sandbox
- **PRO:** $49–$99/mo (single-operator local terminal, research loop, 06:00 PT Morning Digest)
- **DESK:** $199–$299/mo or $499–$1,500 one-time setup (multi-broker routing + guided onboarding)

Whenever timing makes sense, reach us directly at `support@sutraflow.app`.

Best,  
{{SenderName}}  
SutraFlow Trading Desk  

---
*SutraFlow is software infrastructure only — not an RIA, CTA, or broker-dealer. No trade signals or profit promises. Trading involves substantial risk of loss.*  
*{{CompanyLegalName}} | {{PhysicalMailingAddress}}*  
*To opt out permanently, reply "UNSUBSCRIBE" or visit {{UnsubscribeLink}}.*
