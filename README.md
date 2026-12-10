# tfsa-prices

Price robot for Kian's TFSA buy-zone report on claude.ai.

- `fetch_prices.py` pulls every name in `tickers.csv` from Yahoo's batch quote feed in about 5 requests: the regular session, pre-market and after-hours, each with its own timestamp. It also pulls macro numbers (oil, yields, VIX, futures, crypto, USD/CAD) and FRED data (the high-yield spread, the 10-year and 2-year yields).
- The `prices` workflow runs it on GitHub's servers a few minutes before each claude.ai report (Toronto time): 09:56 (open on weekdays, weekend on Sat/Sun), 16:04 (close, weekdays) and 19:56 (night on weekdays, the evening movement check on Sat/Sun). Since Dec 10, 2026 two cron-job.org jobs start it on time (a `workflow_dispatch` POST with a blank slot, so the slot comes from Toronto time): one at 09:56 and 19:56 every day, one at 16:04 Monday to Friday. They use a fine-grained token that can only start workflows on this repo (Actions read/write on tfsa-prices only; expires Dec 10, 2027, so it needs renewing before then). GitHub's own timer is kept as a backup: Dec 5-10 it started only 1 of 30 timed runs inside its window, firing hours late or not at all, but a backup that does land in time skips itself when the slot already succeeded. The repo is public so the scheduled report can read the `prices` branch without logging in; it holds no keys or account details. Each run replaces the `prices` branch with a single commit containing `tfsa_prices.json`, `tfsa_prices.csv` and `tfsa_robot_status.json`.
- The dashboard and the notifications stay on claude.ai. This repo only supplies prices.
- `config.json` holds the mover and weekend-movement thresholds.

Prices are data only: nothing here places orders or signs in to any account. Research notes, not financial advice.
- The weekend movement check compares crypto with the morning pull and with the last trading day's 16:00 ET price (from the weekday close pull, or rebuilt from Yahoo's hourly chart when no close pull ran).
