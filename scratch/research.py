"""One-off: SEC filings for eight names (company facts, latest results release, latest 10-Q). Public SEC data only."""
import sys, json, re, time, html, requests
from pathlib import Path
out = Path(sys.argv[1]); out.mkdir(parents=True, exist_ok=True)
H = {'User-Agent': 'tfsa-prices research tfsa-price-robot@users.noreply.github.com', 'Accept-Encoding': 'gzip, deflate'}
CIK = {'SPGI': 64040, 'MSI': 68505, 'WM': 823768, 'CP': 16875, 'WPM': 1323404, 'WAB': 943452, 'FIX': 1035983, 'HUBB': 48898}
def get(u):
    for i in range(4):
        r = requests.get(u, headers=H, timeout=60); time.sleep(.4)
        if r.status_code == 200: return r
        time.sleep(3)
    print('FAIL', r.status_code, u); return None
def text(h):
    h = re.sub(r'(?is)<(script|style|ix:header).*?</\1>', ' ', h); h = re.sub(r'(?i)</(td|th)>', ' | ', h); h = re.sub(r'(?i)<(br|/p|/div|/tr|/li|/h\d)[^>]*>', '\n', h)
    h = html.unescape(re.sub(r'<[^>]+>', ' ', h)); h = re.sub(r'[ \t\xa0]+', ' ', h); h = re.sub(r'(\| )+', '| ', h); return re.sub(r'\n\s*\n+', '\n', h)
facts, log = {}, {}
for t, c in CIK.items():
    r = get(f'https://data.sec.gov/api/xbrl/companyfacts/CIK{c:010d}.json')
    if r:
        j = r.json(); keep = {}
        for ns, d in j['facts'].items():
            for k, v in d.items():
                if re.search(r'^(Revenue|Sales|EarningsPerShareDiluted|DilutedEarnings|NetIncomeLoss$|ProfitLoss$|OperatingIncomeLoss$|WeightedAverageNumberOfDiluted)', k):
                    rows = [x for u in v['units'].values() for x in u if x.get('form', '')[:4] in ('10-K', '40-F') and x.get('fp') == 'FY']
                    if rows: keep[f'{ns}:{k}'] = [{q: x.get(q) for q in ('start', 'end', 'val', 'fy', 'form', 'filed')} for x in rows]
        facts[t] = {'name': j['entityName'], 'facts': keep}
    s = get(f'https://data.sec.gov/submissions/CIK{c:010d}.json')
    if not s: continue
    f = s.json()['filings']['recent']; rows = list(zip(f['form'], f['filingDate'], f['accessionNumber'], f['primaryDocument'], f.get('items', [''] * len(f['form']))))
    log[t] = [r for r in rows if r[1] >= '2026-09-15'][:60]
    n = 0
    for form, date, acc, doc, items in rows:
        if date < '2026-10-10': break
        base = f"https://www.sec.gov/Archives/edgar/data/{c}/{acc.replace('-', '')}/"
        if (form == '8-K' and '2.02' in items) or form in ('10-Q',) or (form == '6-K' and '2026-11-01' <= date <= '2026-11-12') or (form == '8-K' and date >= '2026-11-15'):
            idx = get(base + 'index.json')
            if not idx: continue
            for it in idx.json()['directory']['item']:
                nm = it['name']
                if nm.lower().endswith('.htm') and 'index' not in nm and not re.match(r'(?i)r\d+\.htm', nm):
                    p = get(base + nm)
                    if p: (out / f'{t}_{form}_{date}_{nm}.txt').write_text(base + nm + '\n' + text(p.text), encoding='utf-8'); n += 1
    print(t, 'files', n)
json.dump(facts, open(out / 'facts.json', 'w')); json.dump(log, open(out / 'log.json', 'w'))
