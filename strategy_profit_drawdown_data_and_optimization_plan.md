# Strategy Profit/Drawdown Data and Optimization Plan

Date: 2026-07-13

## Goal

Improve the active BTCUSD paper strategy for maximum robust net return with
controlled maximum drawdown. Win rate is secondary. Do not tune against the
already opened v2 final holdout.

## Data coverage matrix

| Builder input | Historical source | Status |
|---|---|---|
| BTCUSD/ETHUSD OHLCV | Delta `history/candles` | 365-day BTCUSD and ETHUSD complete and audited |
| Mark price | Delta `MARK:{symbol}` candles | Backfillable |
| Funding rate | Delta `FUNDING:{symbol}` candles | Backfillable |
| Open interest | Delta `OI:{symbol}` candles | Backfillable |
| Price/EMA/VWAP/range/Bollinger/ATR/ADX | Derived from OHLCV | Backtestable |
| BTC/ETH correlation | Aligned BTCUSD/ETHUSD candles | Backtestable after ETH backfill |
| Basis | Mark plus a matching spot/index history | Backtest only when both legs are verified |
| Top-15 depth imbalance | Delta `ob_l2`/L2 REST | No official historical backfill; forward capture only |
| Aggressive trade flow | Delta public `trades` | No official historical backfill; forward capture only |
| Liquidations/long-short ratio | Cross-exchange context in current app | Forward/external dataset only; never label as Delta flow |
| Spread/slippage | Captured ticker/orderbook observations | Forward calibration plus stress scenarios |
| Fees | Delta fee schedule/configuration | Deterministic cost model |
| Funding payments | Timestamp-aligned funding series | Implement exact holding-period charges |
| Partial exits | Backtester state | Implement aggregate-trade accounting |

Delta documents a maximum of 2,000 candles per historical request. Funding,
mark and OI use special candle symbols. Order book and public trades are
documented as current REST/WebSocket feeds, not historical archives.

## Research protocol

1. Preserve the old final holdout as inspected data; never call it unseen again.
2. Backfill ETHUSD OHLCV plus BTCUSD/ETHUSD mark, funding and OI.
3. Normalize all series to UTC minute keys, merge safely, hash and audit them.
4. Convert existing June–July intelligence observations into a compact feature
   dataset for depth, trade flow, spread, basis and cross-exchange context.
5. Implement timestamp funding and partial exits before optimizing exits.
6. Use anchored walk-forward folds. Tune only inside each training fold.
7. Rank primarily by net return subject to drawdown and minimum-trade gates:
   positive expectancy, profit factor >= 1.15, maximum drawdown <= 10%, and
   stability across at least 70% of folds.
8. Compare market and every supported percent/ATR pullback entry recipe.
9. Compare percent/ATR stops, R targets, breakeven, trailing, time and partial
   exits. Deduplicate configurations with identical decisions.
10. Calibrate depth/trade-flow rules only on the forward microstructure period;
    do not mix them into the 365-day OHLC-only ranking.
11. Reserve newly accumulated future observations as the next untouched test.
12. Save only a paper-only draft. Activation requires robust profitability,
    forward-paper evidence and the existing promotion gates.

## Implementation sequence

- [x] Make metric-history downloads explicit-window, chunked and merge-safe.
- [x] Backfill and audit funding, OI, mark and ETHUSD OHLCV.
- [x] Build point-in-time alignment for mark, funding, OI and BTC/ETH correlation.
- [x] Add exact timestamp funding charges.
- [x] Add aggregate partial-exit accounting.
- [x] Extend the optimizer objective to return/drawdown robustness.
- [ ] Run all 15m/1h/4h chronological OHLC+carry optimization grids (in progress).
- [ ] Compact the June-July forward microstructure observations.
- [ ] Run a separate forward microstructure study.
- [ ] Save and document the best robust paper strategy.

## Stop conditions

Stop rather than overfit when no candidate has positive out-of-sample
expectancy, costs remove the edge, drawdown exceeds the gate, or required data
cannot be obtained historically. More future data is then the correct next
step—not repeated tuning on an inspected test window.

## Official reference

Delta API documentation: https://docs.delta.exchange/ (Historical OHLC
Candles, Orderbook, Trades and WebSocket sections).
