#!/usr/bin/env python3
"""TFSA price robot.

One batch pull of every watch-list price from Yahoo's quote feed (regular session, pre-market and
after-hours, each with its own timestamp), plus macro and FRED numbers. Writes tfsa_prices.json,
tfsa_prices.csv and tfsa_robot_status.json for Kian's TFSA buy-zone report on claude.ai.

Prices are data only: this never places orders and needs no account or API key.

usage: python fetch_prices.py [--slot open|close|night|weekend|weekend_check|manual] [--prev DIR] [--out DIR]
"""
import argparse
import csv
import datetime as dt
import io
import json
import os
import platform
import shutil
import sys
import time
import traceback
from collections import Counter
from zoneinfo import ZoneInfo

VERSION = "gh-1.6"
ET = ZoneInfo("America/Toronto")
UTC = dt.timezone.utc
HERE = os.path.dirname(os.path.abspath(__file__))

MACRO = {
    "brent": "BZ=F", "wti": "CL=F", "natgas": "NG=F", "gold": "GC=F", "copper": "HG=F",
    "us10y_yield": "^TNX", "us5y_yield": "^FVX", "us13w_yield": "^IRX", "us30y_yield": "^TYX",
    "vix": "^VIX", "sp500": "^GSPC", "nasdaq": "^IXIC", "tsx": "^GSPTSE",
    "sp_futures": "ES=F", "nasdaq_futures": "NQ=F",
    "bitcoin": "BTC-USD", "ether": "ETH-USD", "solana": "SOL-USD",
    "usdcad": "CAD=X", "dxy": "DX-Y.NYB", "spy": "SPY", "vt": "VT", "xiu": "XIU.TO",
}
YIELDS = {"us10y_yield", "us5y_yield", "us13w_yield", "us30y_yield"}
CRYPTO = ("bitcoin", "ether", "solana")
WEEKEND_FUTURES = {"sp_futures": "index_futures_pct", "nasdaq_futures": "index_futures_pct",
                   "brent": "oil_pct", "wti": "oil_pct", "gold": "gold_pct"}
FRED = {"hy_oas": "BAMLH0A0HYM2", "us10y": "DGS10", "us2y": "DGS2"}
DEFAULT_CONFIG = {"mover_pct": 5.0, "suspect_pct": 25.0,
                  "weekend_move": {"crypto_pct": 5.0, "index_futures_pct": 1.0, "oil_pct": 3.0, "gold_pct": 2.0}}

LOG = []


def log(msg):
    line = "%s  %s" % (dt.datetime.now(ET).strftime("%H:%M:%S"), msg)
    LOG.append(line)
    print(line, flush=True)


def ts(x):
    try:
        return dt.datetime.fromtimestamp(int(x), UTC) if x else None
    except (TypeError, ValueError, OSError):
        return None


def iso(t):
    return t.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ") if t else None


def et_txt(t):
    return t.astimezone(ET).strftime("%Y-%m-%d %H:%M ET") if t else ""


def num(x):
    try:
        v = float(x)
        return v if v == v else None  # drop NaN
    except (TypeError, ValueError):
        return None


# ----------------------------------------------------------------------------- Yahoo feed

class Yahoo:
    """Yahoo's v7 batch quote endpoint, with the cookie and crumb a browser would have."""

    def __init__(self):
        self.s = None
        self.crumb = None
        self.requests = 0

    def connect(self):
        from curl_cffi import requests as cr
        self.s = cr.Session(impersonate="chrome")
        try:
            self.s.get("https://fc.yahoo.com", timeout=15, allow_redirects=True)  # sets the cookie; a 404 is normal
        except Exception as e:  # noqa: BLE001
            log("cookie page: %s" % e)
        r = self.s.get("https://query1.finance.yahoo.com/v1/test/getcrumb", timeout=15)
        self.requests += 2
        crumb = (r.text or "").strip()
        if r.status_code != 200 or not crumb or "<" in crumb or len(crumb) > 40:
            raise RuntimeError("no crumb (HTTP %s): %r" % (r.status_code, crumb[:80]))
        self.crumb = crumb

    def quote(self, symbols, chunk=50):
        out = {}
        if self.s is None:
            self.connect()
        for i in range(0, len(symbols), chunk):
            part = symbols[i:i + chunk]
            for attempt in range(3):
                r = self.s.get("https://query1.finance.yahoo.com/v7/finance/quote",
                               params={"symbols": ",".join(part), "crumb": self.crumb, "formatted": "false",
                                       "lang": "en-US", "region": "US"}, timeout=25)
                self.requests += 1
                if r.status_code in (401, 403):
                    log("v7 HTTP %s, new crumb" % r.status_code)
                    time.sleep(5)
                    self.connect()
                    continue
                if r.status_code == 429:
                    log("v7 HTTP 429, waiting 30 s")
                    time.sleep(30)
                    continue
                r.raise_for_status()
                for q in (r.json().get("quoteResponse") or {}).get("result") or []:
                    out[q.get("symbol")] = q
                break
            time.sleep(1.2)
        return out


def yq_quote(symbols):
    """Fallback: yahooquery's own call to the same batch endpoint (raw quote dicts)."""
    from yahooquery import Ticker
    data = Ticker(symbols, asynchronous=False).quotes
    return {k: v for k, v in (data or {}).items() if isinstance(v, dict) and v.get("regularMarketPrice")}


def yf_bars(symbols):
    """Last resort, one symbol at a time: the last 1-minute bar including pre and post market."""
    import yfinance as yf
    out = {}
    for sym in symbols:
        try:
            tk = yf.Ticker(sym)
            h = tk.history(period="5d", interval="1m", prepost=True)
            if h is None or h.empty:
                continue
            last = h.iloc[-1]
            t = h.index[-1].to_pydatetime().astimezone(UTC)
            fi = tk.fast_info
            out[sym] = {"symbol": sym, "regularMarketPrice": float(last["Close"]), "regularMarketTime": int(t.timestamp()),
                        "regularMarketPreviousClose": num(getattr(fi, "previous_close", None)),
                        "currency": getattr(fi, "currency", None), "_bars": True}
        except Exception as e:  # noqa: BLE001
            log("bars %s: %s" % (sym, e))
        time.sleep(0.5)
    return out


def fetch_all(symbols, yahoo, sources):
    """Primary batch, then the yahooquery batch for misses, then per-symbol bars for what is left."""
    got = {}
    try:
        got.update(yahoo.quote(symbols))
        sources.append("v7-batch")
    except Exception as e:  # noqa: BLE001
        log("primary v7 batch failed: %s" % e)
    miss = [s for s in symbols if not num((got.get(s) or {}).get("regularMarketPrice"))]
    if miss:
        try:
            more = yq_quote(miss)
            if more:
                sources.append("yahooquery(%d)" % len(more))
            got.update(more)
        except Exception as e:  # noqa: BLE001
            log("yahooquery fallback failed: %s" % e)
    miss = [s for s in symbols if not num((got.get(s) or {}).get("regularMarketPrice"))]
    if miss and len(miss) <= 40:
        more = yf_bars(miss)
        if more:
            sources.append("yfinance-bars(%d)" % len(more))
        got.update(more)
    return got


# ----------------------------------------------------------------------------- shaping

def shape(q):
    if not q or not num(q.get("regularMarketPrice")):
        return None
    reg_t = ts(q.get("regularMarketTime"))
    d = {
        "currency": q.get("currency"), "exchange": q.get("fullExchangeName") or q.get("exchange"),
        "market_state": q.get("marketState"), "name": q.get("shortName") or q.get("longName"),
        "regular": {"price": num(q.get("regularMarketPrice")), "time": iso(reg_t),
                    "prev_close": num(q.get("regularMarketPreviousClose")),
                    "change_pct": round(num(q.get("regularMarketChangePercent")) or 0.0, 3)
                    if num(q.get("regularMarketChangePercent")) is not None else None},
        "pre": None, "post": None,
        # gh-1.4: where the price sits against the past year, from the same batch feed (percent change over 52 weeks)
        "high_52w": num(q.get("fiftyTwoWeekHigh")), "low_52w": num(q.get("fiftyTwoWeekLow")),
        "dma_200": num(q.get("twoHundredDayAverage")), "chg_52w_pct": num(q.get("fiftyTwoWeekChangePercent")),
    }
    for key, p, t in (("pre", "preMarketPrice", "preMarketTime"), ("post", "postMarketPrice", "postMarketTime")):
        if num(q.get(p)) and ts(q.get(t)):
            d[key] = {"price": num(q.get(p)), "time": iso(ts(q.get(t)))}
    on_p = next((k for k in q if k.lower().startswith("overnight") and k.lower().endswith("price")), None)
    on_t = next((k for k in q if k.lower().startswith("overnight") and k.lower().endswith("time")), None)
    if on_p and on_t and num(q.get(on_p)) and ts(q.get(on_t)):
        d["overnight"] = {"price": num(q.get(on_p)), "time": iso(ts(q.get(on_t)))}
    if q.get("_bars"):
        d["note"] = "from 1-minute bars (batch quote missed it)"
    cands = [(k, d[k]) for k in ("regular", "pre", "post") if d.get(k) and d[k].get("time")]
    k, b = max(cands, key=lambda kv: kv[1]["time"]) if cands else ("regular", d["regular"])
    d["best"] = {"price": b["price"], "session": k, "time": b["time"]}
    return d


def pt(s):
    return dt.datetime.strptime(s, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=UTC) if s else None


def mode_date(dates):
    dates = [x for x in dates if x]
    return Counter(dates).most_common(1)[0][0] if dates else None


# ----------------------------------------------------------------------------- the run

def load_config(prev):
    cfg = json.loads(json.dumps(DEFAULT_CONFIG))
    for path in (os.path.join(HERE, "config.json"),):
        try:
            user = json.load(open(path, encoding="utf-8"))
            cfg.update({k: v for k, v in user.items() if k != "weekend_move"})
            cfg["weekend_move"].update(user.get("weekend_move") or {})
        except (OSError, ValueError):
            pass
    return cfg


def load_tickers():
    rows = list(csv.DictReader(open(os.path.join(HERE, "tickers.csv"), encoding="utf-8")))
    return [r for r in rows if r.get("ticker") and r.get("yahoo")]


def auto_slot(now):
    if now.weekday() >= 5:
        return "weekend" if now.hour < 15 else "weekend_check"
    if now.hour < 12:
        return "open"
    return "close" if now.hour < 18 else "night"


def macro_block(raw, now):
    out = {}
    for key, sym in MACRO.items():
        q = raw.get(sym)
        if not q or not num(q.get("regularMarketPrice")):
            out[key] = {"yahoo": sym, "price": None, "note": "missing"}
            continue
        p, pc = num(q.get("regularMarketPrice")), num(q.get("regularMarketPreviousClose"))
        t = ts(q.get("regularMarketTime"))
        note = ""
        if key in YIELDS and p and p > 20:
            p, pc, note = p / 10, (pc / 10 if pc else pc), "divided by 10 (old x10 quoting)"
        d = {"yahoo": sym, "price": p, "prev_close": pc, "time": iso(t), "market_state": q.get("marketState")}
        if key not in YIELDS:
            d["high_52w"] = num(q.get("fiftyTwoWeekHigh"))  # gh-1.4: the report's market line needs the S&P 500's
        if key in CRYPTO and t:
            d["age_min"] = round((now - t).total_seconds() / 60, 1)
            d["fresh"] = d["age_min"] <= 15
        if note:
            d["note"] = note
        out[key] = d
    return out


def fred_block():
    from curl_cffi import requests as cr
    out = {}
    for key, series in FRED.items():
        try:
            r = cr.get("https://fred.stlouisfed.org/graph/fredgraph.csv", params={"id": series}, timeout=20,
                       impersonate="chrome")
            rows = [row for row in csv.reader(io.StringIO(r.text)) if len(row) == 2]
            last = next((row for row in reversed(rows[1:]) if row[1] not in (".", "")), None)
            out[key] = {"series": series, "value": float(last[1]) if last else None, "date": last[0] if last else None}
        except Exception as e:  # noqa: BLE001
            out[key] = {"series": series, "value": None, "date": None, "note": "fetch failed: %s" % str(e)[:80]}
    return out


def earnings_block(tickers, raw, now, prev_doc):
    """Next report dates from the same batch feed (Yahoo's earnings calendar fields), as Toronto dates, so the report
    can follow a date that moved between card refreshes at no extra request. `start` and `end` differ when Yahoo only
    has an estimated window. A name the feed gives no date for (an ETF, or a quote that came from a fallback source)
    keeps its last entry while that is still ahead."""
    prev = (prev_doc or {}).get("earnings") or {}
    today = now.astimezone(ET).date().isoformat()
    out = {}
    for r in tickers:
        q = raw.get(r["yahoo"]) or {}
        s = ts(q.get("earningsTimestampStart")) or ts(q.get("earningsTimestamp"))
        e = ts(q.get("earningsTimestampEnd")) or s
        if s:
            d = {"start": s.astimezone(ET).date().isoformat(), "end": max(s, e).astimezone(ET).date().isoformat()}
            if "isEarningsDateEstimate" in q:
                d["estimate"] = bool(q.get("isEarningsDateEstimate"))
            out[r["ticker"]] = d
        elif ((prev.get(r["ticker"]) or {}).get("end") or "") >= today:
            out[r["ticker"]] = prev[r["ticker"]]
    return out


def build(slot, tickers, raw, cfg, now, prev_doc):
    today = now.astimezone(ET).date()
    quotes = {}
    for r in tickers:
        d = shape(raw.get(r["yahoo"]))
        if d is None:
            continue
        d = dict({"yahoo": r["yahoo"], "list": r.get("list")}, **d)
        quotes[r["ticker"]] = d

    ca = lambda r: r["yahoo"].upper().endswith(".TO")
    sess = {"us": mode_date([pt(q["regular"]["time"]).astimezone(ET).date() for t, q in quotes.items()
                             if not q["yahoo"].upper().endswith(".TO") and q["regular"]["time"]]),
            "ca": mode_date([pt(q["regular"]["time"]).astimezone(ET).date() for t, q in quotes.items()
                             if q["yahoo"].upper().endswith(".TO") and q["regular"]["time"]])}
    spy = raw.get("SPY") or {}
    us_state = spy.get("marketState") or ""
    xiu = raw.get("XIU.TO") or {}
    if xiu.get("regularMarketTime"):
        sess["ca"] = ts(xiu["regularMarketTime"]).astimezone(ET).date()
    if spy.get("regularMarketTime"):
        sess["us"] = ts(spy["regularMarketTime"]).astimezone(ET).date()

    missing, stale, suspect, movers = [], [], [], []
    for r in tickers:
        t = r["ticker"]
        q = quotes.get(t)
        if not q:
            missing.append(t)
            continue
        mk = "ca" if ca(r) else "us"
        last = sess.get(mk)
        reg_t = pt(q["regular"]["time"])
        reg_d = reg_t.astimezone(ET).date() if reg_t else None
        best_t = pt(q["best"]["time"])
        q["best"]["age_min"] = round((now - best_t).total_seconds() / 60, 1) if best_t else None
        notes = [q.get("note")] if q.get("note") else []
        fresh = bool(reg_d and last and reg_d >= last)
        if not fresh:
            notes.append("last regular trade %s, the %s market's last session is %s" % (reg_d, mk.upper(), last))
        if slot in ("close", "night") and fresh and mk == "us" and us_state == "REGULAR":
            fresh = False
            notes.append("US session still open, not a final close")
        if slot in ("close", "night") and fresh and reg_t:
            lt = reg_t.astimezone(ET)
            if lt.date() == today and (lt.hour, lt.minute) < (15, 50):
                notes.append("thin trading: last regular trade %s" % lt.strftime("%H:%M ET"))
        cur = (r.get("currency") or "").upper()
        if q.get("currency") and cur and q["currency"].upper() != cur:
            notes.append("feed currency %s, list says %s" % (q["currency"], cur))
            fresh = False  # gh-1.6: a quote in the wrong currency is never usable, not just noted
        pc = q["regular"].get("prev_close")
        bp = q["best"]["price"]
        q["suspect"] = bool(pc and bp and abs(bp / pc - 1) * 100 > cfg["suspect_pct"])
        if q["suspect"]:
            suspect.append(t)
        q["fresh"] = fresh
        if not fresh:
            stale.append(t)
        # the price the report should classify by in this slot
        if slot in ("close", "weekend", "weekend_move"):
            q["use"] = {"price": q["regular"]["price"], "session": "regular", "time": q["regular"]["time"],
                        "why": "official close" if slot == "close" else "last trading day's close"}
        else:
            q["use"] = {"price": q["best"]["price"], "session": q["best"]["session"], "time": q["best"]["time"],
                        "why": "latest print" + (" (after-hours)" if q["best"]["session"] == "post" else "")}
        q["note"] = "; ".join(n for n in notes if n)
        # movers
        if slot == "night":
            if q.get("post") and q["regular"]["price"] and q["post"]["time"] and q["post"]["time"] > (q["regular"]["time"] or ""):
                mv = (q["post"]["price"] / q["regular"]["price"] - 1) * 100
                if abs(mv) >= cfg["mover_pct"]:
                    movers.append({"ticker": t, "move_pct": round(mv, 2), "from": "close", "session": "post"})
        elif slot not in ("weekend", "weekend_check", "weekend_move") and pc and q["use"]["price"]:
            mv = (q["use"]["price"] / pc - 1) * 100
            if abs(mv) >= cfg["mover_pct"]:
                movers.append({"ticker": t, "move_pct": round(mv, 2), "from": "prev_close", "session": q["use"]["session"]})
    movers.sort(key=lambda m: -abs(m["move_pct"]))

    macro = macro_block(raw, now)
    refs = (prev_doc or {}).get("refs") or {}
    if slot == "close" and now.astimezone(ET).weekday() < 5:  # crypto at the close: the weekend check compares to it
        refs = {"last_trading_close": {"date": today.isoformat(),
                                       **{k: macro[k].get("price") for k in CRYPTO}}}
    doc = {
        "schema": "tfsa-prices/1",
        "generated_at": iso(now), "generated_at_et": now.astimezone(ET).strftime("%Y-%m-%d %H:%M:%S %Z"),
        "slot": slot, "us_session": us_state or None,
        "last_session": {k: v.isoformat() if v else None for k, v in sess.items()},
        "source": None, "robot": {"version": VERSION, "computer": "github-actions" if os.environ.get("GITHUB_ACTIONS") else platform.node()},
        "counts": {"requested": len(tickers), "quoted": len(quotes), "fresh": sum(1 for q in quotes.values() if q["fresh"]),
                   "missing": missing, "stale": stale, "suspect": suspect},
        "quotes": {r["ticker"]: quotes[r["ticker"]] for r in sorted(tickers, key=lambda r: r["ticker"]) if r["ticker"] in quotes},
        "macro": macro, "fred": None, "movers": movers, "movement": None, "refs": refs,
        "earnings": earnings_block(tickers, raw, now, prev_doc),
    }
    return doc


def write_csv(doc, path):
    cols = ["ticker", "yahoo", "currency", "market_state", "use", "use_session", "use_time_et",
            "best", "best_session", "best_time_et", "regular",
            "regular_time_et", "prev_close", "change_pct", "pre", "pre_time_et", "post", "post_time_et", "fresh", "suspect"]
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(cols)
        for t, q in doc["quotes"].items():
            g = lambda k, f="price": (q.get(k) or {}).get(f)
            tm = lambda k: et_txt(pt((q.get(k) or {}).get("time")))
            u = q.get("use") or q["best"]
            w.writerow([t, q["yahoo"], q.get("currency"), q.get("market_state"), u["price"], u["session"], et_txt(pt(u.get("time"))),
                        q["best"]["price"], q["best"]["session"],
                        tm("best"), g("regular"), tm("regular"), q["regular"].get("prev_close"), q["regular"].get("change_pct"),
                        g("pre"), tm("pre"), g("post"), tm("post"), int(q["fresh"]), int(q["suspect"])])


def crypto_close_ref(yahoo, day):
    """Crypto prices at 16:00 ET on the last trading day, from Yahoo's hourly chart.
    Used by the weekend check when no weekday close pull recorded them."""
    out = {"date": day.isoformat(), "source": "hourly chart at 16:00 ET"}
    end = dt.datetime.combine(day, dt.time(16, 0), ET).astimezone(UTC).timestamp()
    for k in CRYPTO:
        try:
            r = yahoo.s.get("https://query1.finance.yahoo.com/v8/finance/chart/%s" % MACRO[k],
                            params={"range": "5d", "interval": "1h"}, timeout=20)
            yahoo.requests += 1
            res = ((r.json().get("chart") or {}).get("result") or [{}])[0]
            bars = zip(res.get("timestamp") or [], (((res.get("indicators") or {}).get("quote") or [{}])[0].get("close") or []))
            # the bar that starts at 15:00 closes at 16:00; otherwise the last bar that starts before 16:00
            best = None
            for t, c in bars:
                if c and t < end:
                    best = c
            out[k] = round(best, 2) if best else None
        except Exception as e:  # noqa: BLE001
            log("crypto close ref %s: %s" % (k, e))
            out[k] = None
    return out


# ----------------------------------------------------------------------------- the 200-week line (gh-1.3)

WEEKS = 200            # the 200-week simple average of weekly closes (split-adjusted, as charting sites show it)
WEEKLY_RANGE = "10y"   # ten years of weekly bars: the line today plus about six years of its history
RETEST_ARM = 1.15      # a retest counts only after a weekly close was at least 15% above the line ...
RETEST_TOUCH = 1.03    # ... and then a weekly low came within 3% of it, or went under it
RETEST_AFTER = 26      # how a retest went: the close 26 weeks after the touch week
WEEKLY_BUDGET_S = 330  # time allowed for the weekly pull in one run; names left over are done by the next pull


def last_completed_friday(now):
    """The Friday of the last finished trading week (a week counts as finished from Friday 18:00 Toronto)."""
    et = now.astimezone(ET)
    back = (et.weekday() - 4) % 7
    fri = et.date() - dt.timedelta(days=back)
    if back == 0 and et.hour < 18:
        fri -= dt.timedelta(days=7)
    return fri


def weekly_bars(res, through):
    """(Monday of the week, close, low) for each finished week up to `through`, one bar per week."""
    tz = ZoneInfo(((res.get("meta") or {}).get("exchangeTimezoneName")) or "America/New_York")
    q = ((res.get("indicators") or {}).get("quote") or [{}])[0]
    weeks = {}
    for t, c, lo in zip(res.get("timestamp") or [], q.get("close") or [], q.get("low") or []):
        if t is None or not num(c):
            continue
        d = dt.datetime.fromtimestamp(t, tz).date()
        mon = d - dt.timedelta(days=d.weekday())
        if mon > through:
            continue  # the week still in progress
        weeks[mon] = (mon, float(c), num(lo) or float(c))  # a later bar in the same week replaces an earlier one
    return [weeks[k] for k in sorted(weeks)]


def wma_stats(bars):
    """The 200-week line now, its 13-week slope, and every earlier retest of it with how it went."""
    closes = [c for _, c, _ in bars]
    n = len(closes)
    out = {"weeks": n}
    if n < WEEKS:
        return out
    sma = [None] * n
    run = sum(closes[:WEEKS])
    sma[WEEKS - 1] = run / WEEKS
    for i in range(WEEKS, n):
        run += closes[i] - closes[i - WEEKS]
        sma[i] = run / WEEKS
    out["value"] = round(sma[-1], 4)
    out["last_week"] = bars[-1][0].isoformat()
    out["last_close"] = round(closes[-1], 4)
    out["slope_13w_pct"] = round((sma[-1] / sma[-14] - 1) * 100, 2) if n >= WEEKS + 13 else None
    below = 0
    for i in range(n - 1, WEEKS - 2, -1):
        if closes[i] < sma[i]:
            below += 1
        else:
            break
    out["weeks_below"] = below
    eps, armed = [], False
    for i in range(WEEKS - 1, n):
        if closes[i] >= RETEST_ARM * sma[i]:
            armed = True
            continue
        if armed and bars[i][2] <= RETEST_TOUCH * sma[i]:
            after = (closes[i + RETEST_AFTER] / closes[i] - 1) * 100 if i + RETEST_AFTER < n else None
            eps.append({"week": bars[i][0].isoformat(), "close_vs_line_pct": round((closes[i] / sma[i] - 1) * 100, 1),
                        "after_26w_pct": round(after, 1) if after is not None else None})
            armed = False
    out["retests"] = len(eps)
    out["scored"] = sum(1 for e in eps if e["after_26w_pct"] is not None)
    out["held"] = sum(1 for e in eps if (e["after_26w_pct"] or 0) > 0)
    out["last_retests"] = eps[-3:]
    return out


def weekly_block(tickers, yahoo, prev_doc, now, mock=None):
    """Weekly bars change once a week: a pull recomputes the 200-week line only for a new finished week
    (or names it has not done yet) and otherwise carries the last block forward."""
    through = last_completed_friday(now)
    prev = (prev_doc or {}).get("wma200") or {}
    names = dict(prev.get("names") or {}) if prev.get("through") == through.isoformat() else {}
    todo = [r for r in tickers if r["ticker"] not in names]
    if not todo:
        return prev
    if mock is None and yahoo.s is None:
        yahoo.connect()
    t0, done, failed = time.time(), 0, []
    for r in todo:
        if time.time() - t0 > WEEKLY_BUDGET_S:
            log("200-week line: time budget used, %d names left for the next pull" % (len(todo) - done - len(failed)))
            break
        sym = r["yahoo"]
        try:
            if mock is not None:
                res = mock.get(sym)
            else:
                res = None
                for attempt in range(3):
                    resp = yahoo.s.get("https://query1.finance.yahoo.com/v8/finance/chart/%s" % sym,
                                       params={"range": WEEKLY_RANGE, "interval": "1wk", "events": "split"}, timeout=25)
                    yahoo.requests += 1
                    if resp.status_code == 429:
                        time.sleep(20)
                        continue
                    resp.raise_for_status()
                    res = ((resp.json().get("chart") or {}).get("result") or [None])[0]
                    break
                time.sleep(0.25)
            if not res:
                failed.append(r["ticker"])
                continue
            names[r["ticker"]] = wma_stats(weekly_bars(res, through))
            done += 1
        except Exception as e:  # noqa: BLE001
            failed.append(r["ticker"])
            log("200-week %s: %s" % (r["ticker"], e))
    log("200-week line: %d names computed through the week of %s, %d failed%s" % (
        done, through.isoformat(), len(failed), (": " + " ".join(failed[:20])) if failed else ""))
    return {"through": through.isoformat(), "computed_at": iso(now), "weeks_needed": WEEKS, "range": WEEKLY_RANGE,
            "rule": "weekly closes, split-adjusted; retest = a weekly low within 3% of the line after a close at least "
                    "15% above it; outcome = the close 26 weeks later",
            "names": names}


def weekend_check(prev_doc, yahoo, cfg, now, status):
    """Light 18:30 check: crypto (and Sunday futures). Returns a rewritten doc only if something moved."""
    sunday_futures = now.astimezone(ET).weekday() == 6 and now.astimezone(ET).hour >= 18
    keys = list(CRYPTO) + (list(WEEKEND_FUTURES) if sunday_futures else [])
    raw = yahoo.quote([MACRO[k] for k in keys])
    th = cfg["weekend_move"]
    morning = (prev_doc or {}).get("macro") or {}
    friday = ((prev_doc or {}).get("refs") or {}).get("last_trading_close") or {}
    last_us = ((prev_doc or {}).get("last_session") or {}).get("us")
    if last_us and friday.get("date") != last_us:  # no close pull on the last trading day: rebuild its crypto close
        friday = crypto_close_ref(yahoo, dt.date.fromisoformat(last_us))
    moves, reasons = {}, []
    for k in keys:
        q = raw.get(MACRO[k]) or {}
        p = num(q.get("regularMarketPrice"))
        if not p:
            continue
        if k in CRYPTO:
            for label, ref in (("since the morning update", (morning.get(k) or {}).get("price")),
                               ("since the last trading-day close", friday.get(k))):
                if ref:
                    mv = (p / ref - 1) * 100
                    moves["%s %s" % (k, label)] = round(mv, 2)
                    if abs(mv) >= th["crypto_pct"]:
                        reasons.append("%s %+.1f%% %s" % (k, mv, label))
        else:
            ref = num(q.get("regularMarketPreviousClose"))
            if ref:
                mv = (p / ref - 1) * 100
                moves["%s vs Friday settle" % k] = round(mv, 2)
                if abs(mv) >= th[WEEKEND_FUTURES[k]]:
                    reasons.append("%s %+.1f%% vs Friday settle" % (k, mv))
    status["movement_check"] = {"at": iso(now), "triggered": bool(reasons), "moves": moves, "reasons": reasons,
                                "baselines": {"morning": {k: (morning.get(k) or {}).get("price") for k in CRYPTO},
                                              "last_trading_close": friday}}
    if not reasons:
        return None
    doc = json.loads(json.dumps(prev_doc))
    full = yahoo.quote(list(MACRO.values()))
    doc["macro"] = macro_block(full, now)
    doc["fred"] = fred_block()
    doc["slot"] = "weekend_move"
    doc["generated_at"] = iso(now)
    doc["generated_at_et"] = now.astimezone(ET).strftime("%Y-%m-%d %H:%M:%S %Z")
    doc["movement"] = {"triggered": True, "reasons": reasons, "moves": moves}
    for q in doc["quotes"].values():
        q["note"] = "; ".join(filter(None, [q.get("note"), "stock quote kept from the morning update (no weekend trading)"]))
    return doc


def close_wait(slot, et):
    """Seconds to wait before a close pull. Closing auctions keep settling for a few minutes after 16:00: on Dec 10, 2026
    24 of 209 names ended up to 0.3% away from a 16:04 pull. A pull that starts between 16:00:00 and 16:07:29 waits until
    16:07:30, which still lands before the 16:10 report."""
    sec = et.minute * 60 + et.second
    return 450 - sec if slot == "close" and et.hour == 16 and sec < 450 else 0


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--slot", default="")
    ap.add_argument("--prev", default="prev")
    ap.add_argument("--out", default="out")
    ap.add_argument("--mock", help="raw quote JSON for offline tests")
    ap.add_argument("--mock-weekly", dest="mock_weekly", help="weekly chart results by Yahoo symbol, for offline tests")
    a = ap.parse_args()
    t0 = time.time()
    now = dt.datetime.now(UTC)
    slot = (a.slot or "").strip() or auto_slot(now.astimezone(ET))
    wait = close_wait(slot, now.astimezone(ET)) if not a.mock else 0
    if wait:
        log("close pull: waiting %d s for the official closing prices to settle" % wait)
        time.sleep(wait)
        now = dt.datetime.now(UTC)
    os.makedirs(a.out, exist_ok=True)
    prev_doc = None
    try:
        prev_doc = json.load(open(os.path.join(a.prev, "tfsa_prices.json"), encoding="utf-8"))
    except (OSError, ValueError):
        pass
    cfg = load_config(a.prev)
    tickers = load_tickers()
    status = {"last_attempt": iso(now), "slot": slot, "ok": False, "requested": len(tickers), "errors": [],
              "robot": VERSION, "movement_check": None}
    try:
        prev_status = json.load(open(os.path.join(a.prev, "tfsa_robot_status.json"), encoding="utf-8"))
        status["last_success"] = prev_status.get("last_success")
    except (OSError, ValueError):
        status["last_success"] = None
    yahoo = Yahoo()
    doc = None
    try:
        if slot == "weekend_check" and prev_doc:
            doc = weekend_check(prev_doc, yahoo, cfg, now, status)
            if doc is not None:
                status.update(ok=True, quoted=doc["counts"]["quoted"], fresh=doc["counts"]["fresh"], source=doc.get("source"))
            else:  # nothing moved: keep the price files as they are
                for fn in ("tfsa_prices.json", "tfsa_prices.csv"):
                    if os.path.exists(os.path.join(a.prev, fn)):
                        shutil.copy(os.path.join(a.prev, fn), os.path.join(a.out, fn))
                status.update(ok=True, quoted=(prev_doc.get("counts") or {}).get("quoted"),
                              fresh=(prev_doc.get("counts") or {}).get("fresh"))
        else:
            if slot == "weekend_check":
                slot = status["slot"] = "weekend"
            symbols = [r["yahoo"] for r in tickers]
            symbols += [s for s in MACRO.values() if s not in symbols]
            sources = []
            if a.mock:
                raw = json.load(open(a.mock, encoding="utf-8"))
                sources.append("mock")
            else:
                raw = fetch_all(symbols, yahoo, sources)
            doc = build(slot, tickers, raw, cfg, now, prev_doc)
            # retries inside the slot: missing, stale and suspect names, through the fallbacks
            for attempt in range(2):
                redo = doc["counts"]["missing"] + doc["counts"]["suspect"]
                if slot in ("close", "night"):  # the feed can lag a few minutes in posting the official close
                    redo += [t for t in doc["counts"]["stale"] if t not in redo]
                if not redo or a.mock:
                    break
                status["retries"] = attempt + 1
                log("retry %d for %d names: %s" % (attempt + 1, len(redo), " ".join(redo[:30])))
                time.sleep(30 if slot != "manual" else 10)
                ymap = {r["ticker"]: r["yahoo"] for r in tickers}
                again = yahoo.quote([ymap[t] for t in redo], chunk=25)
                still = [ymap[t] for t in redo if not num((again.get(ymap[t]) or {}).get("regularMarketPrice"))]
                if still:
                    try:
                        again.update(yq_quote(still))
                    except Exception as e:  # noqa: BLE001
                        log("retry yahooquery: %s" % e)
                for s, q in again.items():
                    if num(q.get("regularMarketPrice")):
                        raw[s] = q
                doc = build(slot, tickers, raw, cfg, now, prev_doc)
            doc["source"] = "yahoo: " + ", ".join(sources) + versions()
            if not a.mock:  # Brent's last daily closes, for the "+12% in 5 sessions" oil rule
                try:
                    r = yahoo.s.get("https://query1.finance.yahoo.com/v8/finance/chart/BZ=F",
                                    params={"range": "15d", "interval": "1d"}, timeout=20)
                    yahoo.requests += 1
                    res = (r.json().get("chart") or {}).get("result") or [{}]
                    cl = [c for c in (((res[0].get("indicators") or {}).get("quote") or [{}])[0].get("close") or []) if c]
                    doc["macro"]["brent"]["closes"] = [round(c, 2) for c in cl[-8:]]
                except Exception as e:  # noqa: BLE001
                    log("brent history: %s" % e)
            doc["fred"] = {} if a.mock else fred_block()
            try:
                mock_w = json.load(open(a.mock_weekly, encoding="utf-8")) if a.mock_weekly else None
                if a.mock and mock_w is None:
                    doc["wma200"] = (prev_doc or {}).get("wma200")
                else:
                    doc["wma200"] = weekly_block(tickers, yahoo, prev_doc, now, mock_w)
            except Exception as e:  # noqa: BLE001
                log("200-week line: %s" % e)
                doc["wma200"] = (prev_doc or {}).get("wma200")
            status.update(ok=doc["counts"]["quoted"] >= 150, quoted=doc["counts"]["quoted"], fresh=doc["counts"]["fresh"],
                          source=doc["source"])
            if not status["ok"]:
                status["errors"].append("only %d of %d names quoted" % (doc["counts"]["quoted"], len(tickers)))
        if doc is not None and (status["ok"] or not prev_doc):
            doc["robot"]["seconds"] = round(time.time() - t0, 1)
            json.dump(doc, open(os.path.join(a.out, "tfsa_prices.json"), "w", encoding="utf-8"), indent=1, ensure_ascii=False)
            write_csv(doc, os.path.join(a.out, "tfsa_prices.csv"))
        elif doc is not None and prev_doc:  # a failed run never replaces good prices
            for fn in ("tfsa_prices.json", "tfsa_prices.csv"):
                if os.path.exists(os.path.join(a.prev, fn)):
                    shutil.copy(os.path.join(a.prev, fn), os.path.join(a.out, fn))
    except Exception as e:  # noqa: BLE001
        status["errors"].append("%s: %s" % (type(e).__name__, e))
        log(traceback.format_exc())
        for fn in ("tfsa_prices.json", "tfsa_prices.csv"):
            if prev_doc and os.path.exists(os.path.join(a.prev, fn)) and not os.path.exists(os.path.join(a.out, fn)):
                shutil.copy(os.path.join(a.prev, fn), os.path.join(a.out, fn))
    if status["ok"]:
        status["last_success"] = iso(now)
    status["seconds"] = round(time.time() - t0, 1)
    status["yahoo_requests"] = yahoo.requests
    status["log_tail"] = LOG[-25:]
    json.dump(status, open(os.path.join(a.out, "tfsa_robot_status.json"), "w", encoding="utf-8"), indent=1)
    for fn in ("tickers.csv", "config.json"):
        if os.path.exists(os.path.join(HERE, fn)):
            shutil.copy(os.path.join(HERE, fn), os.path.join(a.out, fn))
    log("slot %s · ok %s · %s/%s quoted · %s fresh · %s Yahoo requests · %.1f s" % (
        status["slot"], status["ok"], status.get("quoted"), status["requested"], status.get("fresh"),
        yahoo.requests, status["seconds"]))
    return 0  # the status file carries success or failure; the workflow still publishes it


def versions():
    out = []
    for mod in ("curl_cffi", "yahooquery", "yfinance"):
        try:
            out.append("%s %s" % (mod, __import__(mod).__version__))
        except Exception:  # noqa: BLE001
            pass
    return " (" + ", ".join(out) + ")" if out else ""


if __name__ == "__main__":
    sys.exit(main())
