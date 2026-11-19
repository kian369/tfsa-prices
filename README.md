# tfsa-prices

Price robot for Kian's TFSA buy-zone report on claude.ai.

- `fetch_prices.py` pulls every name in `tickers.csv` from Yahoo's batch quote feed in about 5 requests: the regular session, pre-market and after-hours, each with its own timestamp. It also pulls macro numbers (oil, yields, VIX, futures, crypto, USD/CAD) and FRED data (the high-yield spread, the 10-year and 2-year yields).
- The `prices` workflow runs it on GitHub's servers. The report on claude.ai starts the workflow a few minutes before each report: weekdays at the open, close and night; weekends in the morning, plus an evening movement check. Each run replaces the `prices` branch with a single commit containing `tfsa_prices.json`, `tfsa_prices.csv` and `tfsa_robot_status.json`.
- The dashboard and the notifications stay on claude.ai. This repo only supplies prices.
- `config.json` holds the mover and weekend-movement thresholds.

Prices are data only: nothing here places orders or signs in to any account. Research notes, not financial advice.
