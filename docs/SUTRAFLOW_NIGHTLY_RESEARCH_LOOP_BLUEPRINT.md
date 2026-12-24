# SutraFlow Trading Desk — Nightly Research Loop & Morning Digest (`v2.9` Add-on)

This blueprint specifies how to add the **automated overnight quantitative research loop** and **scheduled morning digest** to your existing `SutraFlow_Trading_Desk_v2.8_BYOK` architecture (`I:\My Drive\.GENIEFLOW_MASTER\01_TRADING\`) without modifying your live execution rails or risk engine.

---

## 1. Architecture & Isolation Rules

To keep live/paper execution completely isolated from AI research:

* **Read-Only Research Access:** The nightly loop reads historical OHLCV bars from `engine/market_cache.db` (SQLite) and writes research results to a dedicated `engine/research_log.duckdb` database.
* **Zero Execution Authority:** `research_loop.py` **cannot** import `broker_bridge.py`, modify `auto_trader.py`, or alter hard risk caps (20% notional cap, DLL lockout, VWAP/20-EMA gate, SPY/QQQ correlation guard).
* **Deterministic Backtesting + Skeptical Audit:** Python/Pandas/DuckDB executes all math deterministically (including fees, slippage, and out-of-sample splits). Your existing `llm_router.py` is only used to *generate hypotheses* and run a *skeptical overfitting audit*.

---

## 2. New Files to Add Under `engine/`

| File | Responsibility | Integrates With |
| :--- | :--- | :--- |
| `engine/research_store.py` | Manages `engine/research_log.duckdb` (experiments table, OOS metrics, rejection reasons). | Reads `market_cache.db` |
| `engine/research_loop.py` | Runs nightly parameter sweeps / event studies, enforces OOS holdout, and triggers skeptical LLM audit. | `llm_router.py`, `bot_fleet.py` |
| `engine/morning_digest.py` | Compiles yesterday's FIFO P&L/PF, overnight research summary, and GEX/breadth snapshot; dispatches at 6:00 AM PT. | `trade_journal.py`, `gex_engine.py`, `sector_breadth.py`, `alert_dispatcher.py` |

---

## 3. DuckDB Schema (`engine/research_log.duckdb`)

Store **every** experiment—both passed and rejected—to prevent selection bias and track total trials:

```sql
CREATE TABLE IF NOT EXISTS experiments (
    experiment_id       VARCHAR PRIMARY KEY,
    run_timestamp       TIMESTAMP,
    bot_or_hypothesis   VARCHAR,
    symbol              VARCHAR,
    timeframe           VARCHAR,
    params_json         VARCHAR,
    in_sample_start     DATE,
    in_sample_end       DATE,
    oos_start           DATE,
    oos_end             DATE,
    is_trades           INTEGER,
    is_profit_factor    DOUBLE,
    is_win_rate         DOUBLE,
    is_max_dd           DOUBLE,
    oos_trades          INTEGER,
    oos_profit_factor   DOUBLE,
    oos_win_rate        DOUBLE,
    oos_expectancy      DOUBLE,
    oos_max_dd          DOUBLE,
    fees_slippage_bps   DOUBLE,
    status              VARCHAR, -- 'CANDIDATE' | 'REJECTED' | 'AUDIT_FLAGGED'
    rejection_reason    VARCHAR,
    llm_audit_notes     VARCHAR
);
```

---

## 4. Nightly Validation Gate (Anti-Overfitting Criteria)

Before any strategy or Bot 3/Bot 5 ticker variant is promoted to `CANDIDATE`, it must pass all deterministic checks:

1. **Out-of-Sample Split:** Strictly reserve the most recent **30%** of historical bars in `market_cache.db` for out-of-sample (OOS) testing. Never tune parameters on OOS data.
2. **Realistic Friction:** Apply configurable slippage + commissions (default: `5 bps` round-trip for liquid equities/ETFs, higher for low-float/options).
3. **Minimum Evidence & Expectancy:**
   * `oos_trades >= 30`
   * `oos_profit_factor >= 1.50` (matches your current `TRADING_ARCHITECTURE_AND_TODO.md` Bot 3 watchlist filter)
   * `oos_expectancy > 0` (prevents high-win-rate / asymmetric-loss traps)
   * `oos_max_dd <= 12%`
4. **Skeptical LLM Audit (`llm_router.py`):** Only `CANDIDATE` rows are passed to a separate stateless prompt instructing the model to check for look-ahead bias, parameter cliffs, earnings/catalyst clustering, and sample size weakness.

---

## 5. Priority First Run: Bot 3 Watchlist Filter

Before generating new hypotheses, run the first nightly job against your existing open TODO:

* **Strategy:** Bot 3 (`5m Whale Spike + VWAP + Auto-BE`)
* **Universe:** Your 8-ticker core watchlist (from `market_cache.db`)
* **Output:** Rank tickers by `oos_profit_factor` and `oos_expectancy`, automatically flagging any ticker with `PF < 1.5` as `REJECTED`.

---

## 6. Morning Digest Template (6:00 AM PT via `ntfy.sh` / Telegram)

Dispatched via your existing `alert_dispatcher.py` with SQLite dedupe:

```text
SUTRAFLOW DESK — MORNING DIGEST (YYYY-MM-DD 06:00 PT)

[YESTERDAY'S JOURNAL — FIFO]
Closed Trades: {count} | Win Rate: {wr}%
Net P&L: ${net_pnl} | Profit Factor: {pf}
Avg Win: ${avg_win} | Avg Loss: ${avg_loss}

[OVERNIGHT RESEARCH LOOP]
Experiments Run: {total}
Rejected: {rejected} | Audit Flagged: {flagged}
New Candidates (OOS PF >= 1.5): {candidates}
Top Candidate: {bot} on {symbol} ({tf}) — PF {oos_pf}, Exp ${oos_exp}, DD {oos_dd}%

[MARKET CONTEXT]
Sector Breadth: {breadth_summary}
Key GEX Walls: SPY {spy_call}/{spy_put} | QQQ {qqq_call}/{qqq_put}
```

---

## 7. Scheduling (Linux / Ubuntu Cron)

```cron
# 1. Nightly research loop at 2:00 AM PT
0 2 * * 1-5 /usr/bin/python3 /path/to/SutraTrading/engine/research_loop.py >> /path/to/SutraTrading/logs/research.log 2>&1

# 2. Morning digest at 6:00 AM PT (30 min before US market open)
0 6 * * 1-5 /usr/bin/python3 /path/to/SutraTrading/engine/morning_digest.py >> /path/to/SutraTrading/logs/digest.log 2>&1
```

---

## 8. Implementation Checklist

- [ ] Install `duckdb` in your SutraFlow Python environment (`pip install duckdb`).
- [ ] Add `engine/research_store.py` and initialize `engine/research_log.duckdb`.
- [ ] Implement `engine/research_loop.py` starting with the Bot 3 8-ticker sweep (`PF >= 1.5`).
- [ ] Wire `engine/morning_digest.py` into `alert_dispatcher.py` (`ntfy.sh` / Telegram).
- [ ] Verify end-to-end with a dry run before enabling the cron schedule.