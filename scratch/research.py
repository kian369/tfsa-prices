#!/usr/bin/env python3
"""One-off research pull (Dec 21, 2026): price history, macro series and company figures for a card audit and a
rule backtest. Public market data only; removed from the repo after use."""
import csv, datetime as dt, gzip, io, json, os, sys, time, zipfile
import numpy as np
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from fetch_prices import Yahoo, log  # noqa: E402

OUT = sys.argv[1]
os.makedirs(OUT, exist_ok=True)
y = Yahoo(); y.connect()
rows = [r for r in csv.DictReader(open("tickers.csv", encoding="utf-8")) if r.get("yahoo")]
LIST = [r["yahoo"] for r in rows]
ETFS = """^GSPC ^IXIC ^NDX ^RUT SPY RSP QQQ IWM MDY VTV VUG MTUM QUAL USMV SPHQ SCHG AVUV SMH SOXX IGV XLK XLC XLY XLP XLE XLF XLV
XLI XLB XLRE XLU ITA IBB XBI URA COPX GDX GLD GC=F IAU GLDM SGOL PHYS TLT IEF SHY BIL TIP HYG LQD AGG EFA EEM EWJ EWC EWZ INDA
FXI MCHI VGK EWG EWU EWY EWT ACWI ^GSPTSE ^N225 ^STOXX50E ^FTSE ^HSI ^KS11 ^BVSP ^NSEI 000001.SS ^VIX ^TNX ^TYX ^IRX ^FVX DX-Y.NYB CAD=X JPY=X
EURUSD=X CNY=X BTC-USD ETH-USD IBIT FBTC BITB BZ=F CL=F HG=F SI=F BTCC-B.TO BTCC-U.TO FBTC.TO FBTC-U.TO BTCQ.TO BTCQ-U.TO BTCX-B.TO BTCX-U.TO
EBIT.TO EBIT-U.TO BITC.TO KILO.TO KILO-B.TO KILO-U.TO CGL-C.TO CGL.TO ZGLD.TO ZGLD-U.TO ZGLH.TO MNT.TO PHYS.TO CEF GLDM CASH.TO UBIL-U.TO ZEA.TO XEQT.TO VFV.TO
SGOV ^SKEW ^MOVE""".split()


def get(url, params=None, tries=4):
    for a in range(tries):
        try:
            r = y.s.get(url, params=params, timeout=40)
            y.requests += 1
        except Exception as e:  # noqa: BLE001
            log("err %s %s" % (url[:80], e)); time.sleep(3); continue
        if r.status_code == 429:
            log("429, wait 25 s"); time.sleep(25); continue
        if r.status_code in (401, 403) and "yahoo" in url:
            y.connect()
            if params and "crumb" in params: params["crumb"] = y.crumb
            continue
        return r
    return None


# ---- S&P 500 constituents (public list)
sp = []
r = get("https://raw.githubusercontent.com/datasets/s-and-p-500-companies/main/data/constituents.csv")
if r is not None and r.status_code == 200:
    open(os.path.join(OUT, "sp500.csv"), "w").write(r.text)
    sp = [x["Symbol"].replace(".", "-") for x in csv.DictReader(io.StringIO(r.text))]
log("sp500 names %d" % len(sp))
syms = list(dict.fromkeys(LIST + ETFS + sp))
p1 = int(dt.datetime(1985, 1, 1).timestamp()); p2 = int(time.time()) + 86400
arrs, meta, bad = {}, {}, []
t0 = time.time()
for i, s in enumerate(syms):
    r = get("https://query2.finance.yahoo.com/v8/finance/chart/" + s.replace("^", "%5E").replace("=", "%3D"),
            {"period1": p1, "period2": p2, "interval": "1d", "events": "div,splits", "crumb": y.crumb})
    try:
        res = r.json()["chart"]["result"][0]
        ts = np.array(res["timestamp"], dtype="int64")
        q = res["indicators"]["quote"][0]
        c = np.array([np.nan if v is None else v for v in q["close"]], dtype="float64")
        h = np.array([np.nan if v is None else v for v in q["high"]], dtype="float64")
        adj = res["indicators"].get("adjclose")
        a = np.array([np.nan if v is None else v for v in adj[0]["adjclose"]], dtype="float64") if adj else c.copy()
        off = res["meta"].get("gmtoffset") or 0
        d = ((ts + off) // 86400).astype("int32")
        ok = ~np.isnan(c)
        arrs[s + "|d"], arrs[s + "|c"] = d[ok], c[ok].astype("float32")
        arrs[s + "|a"] = np.where(np.isnan(a[ok]), c[ok], a[ok]).astype("float32")
        if s in LIST: arrs[s + "|h"] = h[ok].astype("float32")
        meta[s] = {k: res["meta"].get(k) for k in ("currency", "exchangeName", "fullExchangeName", "instrumentType", "longName", "shortName", "regularMarketPrice")}
        meta[s]["n"] = int(ok.sum())
    except Exception as e:  # noqa: BLE001
        bad.append(s); log("no bars %s: %s" % (s, str(e)[:80]))
    if i % 100 == 0: log("%d of %d, %.0f s" % (i, len(syms), time.time() - t0))
    time.sleep(0.08)
np.savez_compressed(os.path.join(OUT, "daily.npz"), **arrs)
json.dump({"meta": meta, "bad": bad, "list": LIST, "sp": sp}, open(os.path.join(OUT, "bars_meta.json"), "w"))
log("bars done: %d ok, %d bad" % (len(meta), len(bad)))

# ---- company figures for every name on the list (and the gold and bitcoin funds)
mods = ("price,summaryDetail,financialData,defaultKeyStatistics,earningsTrend,earningsHistory,calendarEvents,assetProfile,"
        "recommendationTrend,upgradeDowngradeHistory,insiderHolders,netSharePurchaseActivity,fundProfile,topHoldings,fundPerformance,"
        "incomeStatementHistoryQuarterly,cashflowStatementHistoryQuarterly")
fund = {}
FUNDS = [s for s in ETFS if s.endswith(".TO") or s in ("GLD", "IAU", "GLDM", "SGOL", "PHYS", "IBIT", "FBTC", "BITB", "CEF", "SGOV", "BIL", "SPY", "QQQ")]
for s in LIST + FUNDS:
    r = get("https://query2.finance.yahoo.com/v10/finance/quoteSummary/" + s, {"modules": mods, "crumb": y.crumb, "formatted": "false"})
    try:
        d = r.json()["quoteSummary"]["result"][0]
        u = d.get("upgradeDowngradeHistory") or {}
        if u.get("history"): u["history"] = u["history"][:25]
        fund[s] = d
    except Exception as e:  # noqa: BLE001
        fund[s] = {"error": str(e)[:120]}
    time.sleep(0.12)
gzip.open(os.path.join(OUT, "company.json.gz"), "wt").write(json.dumps(fund))
log("company figures: %d, errors %d" % (len(fund), sum("error" in v for v in fund.values())))

# ---- FRED
FRED = """DFEDTARU DFEDTARL DFEDTAR DFF DGS1MO DGS3MO DGS1 DGS2 DGS5 DGS10 DGS30 T10Y2Y T10Y3M DFII10 DFII5 T10YIE T5YIFR BAA10Y AAA10Y BAMLH0A0HYM2 BAMLC0A0CM CPIAUCSL
CPILFESL PCEPI PCEPILFE UNRATE PAYEMS GDPC1 GDP M2SL WALCL RRPONTSYD WTREGEN WRESBAL GFDEGDQ188S FYFSGDA188S A091RC1Q027SBEA MTSDS133FMS DTWEXBGS NFCI
SAHMREALTIME RECPROUSM156N USREC ICSA CCSA DCOILBRENTEU DCOILWTICO IRLTLT01JPM156N IRLTLT01DEM156N IRLTLT01GBM156N IRLTLT01CAM156N IRLTLT01EZM156N IRLTLT01AUM156N
UMCSENT DRCCLACBS DRTSCILM CP CPATAX WILL5000INDFC GOLDAMGBD228NLBM THREEFYTP10 MICH EXCAUS EXJPUS DEXCAUS VIXCLS SP500 INDPRO HOUST RSAFS JTSJOL CES0500000003
IRSTCB01CAM156N ECBDFR IR3TIB01JPM156N BOPGSTB CUSR0000SAH1 CORESTICKM159SFRBATL MEDCPIM158SFRBCLE STLFSI4 SOFR IORB""".split()
os.makedirs(os.path.join(OUT, "fred"), exist_ok=True)
import requests as rq
okf = 0
for f in FRED:
    for a in range(3):
        try:
            r = rq.get("https://fred.stlouisfed.org/graph/fredgraph.csv", params={"id": f}, timeout=40)
            if r.status_code == 200 and "," in r.text[:200] and "<html" not in r.text[:200].lower():
                open(os.path.join(OUT, "fred", f + ".csv"), "w").write(r.text); okf += 1; break
        except Exception as e:  # noqa: BLE001
            log("fred %s %s" % (f, str(e)[:60]))
        time.sleep(2)
    time.sleep(0.25)
log("fred ok %d of %d" % (okf, len(FRED)))

# ---- other public files (each optional)
def grab(name, url):
    try:
        r = rq.get(url, timeout=120, headers={"User-Agent": "Mozilla/5.0"})
        log("%s HTTP %s %d bytes" % (name, r.status_code, len(r.content)))
        if r.status_code == 200: open(os.path.join(OUT, name), "wb").write(r.content); return r.content
    except Exception as e:  # noqa: BLE001
        log("%s %s" % (name, str(e)[:100]))


b = grab("bis_cbpol.zip", "https://data.bis.org/static/bulk/WS_CBPOL_csv_flat.zip")
if b:  # keep only 1985 onward monthly rows and the last 60 daily rows per country, to stay small
    try:
        z = zipfile.ZipFile(io.BytesIO(b)); n = z.namelist()[0]
        rd = csv.reader(io.TextIOWrapper(z.open(n), encoding="utf-8")); head = next(rd)
        ix = {h.split(":")[0]: i for i, h in enumerate(head)}
        keep = []
        fi, ri, ti, vi = ix.get("FREQ"), ix.get("REF_AREA"), ix.get("TIME_PERIOD"), ix.get("OBS_VALUE")
        for row in rd:
            if row[fi].startswith("M") and row[ti] >= "1995": keep.append([row[fi], row[ri], row[ti], row[vi]])
            elif row[fi].startswith("D") and row[ti] >= "2026-09-01": keep.append([row[fi], row[ri], row[ti], row[vi]])
        csv.writer(open(os.path.join(OUT, "bis_cbpol.csv"), "w")).writerows([["freq", "area", "time", "value"]] + keep)
        log("bis rows %d" % len(keep))
    except Exception as e:  # noqa: BLE001
        log("bis parse %s" % e)
    os.remove(os.path.join(OUT, "bis_cbpol.zip"))
KF = "https://mba.tuck.dartmouth.edu/pages/faculty/ken.french/ftp/"
for f in ("F-F_Research_Data_5_Factors_2x3_CSV.zip", "F-F_Research_Data_Factors_CSV.zip", "F-F_Momentum_Factor_CSV.zip", "10_Portfolios_Prior_12_2_CSV.zip",
          "10_Portfolios_Prior_60_13_CSV.zip", "25_Portfolios_OP_INV_5x5_CSV.zip", "Portfolios_Formed_on_OP_CSV.zip", "Portfolios_Formed_on_NI_CSV.zip", "10_Industry_Portfolios_CSV.zip"):
    grab("kf_" + f, KF + f)
grab("shiller.xls", "http://www.econ.yale.edu/~shiller/data/ie_data.xls")
grab("shiller2.xls", "https://img1.wsimg.com/blobby/go/e5e77e0b-59d1-44d9-ab25-4763ac982e53/downloads/ie_data.xls")
grab("damodaran_erp_month.xlsx", "https://pages.stern.nyu.edu/~adamodar/pc/implprem/ERPbymonth.xlsx")
grab("treasury_debt.json", "https://api.fiscaldata.treasury.gov/services/api/fiscal_service/v2/accounting/od/debt_to_penny?sort=-record_date&page[size]=5")
grab("coinmetrics_btc.csv", "https://raw.githubusercontent.com/coinmetrics/data/master/csv/btc.csv")
log("requests %d, total %.0f s" % (y.requests, time.time() - t0))
