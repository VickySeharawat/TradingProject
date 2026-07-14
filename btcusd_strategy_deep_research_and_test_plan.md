# BTCUSD Strategy Deep Research and Frozen Test Plan

Research frozen: 13 July 2026  
Instrument: Delta Exchange India BTCUSD perpetual  
Available dataset: 180 days of complete 1-minute traded-price candles  
Purpose: software and strategy research; not financial advice

## Executive conclusion

There is no academically established “best” Bitcoin trading strategy and no
credible source supports targeting a 70% win rate in isolation. The most
defensible strategy family that the current application can implement is
**medium-horizon trend following**, represented by moving-average direction and
trading-range breakouts, with conservative transaction costs and volatility or
trend-strength filters.

The literature is not one-sided. Some studies report strong momentum and moving
average results, while other broad studies find no Bitcoin predictability out of
sample or show that transaction costs remove the edge. Therefore this plan tests
four small, pre-declared hypotheses and preserves a final chronological holdout.
It does not search arbitrary combinations of every indicator.

## What the strongest sources say

### 1. Cryptocurrency time-series momentum exists, but it is not a guarantee

Liu and Tsyvinski find a strong cryptocurrency-specific time-series momentum
effect. Their paper was subsequently published in *The Review of Financial
Studies*. This supports testing trend persistence, but it does not specify our
exchange, one-hour timeframe, execution model, or stop distances.

Source: [NBER — Risks and Returns of Cryptocurrency](https://www.nber.org/papers/w24877)

The broader time-series momentum literature also finds that an asset's own past
return can predict its future return across futures and forwards. This is useful
economic motivation for long/short trend rules, not proof of BTCUSD profitability.

Source: [AQR/JFE — Time Series Momentum](https://www.aqr.com/insights/research/journal-article/time-series-momentum)

### 2. Moving averages have direct high-frequency Bitcoin evidence

Corbet, Eraslan, Lucey, and Sensoy test moving-average oscillator and trading
range-breakout rules on 1-minute Bitcoin data from 2014–2018. Variable-length
moving averages perform best in their sample, and a 1% band is used to reduce
whipsaw. Buy signals are stronger than sell signals in their results.

Source: [Finance Research Letters paper](https://doras.dcu.ie/25053/1/The_effectiveness_of_technical_trading_rules_in_cryptocurrency_markets%5B1%5D.pdf)

This motivates EMA direction and range-breakout candidates. Our Builder does not
currently implement an MA percentage band as a separate numeric output, so the
frozen test uses ADX as a trend-strength/whipsaw filter and records the missing
band as an application limitation.

### 3. Broad searches can work, but data mining must be controlled

A 2024 study evaluates 75,360 rules, accounts for transaction costs and multiple
hypothesis testing, and reports that selected portfolios can outperform Bitcoin
buy-and-hold out of sample on a risk-adjusted basis. It also summarizes earlier
evidence that daily rules tend to be more robust to costs than very high-frequency
rules.

Source: [International Review of Financial Analysis — Are simple technical trading rules profitable in bitcoin markets?](https://www.sciencedirect.com/science/article/abs/pii/S1059056024003010)

Our dataset is only 180 days, so copying a 75,360-rule search would create much
greater overfitting risk than the paper's 2012–2022 sample. We therefore test a
small frozen set rather than claiming that more combinations are better.

### 4. Negative evidence is material

Hudson and Urquhart examine almost 15,000 rules. Although in-sample
predictability appears across cryptocurrencies, they report no Bitcoin
predictability in the out-of-sample period and emphasize that costs can eliminate
technical-rule profits.

Source: [Annals of Operations Research — Technical trading and cryptocurrencies](https://link.springer.com/article/10.1007/s10479-019-03357-1)

This is why the final holdout, realistic costs, minimum trade count, and adverse
fill stress are mandatory.

### 5. Volatility management is plausible but mixed

Moreira and Muir find that reducing risk when volatility is high can improve
risk-adjusted portfolio returns across several traditional factors.

Source: [NBER — Volatility Managed Portfolios](https://www.nber.org/papers/w22208)

Recent cryptocurrency research finds momentum crash risk and some benefits from
volatility management, but also describes look-ahead concerns, unstable
out-of-sample parameters, and cases where risk management does not create
positive returns.

Source: [Financial Markets and Portfolio Management — Cryptocurrency momentum has (not) its moments](https://link.springer.com/article/10.1007/s11408-025-00474-9)

The current Builder backtester has fixed price-distance stops rather than
point-in-time ATR-multiple stops. We can use ATR only as an entry filter today;
true volatility-scaled sizing and exits require a separately tested application
feature and will not be simulated by pretending fixed stops are ATR stops.

## Exchange and execution facts

Delta's official API supports BTCUSD historical OHLC candles and returns at most
2,000 candles per response. The downloaded local dataset was chunked and then
verified for gaps and duplicates.

Source: [Delta Exchange API — Historical OHLC candles](https://docs.delta.exchange/)

BTCUSD perpetual taker fees are 0.05% and maker fees are 0.02%; 18% GST applies
to trading fees. The primary model therefore uses 6 basis points per side for a
taker fill, plus 3 basis points per side of slippage. Delta documents an 8-hour
BTCUSD funding interval, so funding cannot honestly be ignored for longer holds.

Sources: [Delta fee schedule](https://www.delta.exchange/fees),
[BTCUSD contract specification](https://prod-mobile-india.delta.exchange/contracts),
[Delta perpetual funding guide](https://guides.delta.exchange/delta-exchange-india-user-guide/derivatives-guide/docs)

## Frozen hypotheses

All signals use completed candles and enter on the following candle's open.

| ID | Hypothesis | Builder rules | Rationale |
|---|---|---|---|
| H1 | Variable MA trend | EMA fast/slow direction | Closest supported form of the strongest Corbet et al. rule |
| H2 | Filtered MA trend | EMA direction + ADX >= 20 | Attempts to reduce whipsaw without inventing an MA-band output |
| H3 | Confirmed trend | EMA + MACD agreement, ADX >= 20 | Momentum confirmation with a trend-strength gate |
| H4 | Breakout trend | 20-candle range breakout + EMA agreement | Directly represents the support/resistance family in the literature |

Timeframes tested: 1 hour and 4 hours. The 4-hour version is retained only if
the final holdout has at least 12 trades; the 1-hour version requires at least 20.

EMA parameter pairs: 9/21 and 20/50. These are common short/medium trend horizons
already supported by the application. MACD remains 12/26/9, ADX remains 14, and
range breakout remains 20. No other indicator parameters will be optimized.

Risk grid, selected only on development data:

- stop distance: 500, 750, 1,000, 1,500, or 2,000 BTCUSD points;
- target distance: 400, 500, 750, 1,000, 1,500, or 2,000 points;
- opposite confirmed signal also exits/reverses, matching the current backtester.

This grid may find a high win-rate configuration by using a smaller target than
stop, but it qualifies only if expectancy remains positive after costs and the
profit factor is at least 1.10. A 70% win rate with negative expectancy fails.

## Frozen data split

After indicator warmup:

- first 60%: training;
- next 20%: chronological validation;
- newest 20%: final untouched holdout;
- the final holdout is evaluated once after a winner is selected using only
  training and validation.

Candidate ranking requires:

- positive expectancy in both training and validation;
- profit factor >= 1.05 in both development partitions;
- at least 30 training and 12 validation trades;
- ranking priority: minimum partition profit factor, then minimum expectancy,
  then minimum win rate, then drawdown;
- 70% win rate is a requested secondary target, not the primary objective.

## Final pass requirements

The selected strategy passes research only when the final holdout has:

- at least 20 trades for 1-hour or 12 trades for 4-hour signals;
- win rate >= 70% for the user's requested target;
- positive expectancy after fees, slippage, and funding approximation;
- profit factor >= 1.10;
- non-catastrophic results under higher costs and adverse fills;
- no data-integrity, look-ahead, or cached-vs-normal-backtester mismatch.

If no candidate meets these requirements, the correct result is “70% not
honestly achieved.” We may keep the strongest candidate as a non-active research
draft, but it must not be promoted to paper, testnet, or live trading.

## Application coverage

The Builder can honestly test completed-candle EMA, SuperTrend, MACD, VWAP,
range breakout, HH/LL structure, order-block, volume, RSI, ATR, Bollinger,
stochastic, and ADX evidence. Order-book imbalance, funding-rate signals, and
open-interest-change signals require their own synchronized point-in-time history
and are excluded from this OHLCV-only comparison. Exclusion is safer than filling
missing historical evidence with current values.

The research-selected strategy will still be saved through the Strategy Library,
rendered on the advanced Builder Canvas, and verified through the normal backend
and UI backtest paths. It remains paper-only unless all existing promotion gates
pass later.

## Completed test result — 13 July 2026

The frozen comparison evaluated 16 structures: four research hypotheses, two EMA
horizons, and two timeframes. Each structure used the 30 pre-declared stop/target
pairs, for 480 candidates in total. Five candidates met the development-only
eligibility criteria.

The selected development winner was:

- hypothesis: H4 breakout trend;
- timeframe: 1 hour;
- entry: EMA 20/50 and 20-candle range breakout must agree;
- stop: 1,500 BTCUSD points;
- target: 2,000 BTCUSD points;
- modeled execution: next open, 6 bps fee per side, 3 bps slippage per side,
  and 1 bp funding approximation per trade.

| Partition | Trades | Win rate | Net PnL | Expectancy | Profit factor | Max drawdown |
|---|---:|---:|---:|---:|---:|---:|
| Development | 89 | 48.31% | 10,451.94 | 117.44 | 1.1480 | 16,560.53 |
| Final audit period | 16 | 37.50% | -2,137.12 | -133.57 | 0.8223 | 5,507.77 |
| High-cost stress | 17 | 29.41% | -8,134.67 | -478.51 | 0.4793 | 8,621.87 |
| Adverse-fill stress | 16 | 25.00% | -9,394.06 | -587.13 | 0.3858 | 9,894.70 |

Only 4 of 8 development walk-forward segments were profitable. The selected
strategy therefore fails stability, holdout profitability, sample-size, win-rate,
expectancy, profit-factor, and stress requirements. It remains a non-active draft.

### Holdout audit limitation

An earlier broad optimizer was interrupted at the tool layer but continued as a
background process and completed before it was discovered and stopped. Its own
selection was frozen before it evaluated the same newest 20% period, and its
result was not inspected or used when the web-research hypotheses above were
defined. Nevertheless, that date range is no longer globally untouched.

The broad search's apparent 87.5% win rate came from only eight trades and still
had negative expectancy of -81.99, so it did not satisfy the requested target.
No further tuning will be done against this date range. The next genuinely unseen
evaluation must use candles arriving after 13 July 2026 through forward paper
tracking or a later newly downloaded period.

### Decision

**A robust 70% win-rate strategy was not found.** Neither a low-trade-count high
win rate with negative expectancy nor a development-profitable strategy that
fails the audit period is suitable for promotion. `crypto_default` remains active;
live and testnet promotion remain locked.
