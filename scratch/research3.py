#!/usr/bin/env python3
"""One-off research pull, part 3 (Dec 21, 2026): figures as filed with the SEC (XBRL company facts), for the card audit; removed after use."""
import csv, datetime as dt, gzip, json, os, sys, time
import requests
OUT = sys.argv[1]; os.makedirs(OUT, exist_ok=True)
UA = {"User-Agent": "tfsa-prices research, https://github.com/kian369/tfsa-prices tfsa-price-robot@users.noreply.github.com", "Accept-Encoding": "gzip, deflate"}
S = requests.Session(); S.headers.update(UA)
def get(u):
    for a in range(4):
        r = S.get(u, timeout=60)
        if r.status_code in (403, 429, 503): time.sleep(8); continue
        return r
    return r
r0 = get("https://www.sec.gov/files/company_tickers.json"); print("tickers HTTP", r0.status_code, len(r0.content), r0.text[:120].replace("\n", " "))
m = {v["ticker"]: v["cik_str"] for v in r0.json().values()}
L = [r["yahoo"] for r in csv.DictReader(open("tickers.csv", encoding="utf-8")) if r.get("yahoo")] + ["GE", "CRS"]
FLOW = {"rev": ["RevenueFromContractWithCustomerExcludingAssessedTax", "Revenues", "RevenueFromContractWithCustomerIncludingAssessedTax", "SalesRevenueNet", "RevenuesNetOfInterestExpense"],
        "cogs": ["CostOfRevenue", "CostOfGoodsAndServicesSold", "CostOfGoodsSold"], "gp": ["GrossProfit"], "op": ["OperatingIncomeLoss"],
        "ni": ["NetIncomeLossAvailableToCommonStockholdersBasic", "NetIncomeLoss", "ProfitLoss"], "cfo": ["NetCashProvidedByUsedInOperatingActivities", "NetCashProvidedByUsedInOperatingActivitiesContinuingOperations"],
        "capex": ["PaymentsToAcquirePropertyPlantAndEquipment", "PaymentsToAcquireProductiveAssets", "PaymentsToAcquireOtherPropertyPlantAndEquipment"],
        "swcap": ["PaymentsToDevelopSoftware", "PaymentsToAcquireIntangibleAssets", "PaymentsForSoftware", "CapitalizedComputerSoftwareAdditions"],
        "sbc": ["ShareBasedCompensation"], "buyback": ["PaymentsForRepurchaseOfCommonStock"], "div": ["PaymentsOfDividends", "PaymentsOfDividendsCommonStock"], "issue": ["ProceedsFromIssuanceOfCommonStock"], "da": ["DepreciationDepletionAndAmortization", "DepreciationAndAmortization"]}
EPS = {"eps": ["EarningsPerShareDiluted", "EarningsPerShareBasicAndDiluted"]}
STOCK = {"cash": ["CashAndCashEquivalentsAtCarryingValue"], "sti": ["MarketableSecuritiesCurrent", "ShortTermInvestments", "AvailableForSaleSecuritiesDebtSecuritiesCurrent"], "lti": ["MarketableSecuritiesNoncurrent", "LongTermInvestments", "AvailableForSaleSecuritiesDebtSecuritiesNoncurrent"],
         "ltd": ["LongTermDebt", "LongTermDebtNoncurrent"], "ltdnc": ["LongTermDebtNoncurrent"], "ltdc": ["LongTermDebtCurrent", "DebtCurrent"], "conv": ["ConvertibleNotesPayableNoncurrent", "ConvertibleDebtNoncurrent"], "stb": ["ShortTermBorrowings", "CommercialPaper"],
         "eq": ["StockholdersEquity"], "pref": ["PreferredStockValue", "PreferredStockValueOutstanding", "TemporaryEquityCarryingAmountAttributableToParent"], "rpo": ["RevenueRemainingPerformanceObligation"], "btc": ["CryptoAssetFairValue", "CryptoAssetFairValueNoncurrent", "DigitalAssets"], "assets": ["Assets"]}
D = dt.date.fromisoformat
def facts(j, tag, unit):
    u = ((j.get("facts", {}).get("us-gaap", {}).get(tag) or {}).get("units") or {})
    k = unit if unit in u else (next(iter(u)) if u else None)
    return k, (u.get(k) or [])
def ttm(j, tags, unit="USD"):
    best = None
    for tag in tags:
        k, fs = facts(j, tag, unit)
        by = {}
        for f in fs:
            if "start" in f:
                key = (f["start"], f["end"])
                if key not in by or f["filed"] >= by[key][1]: by[key] = (f["val"], f["filed"])
        if not by: continue
        E = max(e for _, e in by)
        c = sorted(((D(e) - D(s)).days, s, e) for s, e in by if e == E)
        d, s, e = c[-1]
        if d > 380: c = [x for x in c if x[0] <= 380]; 
        if not c: continue
        d, s, e = c[-1]
        if d >= 350: val = by[(s, e)][0]
        else:
            fy = [(a, b) for a, b in by if 350 <= (D(b) - D(a)).days <= 380 and abs((D(s) - D(b)).days) <= 6]
            py = [(a, b) for a, b in by if abs((D(a) - D(s)).days + 365) <= 8 and abs((D(b) - D(e)).days + 365) <= 8]
            if not fy or not py: 
                q = sorted([(b, a) for a, b in by if 80 <= (D(b) - D(a)).days <= 100], reverse=True)[:4]
                if len(q) == 4 and (D(q[0][0]) - D(q[3][1])).days < 385: val = sum(by[(a, b)][0] for b, a in q)
                else: continue
            else: val = by[max(fy, key=lambda x: x[1])][0] + by[(s, e)][0] - by[max(py, key=lambda x: x[1])][0]
        prev = None
        fya = sorted([(b, by[(a, b)][0]) for a, b in by if 350 <= (D(b) - D(a)).days <= 380])
        r = {"tag": tag, "end": E, "ttm": val, "unit": k, "fy": fya[-6:], "qtr": next((by[(a, b)][0] for a, b in by if b == E and 80 <= (D(b) - D(a)).days <= 100), None)}
        if best is None or r["end"] > best["end"]: best = r
    return best
def stock(j, tags):
    best = None
    for tag in tags:
        k, fs = facts(j, tag, "USD")
        if fs:
            f = max(fs, key=lambda f: (f["end"], f["filed"])); r = {"tag": tag, "end": f["end"], "val": f["val"], "unit": k}
            if best is None or r["end"] > best["end"]: best = r
    return best
res, bad = {}, []
for s in L:
    cik = m.get(s) or m.get(s.replace(".", "-"))
    if not cik or s.endswith(".TO"): bad.append(s); continue
    r = get("https://data.sec.gov/api/xbrl/companyfacts/CIK%010d.json" % cik)
    if r.status_code != 200: bad.append(s + ":%s" % r.status_code); continue
    j = r.json(); d = {"cik": cik, "name": j.get("entityName")}
    for k, t in FLOW.items(): d[k] = ttm(j, t)
    for k, t in EPS.items(): d[k] = ttm(j, t, "USD/shares")
    for k, t in STOCK.items(): d[k] = stock(j, t)
    dei = (j["facts"].get("dei", {}).get("EntityCommonStockSharesOutstanding") or {}).get("units", {}).get("shares") or []
    if dei:
        e = max(f["end"] for f in dei); d["shares"] = {"end": e, "val": sum({(f.get("frame"), f["val"]): f["val"] for f in dei if f["end"] == e}.values()), "n": sum(f["end"] == e for f in dei)}
        old = [f for f in dei if abs((D(e) - D(f["end"])).days - 365) <= 50]
        if old: o = max(f["end"] for f in old); d["shares_1y"] = {"end": o, "val": sum({(f.get("frame"), f["val"]): f["val"] for f in old if f["end"] == o}.values())}
    # recent filings
    try:
        sub = get("https://data.sec.gov/submissions/CIK%010d.json" % cik).json()["filings"]["recent"]
        d["filings"] = [(sub["filingDate"][i], sub["form"][i], sub["items"][i], sub["primaryDocDescription"][i][:60]) for i in range(min(60, len(sub["form"]))) if sub["filingDate"][i] >= "2026-12-01"][:25]
    except Exception: pass  # noqa: E722,BLE001
    res[s] = d; time.sleep(0.12)
gzip.open(os.path.join(OUT, "sec.json.gz"), "wt").write(json.dumps(res))
print("ok", len(res), "no facts:", bad)
