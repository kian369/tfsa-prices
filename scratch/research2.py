#!/usr/bin/env python3
"""One-off research pull, part 2 (Dec 21, 2026): reported financials by quarter and year for the card audit; removed after use."""
import csv, gzip, json, os, sys, time
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from fetch_prices import Yahoo, log  # noqa: E402
OUT = sys.argv[1]; os.makedirs(OUT, exist_ok=True)
y = Yahoo(); y.connect()
L = [r["yahoo"] for r in csv.DictReader(open("tickers.csv", encoding="utf-8")) if r.get("yahoo")] + ["GE", "CRS", "GLDM", "IBIT"]
T = ["trailing" + x for x in "TotalRevenue GrossProfit OperatingIncome NetIncomeCommonStockholders NetIncome DilutedEPS OperatingCashFlow CapitalExpenditure FreeCashFlow EBITDA EBIT StockBasedCompensation RepurchaseOfCapitalStock IssuanceOfCapitalStock CashDividendsPaid InterestExpense TaxRateForCalcs".split()]
Q = ["quarterly" + x for x in "TotalRevenue GrossProfit OperatingIncome NetIncomeCommonStockholders DilutedEPS FreeCashFlow OperatingCashFlow CapitalExpenditure CashCashEquivalentsAndShortTermInvestments CashAndCashEquivalents OtherShortTermInvestments TotalDebt LongTermDebt StockholdersEquity CommonStockEquity InvestedCapital OrdinarySharesNumber DilutedAverageShares PeRatio ForwardPeRatio PsRatio PbRatio EnterpriseValue MarketCap Inventory AccountsReceivable TotalAssets".split()]
A = ["annual" + x for x in "TotalRevenue GrossProfit OperatingIncome NetIncomeCommonStockholders DilutedEPS FreeCashFlow OperatingCashFlow CapitalExpenditure InvestedCapital TaxRateForCalcs DilutedAverageShares StockholdersEquity TotalDebt PeRatio ForwardPeRatio PsRatio".split()]
V = ["trailingPeRatio", "trailingForwardPeRatio", "trailingPsRatio", "trailingPbRatio", "trailingMarketCap", "trailingEnterpriseValue"]
res = {}
now = int(time.time())
for i, s in enumerate(L):
    d = {}
    for part in (T + V, Q, A):
        for a in range(4):
            r = y.s.get("https://query2.finance.yahoo.com/ws/fundamentals-timeseries/v1/finance/timeseries/" + s,
                        params={"symbol": s, "type": ",".join(part), "period1": 1400000000, "period2": now, "crumb": y.crumb, "merge": "false", "padTimeSeries": "false"}, timeout=40)
            if r.status_code == 429: time.sleep(25); continue
            if r.status_code in (401, 403): y.connect(); continue
            break
        try:
            for x in r.json()["timeseries"]["result"]:
                k = x["meta"]["type"][0]
                v = [(p["asOfDate"], (p.get("reportedValue") or {}).get("raw"), p.get("currencyCode")) for p in (x.get(k) or []) if p]
                if v: d[k] = v
        except Exception as e:  # noqa: BLE001
            log("%s %s" % (s, str(e)[:80]))
        time.sleep(0.1)
    res[s] = d
    if i % 40 == 0: log("%d/%d" % (i, len(L)))
gzip.open(os.path.join(OUT, "financials.json.gz"), "wt").write(json.dumps(res))
log("done %d" % len(res))
