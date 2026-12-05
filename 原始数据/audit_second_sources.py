import datetime as dt
import hashlib
import html
import json
import re
from pathlib import Path
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd

ROOT = Path(__file__).parent.parent
OUT = ROOT/'稳健性验证数据'
SRC = OUT/'来源'
START, END = '2021-11-30', '2026-11-27'

def yahoo(symbol):
    item = json.loads((ROOT/'原始数据'/f'{symbol}.json').read_text())['chart']['result'][0]
    dates = [dt.datetime.fromtimestamp(t, ZoneInfo(item['meta']['exchangeTimezoneName'])).strftime('%Y-%m-%d') for t in item['timestamp']]
    return pd.DataFrame(item['indicators']['quote'][0], index=dates).sort_index()

def parse_eia(filename):
    text = (SRC/filename).read_text()
    pattern = r"<td class='B6'>(.*?)</td>((?:\s*<td class='B3'>.*?</td>){5})"
    rows = re.findall(pattern, text, re.S)
    records = {}
    for label, cells in rows:
        label = html.unescape(label).strip()
        m = re.match(r'(\d{4})\s+([A-Za-z]{3})-\s*(\d{1,2})\s+to', label)
        assert m, label
        day = dt.datetime.strptime('-'.join(m.groups()), '%Y-%b-%d').date()
        assert day.weekday() == 0
        values = re.findall(r"<td class='B3'>(.*?)</td>", cells, re.S)
        assert len(values) == 5
        for j, value in enumerate(values):
            value = html.unescape(value).strip()
            if not value:
                continue
            try:
                number = float(value)
            except ValueError:
                continue
            date = (day+dt.timedelta(days=j)).isoformat()
            assert date not in records
            records[date] = number
    assert len(records) > 8000
    release = re.search(r'Release Date:\s*([^<]+)', text)
    return pd.Series(records, dtype=float).sort_index(), release.group(1).strip() if release else None

def returns_same_intervals(a, b):
    def make(s, suffix):
        return pd.DataFrame({f'return_{suffix}': s.pct_change(fill_method=None),
                             f'previous_{suffix}': pd.Series(s.index, index=s.index).shift(1)})
    f = make(a, 'a').join(make(b, 'b'), how='inner')
    return f[(f.previous_a == f.previous_b) & (f.index >= START) & (f.index <= END)].dropna()

audit = {'date': '2026-12-01', 'stock_raw_price_checks': {}, 'oil_spot_direction_checks': {},
         'limits': [
             'Tencent and Yahoo are separate public distributors; upstream source independence is not established.',
             'Raw stock OHLC checks do not independently validate dividend/split adjustments.',
             'EIA is physical spot, not the Yahoo NYMEX continuous futures series: cannot validate contract rolls or settlements.',
             'EIA publication timestamps and vintage history were not reconstructed; spot data are not predictive inputs.',
             'Gold single-contract settlement and futures roll validation remain incomplete.'],
         'source_sha256': {p.name: hashlib.sha256(p.read_bytes()).hexdigest()
                           for p in SRC.iterdir() if p.suffix in {'.json', '.html'} and not p.name.startswith('manifest')}}

calendar = json.loads((ROOT/'预测研究数据/forecast_dataset.json').read_text())['methodology']['calendar']
for code, symbol in [('sh600988', '600988.SS'), ('sh601857', '601857.SS')]:
    records = []
    for p in sorted(SRC.glob(f'{code}_raw_*.json')):
        block = json.loads(p.read_text())['data'][code]
        assert 'day' in block and 'qfqday' not in block
        records.extend([r[:6] for r in block['day']])
    tencent = pd.DataFrame(records, columns=['date', 'open', 'close', 'high', 'low', 'volume']).set_index('date').astype(float).sort_index()
    assert not tencent.index.duplicated().any()
    tencent = tencent[tencent.volume > 0].loc[START:'2026-11-30']
    y = yahoo(symbol)
    y = y[y.volume > 0].loc[START:'2026-11-30']
    common = y.index.intersection(tencent.index)
    errors = (y.loc[common, ['open', 'close']] - tencent.loc[common, ['open', 'close']]).abs()
    yr = y.reindex(calendar)
    tr = tencent.reindex(calendar)
    compare = pd.DataFrame({'yahoo': yr.close.shift(-2)/yr.open-1, 'tencent': tr.close.shift(-2)/tr.open-1}).dropna()
    diff = (compare.yahoo-compare.tencent).abs()
    audit['stock_raw_price_checks'][symbol] = {
        'common_dates': len(common), 'first': common.min(), 'last': common.max(),
        'yahoo_only_dates': sorted(set(y.index)-set(tencent.index)),
        'tencent_only_dates': sorted(set(tencent.index)-set(y.index)),
        'max_open_absolute_yuan_difference': float(errors.open.max()),
        'max_close_absolute_yuan_difference': float(errors.close.max()),
        'open_or_close_over_half_cent_count': int((errors.max(axis=1) > .005).sum()),
        'raw_h2_return_n': len(compare), 'raw_h2_return_max_absolute_difference': float(diff.max()),
        'largest_raw_price_differences': [{'date': d, 'max_yuan_difference': float(v)} for d, v in errors.max(axis=1).nlargest(5).items()],
    }

for name, file, symbol in [('brent', 'eia_brent_daily.html', 'BZ_F'), ('wti', 'eia_wti_daily.html', 'CL_F')]:
    spot, release = parse_eia(file)
    future = yahoo(symbol).close.dropna().loc[:END]
    spot = spot.loc[:END]
    f = returns_same_intervals(future, spot)
    difference = (f.return_a-f.return_b).abs()
    item = {
        'source': f'EIA {name} physical spot vs Yahoo continuous futures; different instruments',
        'eia_release_date': release, 'first_common_return_date': f.index.min(), 'last_common_return_date': f.index.max(),
        'same_preceding_and_current_date_intervals': len(f),
        'return_correlation': float(f.return_a.corr(f.return_b)),
        'strict_sign_agreement_rate': float((np.sign(f.return_a) == np.sign(f.return_b)).mean()),
        'median_absolute_return_difference': float(difference.median()),
        'max_absolute_return_difference': float(difference.max()),
        'largest_return_differences': [dict(date=d, preceding_date=f.at[d, 'previous_a'],
                                           futures_return=float(f.at[d, 'return_a']), spot_return=float(f.at[d, 'return_b']))
                                       for d in difference.nlargest(5).index],
        'annual': {},
    }
    for year in sorted({d[:4] for d in f.index}):
        g = f.loc[[d for d in f.index if d.startswith(year)]]
        item['annual'][year] = {'n': len(g), 'correlation': float(g.return_a.corr(g.return_b)),
                                'sign_agreement_rate': float((np.sign(g.return_a) == np.sign(g.return_b)).mean())}
    audit['oil_spot_direction_checks'][name] = item

(OUT/'second_source_audit.json').write_text(json.dumps(audit, ensure_ascii=False, indent=2, allow_nan=False))
print(json.dumps({k: v for k, v in audit.items() if k != 'source_sha256'}, ensure_ascii=False, indent=2))

