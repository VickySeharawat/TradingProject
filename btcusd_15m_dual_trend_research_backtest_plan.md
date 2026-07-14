# BTCUSD 15-Minute Dual-Trend Test Strategy

Status: research plan; no live orders; no claim of profitability  
Target application: Crypto Trading Agent / Delta Strategy Builder  
Strategy ID: `btcusd_15m_dual_trend_test_v1`  
Instrument: Delta Exchange India `BTCUSD` perpetual futures only

## 1. Decision in one paragraph

Our first deliberately researched test will be a simple, symmetric BTCUSD
trend-following strategy. It trades long or short only when a 20/50 EMA trend,
SuperTrend, and ADX strength filter all agree on a completed 15-minute candle.
It enters on the next one-minute candle open, never on the signal candle. The
initial test uses conservative transaction costs, a fixed two-to-one target to
stop ratio, a chronological out-of-sample holdout, walk-forward segments, and
stress cases. This is a falsification exercise: our job is to find out whether
the idea survives realistic assumptions, not to make a backtest look good.

## 2. Why this strategy was selected

### Research basis

- Liu and Tsyvinski report a strong time-series momentum effect in major
  cryptocurrencies. This supports testing trend persistence, but it does not
  prove that our intraday EMA parameters will work. Source: [NBER, Risks and
  Returns of Cryptocurrency](https://www.nber.org/papers/w24877).
- Moskowitz, Ooi, and Pedersen document time-series momentum across many
  traditional futures and forward markets. This gives the strategy family a
  broader economic precedent, not a guarantee for BTCUSD. Source: [AQR, Time
  Series Momentum original paper data](https://www.aqr.com/Insights/Datasets/Time-Series-Momentum-Original-Paper-Data).
- A newer crypto study tests Donchian-style trend ensembles, volatility sizing,
  and transaction costs. We are not copying its reported results; it reinforces
  the need for simple trend rules and cost-aware validation. Source: [SSRN,
  Catching Crypto Trends](https://papers.ssrn.com/sol3/papers.cfm?abstract_id=5209907).
- Bailey and co-authors show why selecting the best result from many backtests
  creates backtest overfitting. Therefore this plan freezes one primary rule set
  before inspecting out-of-sample results. Source: [SSRN, The Probability of
  Backtest Overfitting](https://papers.ssrn.com/sol3/papers.cfm?abstract_id=2326253).

### Why not start with the other available templates?

- Order-book scalping needs historical L2 snapshots and trade-flow history. The
  current stored-candle backtest does not reconstruct those point in time.
- Funding filters need correctly aligned historical funding observations. The
  current candle frames do not generate historical market-condition evidence.
- VWAP and volume-spike rules should not be used with the current local capture:
  all inspected BTCUSD and ETHUSD rows have zero `volume_delta`.
- A completed-candle trend test uses code paths already implemented for both
  live preview and backtest: EMA, SuperTrend, ADX, resampling, and next-open fill.

## 3. What each rule means

Think of the three rules as three different questions:

1. **EMA 20/50:** Is the recent average price moving above or below the slower
   average? This supplies the main direction.
2. **SuperTrend 10,3:** Is price on the same side of an ATR-derived trailing
   trend boundary? This is a second, volatility-aware direction check.
3. **ADX 14 >= 20:** Is directional movement strong enough to avoid some flat,
   noisy periods? ADX measures strength, not bullishness or bearishness.

All three must pass. When EMA and SuperTrend disagree, there is no trade. The
strategy is symmetric: agreement can produce either a bullish or bearish entry.

## 4. Frozen primary strategy definition

This is the proposed `strategy_builder.v1` draft. It is intentionally limited to
one symbol so that BTC price-point risk and ETH price-point risk are not mixed.

```json
{
  "schema_version": "strategy_builder.v1",
  "id": "btcusd_15m_dual_trend_test_v1",
  "name": "BTCUSD 15m Dual-Trend Test v1",
  "market": "crypto",
  "status": "draft",
  "symbols": ["BTCUSD"],
  "tags": ["research", "trend", "completed-candles"],
  "condition_groups": [
    {
      "id": "entry_trend_confirmation",
      "label": "15m dual-trend confirmation",
      "stage": "entry",
      "enabled": true,
      "operator": "WEIGHTED",
      "minimum_score": 100,
      "rules": [
        {
          "id": "ema_20_50_15m",
          "type": "indicator_condition",
          "enabled": true,
          "required": true,
          "timeframe": "15m",
          "indicator": "ema_fast_slow",
          "operator": "supports_direction",
          "weight": 45,
          "params": {"fast": 20, "slow": 50}
        },
        {
          "id": "supertrend_10_3_15m",
          "type": "indicator_condition",
          "enabled": true,
          "required": true,
          "timeframe": "15m",
          "indicator": "supertrend",
          "operator": "supports_direction",
          "weight": 35,
          "params": {"atr_period": 10, "multiplier": 3}
        },
        {
          "id": "adx_14_15m",
          "type": "indicator_condition",
          "enabled": true,
          "required": true,
          "timeframe": "15m",
          "indicator": "adx",
          "operator": ">=",
          "value": 20,
          "weight": 20,
          "params": {"period": 14}
        }
      ]
    }
  ],
  "entry_action": {
    "enabled": true,
    "mode": "paper_market",
    "fallback": "skip",
    "timeout_candles": 1
  },
  "exit_action": {
    "name": "fixed",
    "mode": "fixed",
    "timeframe": "15m",
    "risk_reward_mode": "fixed"
  },
  "risk_policy": {
    "stop_loss": 1500,
    "target": 3000,
    "max_open_positions": 1,
    "max_daily_trades": 6,
    "max_daily_loss": 4500,
    "max_spread_pct": 0.2,
    "max_slippage_pct": 0.1,
    "max_stale_data_seconds": 30
  },
  "execution": {"mode": "paper", "live_enabled": false}
}
```

The `$1,500` stop and `$3,000` target are provisional BTC price distances, not
account-level rupee losses. We freeze them for the primary test because the
current backtester interprets `stop_loss` and `target` as absolute price points.
We must not describe these values as percentages or ATR stops.

## 5. Current application audit

### Capabilities we can use now

- Completed-candle rule evaluation and point-in-time evidence.
- One-minute candle resampling to 15 minutes.
- EMA, SuperTrend, and ADX implementations.
- Next-frame/next-open execution, which avoids entering at the already-known
  signal close.
- Fee, slippage, and fixed funding assumptions.
- Chronological 75/25 training/out-of-sample split.
- Walk-forward segmentation, equity curve, drawdown, win/loss distribution,
  expectancy, and profit factor.
- Promotion thresholds requiring at least 100 training trades, 30 OOS trades,
  positive OOS expectancy, OOS profit factor >= 1.2, and stable walk-forward
  performance.

### Blocking data-quality finding

The current `data/delta_crypto_mark_candles.jsonl` must not be used for the
research result:

| Symbol | Rows | First row | Last row | Non-1m gaps | Largest gap | Zero-volume rows |
|---|---:|---|---|---:|---:|---:|
| BTCUSD | 2,422 | 2026-06-17 22:12 | 2026-07-13 17:27 | 35 | 19,215 min | 2,422 |
| ETHUSD | 2,426 | 2026-06-17 22:12 | 2026-07-13 17:27 | 36 | 19,216 min | 2,426 |

This is enough for a plumbing smoke test, not a credible performance test.

### Backtester limitations we must teach and disclose

1. PnL and drawdown are BTCUSD price points for one implicit unit, not portfolio
   percentage return, INR return, or margin return.
2. Fixed stop and target values are absolute price distances; ATR-based exits
   shown elsewhere in the UI are not simulated by this backtester.
3. A stop can be followed by re-entry while the same trend signal remains true.
   That can create unrealistic churn without a signal-reset/cooldown rule.
4. Funding is charged once per trade as a fixed number of basis points, rather
   than according to holding duration and actual funding timestamps.
5. Fees do not model GST separately. Delta India currently lists futures fees of
   0.05% taker and 0.02% maker, plus 18% GST on trading fees. Source: [Delta
   Exchange India fee explanation](https://www.delta.exchange/support/solutions?articleId=80001177864).
6. Market-condition evidence such as funding and order book is not reconstructed
   by `frames_from_candles`; including those rules would block or distort results.
7. Frame generation repeatedly recomputes historical indicator series and will
   scale poorly to hundreds of thousands of one-minute candles. It needs a
   bounded/incremental evaluation path before the full research run.

## 6. Data acquisition plan

Delta's official API provides unauthenticated historical OHLCV candles and
supports `1m` and `15m` resolutions, but returns at most 2,000 candles per
response. Source: [Delta Exchange API, Historical OHLC Candles](https://docs.delta.exchange/).

Use the repository's existing downloader and keep research data separate from
the live capture file:

```powershell
python tools\delta_historical_candles.py `
  --symbols BTCUSD `
  --hours 4320 `
  --resolution 1m `
  --chunk-hours 24 `
  --candle-file data\research\btcusd_1m_365d.jsonl `
  --raw-dir data\history\raw\delta_btcusd_180d `
  --manifest-file data\history\manifests\delta_btcusd_180d.json
```

Why one-minute data when the strategy uses 15-minute rules? The current
backtester expects base one-minute rows and performs its own completed-bucket
resampling. Directly feeding 15-minute rows into the current resampler would not
work correctly.

Data gate before testing:

- One unique row per `(symbol, interval_start, interval_seconds)`.
- Strict chronological ordering.
- OHLC consistency: `high >= open/close/low` and `low <= open/close/high`.
- At least 99.5% of expected one-minute buckets, with every missing interval
  reported rather than silently ignored.
- No unresolved importer conflicts or rejected rows.
- Non-negative volume and no future timestamps.
- A SHA-256 manifest for every downloaded raw chunk.
- Freeze the final dataset hash before running the primary test.

## 7. Implementation plan before the real backtest

### Phase A - save the strategy safely

1. Add the frozen JSON as a user strategy draft, not as a hard-coded template.
2. Validate it through `validate_strategy_definition`.
3. Keep `execution.mode=paper` and `live_enabled=false`.
4. Confirm the Strategy Library shows it only under Crypto.

### Phase B - make historical execution practical

1. Add a CLI research runner accepting `--strategy-file`, `--candle-file`,
   `--symbol`, fee/slippage/funding assumptions, fill mode, and output path.
2. Optimize point-in-time frame generation so it does not rescan the complete
   candle history for every frame. Preserve completed-candle and no-lookahead
   semantics with regression tests.
3. Add a preflight data-integrity report and refuse the research run when the
   completeness gate fails.
4. Add a signal-reset or cooldown option, then report results both with and
   without it. Do not silently choose the better result.
5. Record code commit, strategy hash, dataset hash, parameters, and assumptions
   in the output report.

### Phase C - smoke test

Run only the first seven chronological days. The smoke test passes when:

- indicators warm up without using future candles;
- entries occur on the next candle open;
- EMA and SuperTrend disagreement blocks entry;
- ADX below 20 blocks entry;
- long and short PnL signs are correct;
- same-bar stop-and-target ambiguity resolves conservatively (stop first);
- fees, slippage, and funding reconcile by hand for at least two trades.

Smoke-test profit is irrelevant. This phase verifies mechanics.

## 8. Frozen backtest protocol

### Primary run

- Dataset: 180 calendar days of official BTCUSD one-minute candles.
- Signal timeframe: 15 minutes, completed candles only.
- Warmup: exclude at least the first 200 completed 15-minute candles from
  performance statistics.
- Split: first 75% training, last 25% untouched out of sample.
- Fill: `next_open`.
- Fee: **6 bps per side**. This conservatively rounds Delta's 5 bps taker fee
  plus 18% GST on that fee (5.9 bps) to 6 bps.
- Slippage: **3 bps per side**.
- Funding: **1 bp per trade** as a disclosed approximation until duration-aware
  funding is implemented.
- Stop/target: 1,500/3,000 BTCUSD price points.
- No parameter change after inspecting OOS output.

### Pre-declared stress runs

Stress runs test fragility; they do not compete to become the new primary model.

| Case | Fill | Fee/side | Slippage/side | Funding/trade | Stop/target |
|---|---|---:|---:|---:|---:|
| Primary | next open | 6 bps | 3 bps | 1 bp | 1,500 / 3,000 |
| High cost | next open | 10 bps | 8 bps | 3 bps | 1,500 / 3,000 |
| Adverse fill | worst | 6 bps | 3 bps | 1 bp | 1,500 / 3,000 |
| Risk sensitivity low | next open | 6 bps | 3 bps | 1 bp | 1,000 / 2,000 |
| Risk sensitivity high | next open | 6 bps | 3 bps | 1 bp | 2,000 / 4,000 |

### Walk-forward interpretation

Use at least eight chronological segments where data volume permits. The current
application calls a strategy stable when at least 60% of segments are
profitable. We will also report median segment expectancy and the worst segment;
the profitable-segment percentage alone is not enough.

## 9. Pass, review, and fail criteria

### Research pass

All of the following must hold on the untouched OOS period:

- at least 30 closed trades;
- positive expectancy after costs;
- profit factor >= 1.20;
- maximum drawdown <= 10R, where `1R = 1,500` price points;
- average trade > round-trip modeled trading cost;
- at least 60% profitable walk-forward segments;
- no single trade contributes more than 25% of total net profit;
- high-cost stress result is not catastrophically negative;
- zero lookahead, data-integrity, or reconciliation failures.

### Review rather than optimize

If the OOS trade count is below 30, the result is inconclusive. Extend the date
range without changing rules. Do not loosen ADX or shorten EMA periods merely to
manufacture trades.

### Research fail

Any data-integrity failure, negative OOS expectancy, profit factor below 1.0,
walk-forward instability, or dependence on optimistic fill assumptions fails
this version. Archive it with its report; do not keep tuning against the same
OOS period.

## 10. How to read the eventual report

- **Total trades:** sample size, not quality. Too few trades means uncertainty.
- **Win rate:** incomplete alone. A 35% win-rate system can work if wins are much
  larger than losses; a 70% system can fail if losses dominate.
- **Profit factor:** gross wins divided by absolute gross losses. `1.20` means
  1.20 price units won for each 1.00 lost before considering uncertainty.
- **Expectancy:** average net price-point PnL per trade after modeled costs.
- **Maximum drawdown:** largest peak-to-trough loss in the simulated equity
  curve. In the current app it is price points, not percent.
- **Out of sample:** data not used to choose the primary rules. It is the most
  important first check against curve fitting.
- **Walk-forward:** repeated chronological segments showing whether results are
  spread through time rather than concentrated in one regime.
- **Sensitivity:** whether modestly worse costs or nearby risk distances destroy
  performance. Robust ideas should degrade gradually.

## 11. Exact next-session checklist

- [x] Review and approve this one frozen strategy definition.
- [x] Implement the research runner and frame-performance fix with tests.
- [x] Download 180 days of BTCUSD data from Delta's official endpoint.
- [x] Run and save the data-integrity report and dataset hash.
- [x] Run the seven-day mechanics smoke test and reconcile sample trades.
- [x] Run the primary training/OOS/walk-forward backtest once.
- [x] Run only the pre-declared stress cases.
- [x] Produce a teaching report comparing primary, OOS, walk-forward, and stress
      results.
- [x] If it passes, start a minimum seven-day forward paper test. It did not pass,
      so forward paper activation was correctly skipped.
- [x] Keep testnet and live promotion locked until all existing application gates
      pass and the operator explicitly approves them.

## 12. Completed result — 13 July 2026

The frozen hypothesis **failed** and remains a non-active draft. The existing
`crypto_default` compatibility profile remains active. Failure is a valid
research result: it prevents a losing historical hypothesis from being promoted.

### Data and reproducibility

- Official Delta BTCUSD 1-minute candles: 259,200 rows covering 180 days.
- Integrity: 100% complete between the first and last timestamp, zero gaps,
  zero duplicates, zero invalid OHLC rows.
- Dataset SHA-256:
  `9157e387bb7a301bb77bf718cfbe23638a51e23204429ef95b88b72fc56c12a0`.
- Frozen strategy SHA-256:
  `7e7310a401fe880094acdc1b00cc4c9fb623b6541efc490befdbae7f923b7e3b`.
- Full machine-readable report:
  `reports/strategy_builder/btcusd_15m_dual_trend_full.json`.

### Primary and untouched holdout

| Period | Trades | Net PnL | Expectancy | Profit factor | Max drawdown |
|---|---:|---:|---:|---:|---:|
| Full historical | 257 | -24,928.14 | -97.00 | 0.8356 | 40,669.96 |
| Untouched OOS | 71 | -5,594.35 | -78.79 | 0.8408 | 18,240.52 |

Only 3 of 9 walk-forward segments were profitable, so the stability gate failed.
The OOS sample size was sufficient, which makes this a rejection rather than an
inconclusive low-trade result.

### Stress results on the holdout

| Case | Trades | Net PnL | Expectancy | Profit factor | Max drawdown |
|---|---:|---:|---:|---:|---:|
| Primary | 71 | -5,594.35 | -78.79 | 0.8408 | 18,240.52 |
| High cost | 72 | -15,904.96 | -220.90 | 0.6301 | 27,248.35 |
| Adverse fill | 75 | -23,971.04 | -319.61 | 0.5103 | 32,048.04 |
| Risk sensitivity low | 86 | -18,506.72 | -215.19 | 0.6116 | 25,523.07 |
| Risk sensitivity high | 67 | -8,672.06 | -129.43 | 0.7477 | 20,123.42 |

Every stress case was negative. This is not a small execution-cost problem;
nearby risk distances also failed. Do not tune this same holdout. A subsequent
strategy should begin with a materially different hypothesis and reserve a new
untouched time period.

## 13. What this plan does not promise

A backtest cannot establish future profitability. Research papers motivate a
hypothesis; they do not validate our exchange, timeframe, parameters, execution,
or risk model. Historical results can be distorted by missing data, selection,
cost assumptions, coding mistakes, and market regime changes. This plan is for
software and strategy research education, not individualized financial advice.
