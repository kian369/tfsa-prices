#!/usr/bin/env python3
"""One-off research pull, part 2 (Dec 24, 2026): sales, EBITDA, EPS and share counts for the candidate screen; branch deleted after use."""
import gzip, json, os, sys, time
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from fetch_prices import Yahoo, log
OUT = sys.argv[1]; os.makedirs(OUT, exist_ok=True); y = Yahoo(); y.connect()
L = sys.argv[2].split()
B = [["annualTotalRevenue"], ["annualEBITDA", "annualDilutedEPS"], ["trailingTotalRevenue", "trailingEBITDA"], ["quarterlyTotalRevenue"], ["quarterlyDilutedEPS"], ["annualDilutedAverageShares"], ["quarterlyEBITDA"], ["trailingDilutedEPS"]]
res = {}
for i, s in enumerate(L):
    d = {}
    for part in B:
        for a in range(4):
            r = y.s.get("https://query2.finance.yahoo.com/ws/fundamentals-timeseries/v1/finance/timeseries/" + s, params={"symbol": s, "type": ",".join(part), "period1": 493590046, "period2": int(time.time()), "crumb": y.crumb}, timeout=40)
            if r.status_code == 429: time.sleep(25); continue
            if r.status_code in (401, 403): y.connect(); continue
            break
        try:
            for x in r.json()["timeseries"]["result"]:
                k = x["meta"]["type"][0]; v = [(p["asOfDate"], (p.get("reportedValue") or {}).get("raw"), p.get("currencyCode")) for p in (x.get(k) or []) if p]
                if v: d[k] = v
        except Exception as e: log("%s %s" % (s, str(e)[:80]))
    try:
        r = y.s.get("https://query2.finance.yahoo.com/v10/finance/quoteSummary/" + s, params={"modules": "earnings", "formatted": "false", "crumb": y.crumb}, timeout=40)
        d["earn"] = ((r.json()["quoteSummary"]["result"] or [{}])[0].get("earnings") or {}).get("financialsChart")
    except Exception as e: log("%s earn %s" % (s, str(e)[:60]))
    res[s] = d
    if i % 40 == 0: log("%d/%d %s" % (i, len(L), {k: len(v or []) for k, v in d.items()}))
    time.sleep(.04)
gzip.open(os.path.join(OUT, "sales24.json.gz"), "wt").write(json.dumps(res)); log("done %d" % len(res))
