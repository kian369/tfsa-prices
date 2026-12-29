#!/usr/bin/env python3
"""One-off research pull (Dec 29, 2026): quotes, company figures, yearly financials and daily closes for a screen of
monopoly-type companies. Public market data only; runs on its own branch, never touches main or the prices branch."""
import datetime as dt, gzip, json, os, sys, time
from zoneinfo import ZoneInfo
import numpy as np
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import fetch_prices as fp
from fetch_prices import Yahoo, log
OUT = sys.argv[1]; os.makedirs(OUT, exist_ok=True)
now = dt.datetime.now(ZoneInfo("America/Toronto")); y = Yahoo(); y.connect()
L = sys.argv[2].split(); REF = "SPY QQQ VT XEQT.TO ^GSPC CADUSD=X".split()
def get(url, params=None, tries=4):
    for a in range(tries):
        try: r = y.s.get(url, params=params, timeout=40)
        except Exception as e: log("err %s" % e); time.sleep(3); continue
        if r.status_code == 429: log("429"); time.sleep(25); continue
        if r.status_code in (401, 403):
            y.connect()
            if params and "crumb" in params: params["crumb"] = y.crumb
            continue
        return r
    return None
q = y.quote(L + REF)
mods = "price,financialData,defaultKeyStatistics,summaryDetail,earningsTrend,assetProfile,calendarEvents,earningsHistory"
B = [["annualTotalRevenue"], ["annualOperatingIncome", "annualDilutedEPS"], ["annualEBITDA", "annualFreeCashFlow"], ["annualInvestedCapital", "annualTaxRateForCalcs"], ["annualDilutedAverageShares", "annualTotalDebt"],
     ["trailingTotalRevenue", "trailingEBITDA"], ["trailingOperatingIncome", "trailingFreeCashFlow"], ["trailingDilutedEPS", "trailingOperatingCashFlow"], ["quarterlyTotalRevenue"], ["quarterlyDilutedEPS", "quarterlyOperatingIncome"],
     ["quarterlyOrdinarySharesNumber", "quarterlyTotalDebt"], ["quarterlyCashCashEquivalentsAndShortTermInvestments"], ["annualPeRatio", "annualForwardPeRatio"], ["annualEnterprisesValueEBITDARatio"]]
through = fp.last_completed_friday(now); res, arrs = {}, {}; p1 = int(dt.datetime(2006, 1, 1).timestamp()); p2 = int(time.time()) + 86400
for i, s in enumerate(L + REF):
    d = {"quote": q.get(s) or {}}
    if s in L:
        r = get("https://query2.finance.yahoo.com/v10/finance/quoteSummary/" + s, {"modules": mods, "crumb": y.crumb, "formatted": "false"})
        try:
            d["sum"] = r.json()["quoteSummary"]["result"][0]; (d["sum"].get("assetProfile") or {}).pop("companyOfficers", None)
        except Exception as x: d["sum_err"] = str(x)[:120]
        fs = {}
        for part in B:
            r = get("https://query2.finance.yahoo.com/ws/fundamentals-timeseries/v1/finance/timeseries/" + s, {"symbol": s, "type": ",".join(part), "period1": 493590046, "period2": int(time.time()), "crumb": y.crumb})
            try:
                for x in r.json()["timeseries"]["result"]:
                    k = x["meta"]["type"][0]; v = [(p["asOfDate"], (p.get("reportedValue") or {}).get("raw"), p.get("currencyCode")) for p in (x.get(k) or []) if p]
                    if v: fs[k] = v
            except Exception as x: log("%s fs %s" % (s, str(x)[:60]))
        d["fs"] = fs
        r = get("https://query1.finance.yahoo.com/v8/finance/chart/" + s, {"range": "10y", "interval": "1wk", "events": "split"})
        try: d["wma200"] = fp.wma_stats(fp.weekly_bars(r.json()["chart"]["result"][0], through))
        except Exception as x: d["wk_err"] = str(x)[:100]
    r = get("https://query2.finance.yahoo.com/v8/finance/chart/" + s.replace("^", "%5E").replace("=", "%3D"), {"period1": p1, "period2": p2, "interval": "1d", "events": "div,splits", "crumb": y.crumb})
    try:
        x = r.json()["chart"]["result"][0]; t = np.array(x["timestamp"], dtype="int64"); c = np.array([np.nan if v is None else v for v in x["indicators"]["quote"][0]["close"]], dtype="float64")
        adj = x["indicators"].get("adjclose"); a = np.array([np.nan if v is None else v for v in adj[0]["adjclose"]], dtype="float64") if adj else c
        ok = ~np.isnan(c); arrs[s + "|d"] = ((t + (x["meta"].get("gmtoffset") or 0)) // 86400).astype("int32")[ok]; arrs[s + "|c"] = c[ok].astype("float32"); arrs[s + "|a"] = np.where(np.isnan(a[ok]), c[ok], a[ok]).astype("float32")
    except Exception as x: d["bar_err"] = str(x)[:100]
    res[s] = d
    if i % 15 == 0: log("%d/%d %s %s" % (i, len(L), s, {k: len(v) for k, v in (d.get("fs") or {}).items()}))
    time.sleep(.05)
np.savez_compressed(os.path.join(OUT, "daily29.npz"), **arrs)
gzip.open(os.path.join(OUT, "mono29.json.gz"), "wt").write(json.dumps({"pulled_at": now.isoformat(), "names": res}))
log("done %d, errors %s" % (len(res), [s for s, d in res.items() if "sum_err" in d or "bar_err" in d]))
