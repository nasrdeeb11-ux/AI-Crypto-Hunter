# AI Crypto Hunter — Development Roadmap

## Operating rule
- Paper trading only. No exchange order-placement endpoints, API trading keys, or real-money execution.
- Public market data is read-only; simulated fills must include fees, spread, slippage, and latency assumptions.
- Every new signal and strategy must be measurable, logged, and tested before it can influence paper positions.

## Phase 1 — Telegram navigation and reliability
- Give every dashboard section a dedicated detail screen with an arrow-style entry and a clear return-to-home action.
- Keep callbacks within Telegram's callback-data limits and avoid mutating private python-telegram-bot context fields.
- Add tests for menu construction, callback routing, access control, and malformed callback payloads.
- Verify the deployed Render commit and Telegram polling health before calling the feature live.

## Phase 2 — Decision support
- Multi-timeframe market context (5m, 15m, 1h, 4h) with explicit agreement/conflict reporting.
- Opportunity scanner with configurable liquidity, spread, volume, volatility, and signal-quality filters.
- Order-flow metrics from public depth/trade streams, clearly labeled as estimates rather than Bookmap-native data.
- Confidence score calibrated against out-of-sample outcomes; never present it as a guaranteed probability.

## Phase 3 — Risk and paper-position monitoring
- Position detail screen: entry, mark price, quantity, gross/net P&L, fees, stop, target, and holding time.
- Paper-only stop/target simulation and alerts for invalidated signals, volatility spikes, and liquidity deterioration.
- Daily loss guard, position sizing, exposure limits, and a kill switch that blocks new simulated entries.

## Phase 4 — Research lab and learning loop
- Walk-forward and out-of-sample backtests with fees, spread, slippage, and drawdown statistics.
- Compare strategies by expectancy, profit factor, max drawdown, Sharpe-like risk-adjusted return, and sample size.
- Store a trade journal with entry rationale, exit rationale, market regime, and post-trade review.
- Do not auto-promote strategies from a single backtest; require minimum sample sizes and stable validation.

## Phase 5 — Context and reporting
- Add news/sentiment only from attributable, reliable sources and display source timestamps.
- Add liquidity/volatility regime summaries and a daily/weekly Telegram report.
- Cache market data, handle reconnects/rate limits, and expose health/status diagnostics.

## Release gates
1. Unit tests pass.
2. Integration tests cover Telegram callbacks and data-source failures.
3. Backtests include realistic costs and out-of-sample validation.
4. Render deploy is confirmed on the intended commit.
5. Telegram smoke test confirms menu navigation and paper-only behavior.

## Explicit non-goals
- No real-money trading.
- No storing exchange withdrawal permissions or trading API secrets.
- No claims that heuristic order-flow signals are equivalent to Bookmap's proprietary visualization.
