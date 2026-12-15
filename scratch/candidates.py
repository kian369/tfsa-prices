"""One-off research pull (Dec 15, 2026): quotes, key fundamentals and the 200-week line for candidate tickers.
Not part of the robot; the workflow that runs it is manual only and writes nothing to the repo."""
import datetime as dt, json, sys, time
from zoneinfo import ZoneInfo
sys.path.insert(0, ".")
import fetch_prices as fp

syms = sys.argv[1].split()
now = dt.datetime.now(ZoneInfo("America/Toronto"))
y = fp.Yahoo(); y.connect()
keep = ["longName", "fullExchangeName", "quoteType", "currency", "regularMarketPrice", "regularMarketTime",
        "fiftyTwoWeekHigh", "fiftyTwoWeekLow", "fiftyDayAverage", "twoHundredDayAverage", "marketCap",
        "trailingPE", "forwardPE", "epsTrailingTwelveMonths", "epsForward", "epsCurrentYear", "priceToBook",
        "dividendYield", "trailingAnnualDividendYield", "averageAnalystRating", "earningsTimestamp",
        "sharesOutstanding", "financialCurrency"]
q = y.quote(syms)
out = {"pulled_at": fp.iso(now), "names": {}}
mods = "financialData,defaultKeyStatistics,summaryDetail,earningsTrend,assetProfile"
through = fp.last_completed_friday(now)
for s in syms:
    r = {"quote": {k: (q.get(s) or {}).get(k) for k in keep}}
    try:
        resp = y.s.get("https://query1.finance.yahoo.com/v10/finance/quoteSummary/%s" % s,
                       params={"modules": mods, "crumb": y.crumb, "formatted": "false"}, timeout=25)
        res = ((resp.json().get("quoteSummary") or {}).get("result") or [None])[0] or {}
        fd, ks, sd = res.get("financialData") or {}, res.get("defaultKeyStatistics") or {}, res.get("summaryDetail") or {}
        ap = res.get("assetProfile") or {}
        tr = {t.get("period"): {"growth": t.get("growth"), "rev_growth": (t.get("revenueEstimate") or {}).get("growth"),
                                "eps_avg": (t.get("earningsEstimate") or {}).get("avg")}
              for t in (res.get("earningsTrend") or {}).get("trend") or []}
        r["fund"] = {
            "sector": ap.get("sector"), "industry": ap.get("industry"), "country": ap.get("country"),
            "employees": ap.get("fullTimeEmployees"),
            "revenue": fd.get("totalRevenue"), "rev_growth": fd.get("revenueGrowth"), "eps_growth": fd.get("earningsGrowth"),
            "gross_m": fd.get("grossMargins"), "op_m": fd.get("operatingMargins"), "net_m": fd.get("profitMargins"),
            "ebitda_m": fd.get("ebitdaMargins"), "roe": fd.get("returnOnEquity"), "roa": fd.get("returnOnAssets"),
            "cash": fd.get("totalCash"), "debt": fd.get("totalDebt"), "fcf": fd.get("freeCashflow"),
            "ocf": fd.get("operatingCashflow"), "d_e": fd.get("debtToEquity"), "current_ratio": fd.get("currentRatio"),
            "target_mean": fd.get("targetMeanPrice"), "target_n": fd.get("numberOfAnalystOpinions"),
            "rec": fd.get("recommendationKey"), "beta": ks.get("beta") or sd.get("beta"),
            "peg": ks.get("pegRatio"), "ev_ebitda": ks.get("enterpriseToEbitda"), "ev_rev": ks.get("enterpriseToRevenue"),
            "insiders": ks.get("heldPercentInsiders"), "fwd_eps": ks.get("forwardEps"), "payout": sd.get("payoutRatio"),
            "trend": tr,
        }
    except Exception as e:  # noqa: BLE001
        r["fund_err"] = str(e)[:200]
    time.sleep(0.4)
    try:
        resp = y.s.get("https://query1.finance.yahoo.com/v8/finance/chart/%s" % s,
                       params={"range": "10y", "interval": "1wk", "events": "split"}, timeout=25)
        res = ((resp.json().get("chart") or {}).get("result") or [None])[0]
        if res:
            bars = fp.weekly_bars(res, through)
            w = fp.wma_stats(bars)
            closes = [c for _, c, _ in bars]
            if len(closes) > 260:
                w["cagr_5y_pct"] = round(((closes[-1] / closes[-261]) ** (1 / 5) - 1) * 100, 1)
            w["ath_10y"] = round(max(closes), 2) if closes else None
            w["dd_from_10y_high_pct"] = round((closes[-1] / max(closes) - 1) * 100, 1) if closes else None
            # worst peak-to-trough drawdown on weekly closes over the window
            pk, mdd = 0, 0
            for c in closes:
                pk = max(pk, c); mdd = min(mdd, c / pk - 1)
            w["max_dd_10y_pct"] = round(mdd * 100, 1)
            r["wma200"] = w
    except Exception as e:  # noqa: BLE001
        r["wk_err"] = str(e)[:200]
    time.sleep(0.3)
    out["names"][s] = r
json.dump(out, open("candidates.json", "w"), indent=1)
print("done", len(out["names"]), "requests", y.requests)
