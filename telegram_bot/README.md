# AI Trading Hunter — Telegram Paper Bot

This is an **offline educational paper-trading simulator**. It does not connect to Polymarket, any exchange, wallet, blockchain, or real-money order endpoint. The demo markets and prices are fictional.

## Run locally
1. Create a Telegram bot with [@BotFather](https://t.me/BotFather).
2. Copy `.env.example` to `.env` and set `TELEGRAM_BOT_TOKEN`.
3. Install Python 3.12+, then run:
   `pip install -r requirements.txt`
   `python bot.py`

## Commands
- `/markets` — fictional demo markets
- `/signals` — illustrative signals, not real market data
- `/paperbuy DEMO1 YES 10` — open a virtual position
- `/portfolio`, `/trades`, `/sell POSITION_ID`
- `/performance`, `/risk 2`, `/stop`, `/resume`, `/resetdemo`

The default virtual balance is 1,000 units. Position size is capped at the configured percentage of the virtual balance (default 2%, maximum 10%). Data is stored in SQLite.

## Deployment
Deploy the folder as a Docker worker on a hosting provider that supports persistent storage. Set `TELEGRAM_BOT_TOKEN` and optionally `ADMIN_CHAT_ID` as encrypted environment variables. Mount persistent storage for `paper_trading.db`.

## Safety
Never commit bot tokens, wallet seed phrases, private keys, or API credentials. This project intentionally has no real trading implementation. Respect the laws and platform terms that apply to your location. Do not use VPNs or proxies to evade geographic restrictions.
