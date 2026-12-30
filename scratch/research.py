#!/usr/bin/env python3
"""One-off research pull (Dec 30, 2026) for a candidate screen: quotes, company figures, reported financials, 200-week line and daily closes.
Public market data only; runs on its own branch, never touches main or the prices branch."""
import datetime as dt, gzip, json, os, sys, time
from zoneinfo import ZoneInfo
import numpy as np
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import fetch_prices as fp
from fetch_prices import Yahoo, log
OUT = sys.argv[1]; os.makedirs(OUT, exist_ok=True)
now = dt.datetime.now(ZoneInfo("America/Toronto")); y = Yahoo(); y.connect()
IMG = """AAON ABM ACHR AG AKAM ALB ALLT AMCR ASM ATEN AYA.TO BAH BHP BMI BMNR BULL CARR CBRS CDE CHKP COST CRL CSCO CSGP CVLT DOC EIX EME EMR ERIC EXK FERG FFIV FIG FIS FIX
FLUT FNV GEN GIS HL HRL HUBB IESC INFY INTU ITRI JCI KHC LDOS LII LMB LULU LYB MA MO MOD MSI MTZ NABL NCLH NOK NTSK O OKTA OR OSPN PAAS PSN QLYS QNC RDWR RGLD RPD RRX RSG S S.TO
SAIL SCZM SLB SPGI SPXC STLA SVM TECK TENB TFPM TLS TMC TROW TTD UPS V VALE VICI VRNS VRRM VZ WAB WM WPM WSO XOM XYL YOU""".split()
ETF = "XLI VIS IYJ PAVE AIRR SIL SILJ SLVP SLVR".split()
FUND = "SLV SIVR PSLV GLDM".split()
EXTRA = "MCO CP CNI ICE MSCI VRSK NEM AEM BKR HAL MEDP IQV ICLR LH ADP PAYX ADBE CRM WDAY TYL".split()
REF = "SPY QQQ RSP VT ^GSPC ^VIX ^TNX BZ=F SI=F GC=F HG=F CADUSD=X".split()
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
hold = {}
for e in ETF + FUND:
    r = get("https://query2.finance.yahoo.com/v10/finance/quoteSummary/" + e, {"modules": "topHoldings,fundProfile,price,defaultKeyStatistics,summaryDetail", "crumb": y.crumb, "formatted": "false"})
    try: hold[e] = r.json()["quoteSummary"]["result"][0]
    except Exception as x: hold[e] = {"error": str(x)[:100]}
    time.sleep(.1)
fromETF = [h.get("symbol") for v in hold.values() for h in ((v.get("topHoldings") or {}).get("holdings") or []) if h.get("symbol")]
new = [s for s in dict.fromkeys(fromETF) if s and ("." not in s or s.endswith(".TO")) and s not in IMG + EXTRA]
log("ETF holdings beyond the named list: %s" % new)
syms = list(dict.fromkeys(IMG + EXTRA + new)); log("names %d" % len(syms))
q = y.quote(syms + ETF + FUND + REF)
mods = "price,financialData,defaultKeyStatistics,summaryDetail,earningsTrend,assetProfile,calendarEvents,earningsHistory,upgradeDowngradeHistory"
T = ["trailing" + x for x in "TotalRevenue GrossProfit OperatingIncome NetIncomeCommonStockholders DilutedEPS OperatingCashFlow CapitalExpenditure FreeCashFlow EBITDA StockBasedCompensation RepurchaseOfCapitalStock IssuanceOfCapitalStock CashDividendsPaid InterestExpense".split()]
Q = ["quarterly" + x for x in "TotalRevenue GrossProfit OperatingIncome NetIncomeCommonStockholders DilutedEPS FreeCashFlow OperatingCashFlow CapitalExpenditure CashCashEquivalentsAndShortTermInvestments TotalDebt StockholdersEquity InvestedCapital OrdinarySharesNumber DilutedAverageShares EnterpriseValue MarketCap".split()]
A = ["annual" + x for x in "TotalRevenue GrossProfit OperatingIncome NetIncomeCommonStockholders DilutedEPS FreeCashFlow InvestedCapital TaxRateForCalcs DilutedAverageShares StockholdersEquity TotalDebt PeRatio EBITDA".split()]
B = [T, Q, A, ["annualOperatingRevenue"], ["annualTotalRevenue"], ["annualDilutedEPS"], ["annualEBITDA"], ["trailingTotalRevenue"], ["trailingEBITDA"], ["quarterlyTotalRevenue"], ["quarterlyDilutedEPS"], ["annualDilutedAverageShares"], ["trailingDilutedEPS"], ["annualPeRatio"], ["annualForwardPeRatio"], ["annualEnterprisesValueEBITDARatio"], ["annualPsRatio"]]
through = fp.last_completed_friday(now); res, arrs = {}, {}; p1 = int(dt.datetime(2006, 1, 1).timestamp()); p2 = int(time.time()) + 86400
for i, s in enumerate(syms + REF + ETF + FUND):
    d = {"quote": q.get(s) or {}}
    if s in syms:
        r = get("https://query2.finance.yahoo.com/v10/finance/quoteSummary/" + s, {"modules": mods, "crumb": y.crumb, "formatted": "false"})
        try:
            d["sum"] = r.json()["quoteSummary"]["result"][0]
            u = d["sum"].get("upgradeDowngradeHistory") or {}
            if u.get("history"): u["history"] = u["history"][:12]
            (d["sum"].get("assetProfile") or {}).pop("companyOfficers", None)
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
    if i % 20 == 0: log("%d/%d %s %d" % (i, len(syms), s, len(d.get("fs") or {})))
    time.sleep(.04)
np.savez_compressed(os.path.join(OUT, "daily30.npz"), **arrs)
gzip.open(os.path.join(OUT, "cand30.json.gz"), "wt").write(json.dumps({"pulled_at": now.isoformat(), "img": IMG, "etf": ETF, "extra": EXTRA, "from_etf": new, "hold": hold, "names": res}))
log("done %d, errors %s" % (len(res), [s for s, d in res.items() if "sum_err" in d or "bar_err" in d]))
