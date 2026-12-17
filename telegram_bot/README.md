# AI Crypto Hunter V2 — Telegram Paper Trading Bot

Read-only Binance Spot market data, technical signals, a virtual portfolio, and historical strategy comparison. **No real-money order endpoints, exchange trading keys, wallets, or live order execution are implemented.**

## Telegram commands
- `/markets` — current Binance Spot prices
- `/cryptosignals` — technical scan of liquid USDT pairs
- `/backtest [SYMBOL] [INTERVAL] [CANDLES]` — compare three historical strategies; example: `/backtest BTCUSDT 1h 500`
- `/autostart`, `/autostop` — periodic signal notifications
- `/paperbuy SYMBOL BUY AMOUNT`, `/portfolio`, `/trades`, `/sell POSITION_ID`
- `/performance`, `/risk 2`, `/stop`, `/resume`, `/resetdemo`

## Backtest methodology
The backtester compares EMA 9/21 crossover, EMA crossover with RSI 50–68, and EMA+RSI with a 1.2x relative-volume filter. It uses closed Binance candles only, enters at the next candle open, applies 0.10% fee per side and 0.05% slippage per side, and simulates a 1.5 ATR stop and 3 ATR target. If stop and target are both touched within one candle, the conservative assumption is that the stop is hit first. Metrics include net return, win rate, profit factor, and maximum drawdown.

Backtest results are historical simulations, not forecasts or guarantees. A strategy must be checked on out-of-sample data and paper-traded before any consideration of future use.

## Deployment
The Telegram bot runs from this folder. Configure `TELEGRAM_BOT_TOKEN`, optionally `ADMIN_CHAT_ID`, and persistent storage for `paper_trading.db` in the hosting service. Do not commit secrets.

## Safety
All orders and balances are virtual. Binance access is public market-data-only. This project intentionally has no real-money trading implementation.
