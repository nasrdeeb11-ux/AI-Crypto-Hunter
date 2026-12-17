# Historical strategy testing

The `/backtest` command is a read-only research tool. It downloads only completed public Binance Spot candles and simulates long-only entries locally. No order is sent to Binance.

Compared strategies:
1. EMA 9/21 crossover.
2. EMA 9/21 crossover with RSI between 50 and 68.
3. EMA + RSI with volume at least 1.2 times the preceding 20-candle average.

Signals are evaluated after a candle closes and entries occur at the next candle open. The simulation charges 0.10% fees and 0.05% slippage on both sides, with a 1.5 ATR stop and 3 ATR target. When a candle touches both stop and target, the stop is assumed to execute first. Results include net return, win rate, profit factor, and maximum drawdown.

A historical result is not a prediction. Evaluate multiple market regimes and out-of-sample periods, then continue paper trading before changing any live signal rules. All trading remains virtual.


## Five-minute binary ladder research mode

Use `/quantbacktest BTCUSDT 1000` to compare the three existing EMA strategies with a paper-only UP/DOWN limit-ladder model over Binance 1-minute Spot candles. The simulator groups complete five-candle windows into five-minute rounds, cancels its modeled resting orders for the final minute, assumes a configurable 25% fill fraction to reflect unknown queue execution, applies a modeled 0.10% fee, and caps intended exposure at 2% of current paper equity per round.

Important limitations: Binance candles do not contain Polymarket binary-contract quotes, order-book depth, spread, queue position, or five-second order events. The binary probability is an explicitly approximate zero-drift volatility proxy derived from the underlying spot path. A candle-touch is not proof of a real fill. Results are research diagnostics only and must not be interpreted as a Polymarket replay, a profitability claim, or an instruction to trade. No Polymarket endpoint, account, wallet, API key, or order execution is used. All positions settle only inside the local simulation.
