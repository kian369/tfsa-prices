"""One-off research pull (Dec 15, 2026, run 2): quotes, fundamentals, statement history, ETF top holdings and the
200-week line. Not part of the robot; the manual workflow that runs it writes nothing to the repo."""
import datetime as dt, json, sys, time
from zoneinfo import ZoneInfo
sys.path.insert(0, ".")
import fetch_prices as fp

syms = sys.argv[1].split()
now = dt.datetime.now(ZoneInfo("America/Toronto"))
y = fp.Yahoo(); y.connect()
q = y.quote(syms)
out = {"pulled_at": fp.iso(now), "names": {}}
mods = ("financialData,defaultKeyStatistics,summaryDetail,earningsTrend,assetProfile,calendarEvents,earningsHistory,"
        "incomeStatementHistory,cashflowStatementHistory,balanceSheetHistory,topHoldings,recommendationTrend")
through = fp.last_completed_friday(now)
for s in syms:
    r = {"quote": q.get(s) or {}}
    try:
        resp = y.s.get("https://query1.finance.yahoo.com/v10/finance/quoteSummary/%s" % s,
                       params={"modules": mods, "crumb": y.crumb, "formatted": "false"}, timeout=25)
        r["summary"] = ((resp.json().get("quoteSummary") or {}).get("result") or [None])[0] or {}
        for k in ("assetProfile",):
            if k in r["summary"]:
                ap = r["summary"][k]
                r["summary"][k] = {x: ap.get(x) for x in ("sector", "industry", "country", "fullTimeEmployees", "city",
                                                         "companyOfficers", "longBusinessSummary")}
    except Exception as e:  # noqa: BLE001
        r["fund_err"] = str(e)[:200]
    time.sleep(0.4)
    try:
        resp = y.s.get("https://query1.finance.yahoo.com/v8/finance/chart/%s" % s,
                       params={"range": "10y", "interval": "1wk", "events": "split"}, timeout=25)
        res = ((resp.json().get("chart") or {}).get("result") or [None])[0]
        if res:
            bars = fp.weekly_bars(res, through)
            r["wma200"] = fp.wma_stats(bars)
            r["weekly_closes"] = [[b[0].isoformat(), round(b[1], 4)] for b in bars[-270:]]
    except Exception as e:  # noqa: BLE001
        r["wk_err"] = str(e)[:200]
    time.sleep(0.3)
    out["names"][s] = r
json.dump(out, open("candidates.json", "w"))
print("done", len(out["names"]), "requests", y.requests)
