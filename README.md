# tfsa-prices

Price robot for Kian's TFSA buy-zone report on claude.ai.

- `fetch_prices.py` pulls every name in `tickers.csv` from Yahoo's batch quote feed in about 5 requests: the regular session, pre-market and after-hours, each with its own timestamp. It also pulls macro numbers (oil, yields, VIX, futures, crypto, USD/CAD) and FRED data (the high-yield spread, the 10-year and 2-year yields).
- The `prices` workflow runs it on GitHub's servers, on GitHub's own timer, a few minutes before each claude.ai report (Toronto time): 09:56 (open on weekdays, weekend on Sat/Sun), 16:04 (close, weekdays) and 19:56 (night on weekdays, the evening movement check on Sat/Sun), each with a backup run 7 minutes later that skips itself when the slot already succeeded. The repo is public so the scheduled report can read the `prices` branch without logging in; it holds no keys or account details. Each run replaces the `prices` branch with a single commit containing `tfsa_prices.json`, `tfsa_prices.csv` and `tfsa_robot_status.json`.
- The dashboard and the notifications stay on claude.ai. This repo only supplies prices.
- `config.json` holds the mover and weekend-movement thresholds.

Prices are data only: nothing here places orders or signs in to any account. Research notes, not financial advice.
- The weekend movement check compares crypto with the morning pull and with the last trading day's 16:00 ET price (from the weekday close pull, or rebuilt from Yahoo's hourly chart when no close pull ran).
