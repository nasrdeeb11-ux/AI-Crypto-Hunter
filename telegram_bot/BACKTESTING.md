# Historical strategy testing

The `/backtest` command is a read-only research tool. It downloads only completed public Binance Spot candles and simulates long-only entries locally. No order is sent to Binance.

Compared strategies:
1. EMA 9/21 crossover.
2. EMA 9/21 crossover with RSI between 50 and 68.
3. EMA + RSI with volume at least 1.2 times the preceding 20-candle average.

Signals are evaluated after a candle closes and entries occur at the next candle open. The simulation charges 0.10% fees and 0.05% slippage on both sides, with a 1.5 ATR stop and 3 ATR target. When a candle touches both stop and target, the stop is assumed to execute first. Results include net return, win rate, profit factor, and maximum drawdown.

A historical result is not a prediction. Evaluate multiple market regimes and out-of-sample periods, then continue paper trading before changing any live signal rules. All trading remains virtual.
