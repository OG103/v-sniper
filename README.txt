V-SNIPER V2 — Solana Telegram alerts, manual Phantom swaps
1. Create a bot with Telegram @BotFather and send it /start.
2. Copy .env.example to .env and fill in token and chat ID privately.
3. Install Python 3.10+ and run python -m pip install -r requirements.txt
4. Run python bot.py. Keep the process running.
The Phantom browse link opens Jupiter with the token mint in the swap URL; verify the mint and quote before approving anything. If the link fails, copy the mint into Phantom manually.
Discovery uses DexScreener profiles, boosts and Pump.fun search, not a direct launch stream. Unindexed launches and tokens without sufficient liquidity or market data will be missed. Paid boosts are not endorsements. Early/trending categories use pair age, not verified token creation time. RugCheck summary is a limited screen, not an audit. Alerts use observed prices, not executable quotes. No trades or wallet credentials. Active alerts expire after 24 hours. State is stored locally in state.json; preserve it across restarts.
Live API and mobile deep link behavior have not been tested. Paper-test before trading.
