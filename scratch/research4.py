#!/usr/bin/env python3
"""One-off research pull, part 4 (Dec 21, 2026): yearly sales, for the margin stress test on the cards; removed after use."""
import csv, gzip, json, os, sys, time
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from fetch_prices import Yahoo, log  # noqa: E402
OUT = sys.argv[1]; os.makedirs(OUT, exist_ok=True)
y = Yahoo(); y.connect()
L = [r["yahoo"] for r in csv.DictReader(open("tickers.csv", encoding="utf-8")) if r.get("yahoo")]
B = [["annualTotalRevenue"], ["annualOperatingRevenue", "annualEBITDA"], ["trailingTotalRevenue", "annualDilutedEPS"]]
res = {}; now = int(time.time())
def get(url, p):
    for a in range(4):
        r = y.s.get(url, params=dict(p, crumb=y.crumb), timeout=40)
        if r.status_code == 429: time.sleep(25); continue
        if r.status_code in (401, 403): y.connect(); continue
        return r
    return r
for i, s in enumerate(L):
    d = {}
    for part in B:
        try:
            r = get("https://query2.finance.yahoo.com/ws/fundamentals-timeseries/v1/finance/timeseries/" + s,
                    {"symbol": s, "type": ",".join(part), "period1": 493590046, "period2": now})
            for x in r.json()["timeseries"]["result"]:
                k = x["meta"]["type"][0]
                v = [(p["asOfDate"], (p.get("reportedValue") or {}).get("raw"), p.get("currencyCode")) for p in (x.get(k) or []) if p]
                if v: d[k] = v
        except Exception as e:  # noqa: BLE001
            log("%s %s" % (s, str(e)[:80]))
    try:
        r = get("https://query2.finance.yahoo.com/v10/finance/quoteSummary/" + s, {"modules": "incomeStatementHistory,earnings", "formatted": "false"})
        x = (r.json()["quoteSummary"]["result"] or [{}])[0]
        d["ish"] = [(q.get("endDate"), q.get("totalRevenue"), q.get("netIncome")) for q in (x.get("incomeStatementHistory") or {}).get("incomeStatementHistory") or []]
        d["earn"] = ((x.get("earnings") or {}).get("financialsChart") or {}).get("yearly")
    except Exception as e:  # noqa: BLE001
        log("%s ish %s" % (s, str(e)[:80]))
    res[s] = d
    if i % 40 == 0: log("%d/%d %s" % (i, len(L), {k: len(v or []) for k, v in d.items()}))
    time.sleep(0.05)
gzip.open(os.path.join(OUT, "sales.json.gz"), "wt").write(json.dumps(res)); log("done %d" % len(res))
