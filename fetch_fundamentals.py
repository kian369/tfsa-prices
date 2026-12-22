#!/usr/bin/env python3
"""TFSA price robot, fundamentals mode: one pass over every name in tickers.csv for the card refreshes.

Per name: price, 52-week high and low, 50- and 200-day averages, next report date (from the batch quote), and from
Yahoo's quoteSummary the Street mean target, analyst count, the last stock split and the earnings calendar.
Writes out/tfsa_fundamentals.json. Data only: no orders, no accounts, no API keys.
"""
import csv
import datetime as dt
import json
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from fetch_prices import Yahoo, iso, ts, num, log, ET, UTC, versions  # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))


def raw(x):
    if isinstance(x, dict):
        return x.get("raw") if "raw" in x else (x.get("fmt") if x else None)
    return x


def main(out="out"):
    os.makedirs(out, exist_ok=True)
    t0 = time.time()
    rows = [r for r in csv.DictReader(open(os.path.join(HERE, "tickers.csv"), encoding="utf-8")) if r.get("yahoo")]
    y = Yahoo()
    quotes = y.quote([r["yahoo"] for r in rows])
    res, errors = {}, []
    for r in rows:
        sym, q = r["yahoo"], quotes.get(r["yahoo"]) or {}
        d = {"yahoo": sym, "list": r.get("list"), "currency": q.get("currency"),
             "price": num(q.get("regularMarketPrice")), "price_time": iso(ts(q.get("regularMarketTime"))),
             "prev_close": num(q.get("regularMarketPreviousClose")),
             "high_52w": num(q.get("fiftyTwoWeekHigh")), "low_52w": num(q.get("fiftyTwoWeekLow")),
             "dma_50": num(q.get("fiftyDayAverage")), "dma_200": num(q.get("twoHundredDayAverage")),
             "quote_type": q.get("quoteType"), "exchange": q.get("fullExchangeName"),
             "earnings_ts": iso(ts(q.get("earningsTimestamp"))),
             "earnings_start": iso(ts(q.get("earningsTimestampStart"))),
             "earnings_end": iso(ts(q.get("earningsTimestampEnd"))),
             "market_cap": num(q.get("marketCap")), "shares_out": num(q.get("sharesOutstanding")),
             "trailing_pe": num(q.get("trailingPE")), "forward_pe": num(q.get("forwardPE")),
             "eps_ttm": num(q.get("epsTrailingTwelveMonths")), "eps_fwd": num(q.get("epsForward")),
             "div_yield": num(q.get("trailingAnnualDividendYield")), "name": q.get("shortName") or q.get("longName")}
        try:
            for attempt in range(3):
                resp = y.s.get("https://query2.finance.yahoo.com/v10/finance/quoteSummary/" + sym,
                               params={"modules": "financialData,calendarEvents,defaultKeyStatistics,earningsTrend",
                                       "crumb": y.crumb, "formatted": "false"}, timeout=25)
                y.requests += 1
                if resp.status_code == 429:
                    time.sleep(20)
                    continue
                if resp.status_code in (401, 403):
                    y.connect()
                    continue
                break
            if resp.status_code == 200:
                r0 = ((resp.json().get("quoteSummary") or {}).get("result") or [{}])[0] or {}
                fd, ce, ks = r0.get("financialData") or {}, r0.get("calendarEvents") or {}, r0.get("defaultKeyStatistics") or {}
                d.update(street_mean=num(raw(fd.get("targetMeanPrice"))), street_median=num(raw(fd.get("targetMedianPrice"))),
                         street_high=num(raw(fd.get("targetHighPrice"))), street_low=num(raw(fd.get("targetLowPrice"))),
                         street_n=raw(fd.get("numberOfAnalystOpinions")), rec=fd.get("recommendationKey"),
                         fcf=num(raw(fd.get("freeCashflow"))), revenue_growth=num(raw(fd.get("revenueGrowth"))),
                         last_split=ks.get("lastSplitFactor"), last_split_date=iso(ts(raw(ks.get("lastSplitDate")))))
                # Dec 21, 2026: this and next fiscal year's Street estimates, and where the EPS figure stood 90 days ago.
                # Yahoo keeps the old year-end label on "0y" for a few weeks after a year-end report: when "end" is
                # already past, the figures belong to the year after it.
                for x in (r0.get("earningsTrend") or {}).get("trend") or []:
                    if x.get("period") in ("0y", "+1y"):
                        ee, et_, re_ = x.get("earningsEstimate") or {}, x.get("epsTrend") or {}, x.get("revenueEstimate") or {}
                        d["est_" + ("y0" if x["period"] == "0y" else "y1")] = {
                            "end": x.get("endDate"), "eps": num(raw(ee.get("avg"))), "eps_n": raw(ee.get("numberOfAnalysts")),
                            "eps_90d_ago": num(raw(et_.get("90daysAgo"))), "eps_30d_ago": num(raw(et_.get("30daysAgo"))),
                            "year_ago_eps": num(raw(ee.get("yearAgoEps"))), "revenue": num(raw(re_.get("avg")))}
                e = (ce.get("earnings") or {})
                dates = [iso(ts(raw(x))) for x in (e.get("earningsDate") or [])]
                d["calendar_earnings"] = [x for x in dates if x]
                d["ex_dividend"] = iso(ts(raw(ce.get("exDividendDate"))))
            else:
                d["summary_error"] = "HTTP %s" % resp.status_code
        except Exception as ex:  # noqa: BLE001
            d["summary_error"] = str(ex)[:120]
            errors.append("%s: %s" % (sym, ex))
        res[r["ticker"]] = d
        time.sleep(0.35)
    now = dt.datetime.now(UTC)
    doc = {"schema": "tfsa-fundamentals/1", "generated_at": iso(now),
           "generated_at_et": now.astimezone(ET).strftime("%Y-%m-%d %H:%M:%S %Z"),
           "source": "yahoo v7 batch quote + v10 quoteSummary" + versions(), "seconds": round(time.time() - t0, 1),
           "yahoo_requests": y.requests,
           "counts": {"names": len(rows), "priced": sum(1 for v in res.values() if v.get("price")),
                      "street": sum(1 for v in res.values() if v.get("street_mean")),
                      "summary_errors": [k for k, v in res.items() if v.get("summary_error")]},
           "names": res, "errors": errors[:30]}
    json.dump(doc, open(os.path.join(out, "tfsa_fundamentals.json"), "w", encoding="utf-8"), indent=1, ensure_ascii=False)
    log("fundamentals: %d priced, %d with Street targets, %d errors, %d requests, %.0f s" % (
        doc["counts"]["priced"], doc["counts"]["street"], len(doc["counts"]["summary_errors"]), y.requests, doc["seconds"]))


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "out")
