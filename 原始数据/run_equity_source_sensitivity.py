import ast
import datetime as dt
import hashlib
import json
from pathlib import Path
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd

ROOT = Path(__file__).parent.parent
OUT = ROOT/'稳健性验证数据'
data = json.loads((ROOT/'预测研究数据/forecast_dataset.json').read_text())
original = json.loads((ROOT/'预测研究数据/rolling_predictions.json').read_text())
BASE = data['methodology']['base_features']
EXTRA = data['methodology']['added_features']
CAL = data['methodology']['calendar']
SEED = 20261201
tree = ast.parse((ROOT/'原始数据/run_forecast_study.py').read_text())
names = {'standardize', 'design', 'sigmoid', 'fit_models', 'predict', 'loss_rows', 'auc', 'bootstrap_comparison', 'score'}
exec(compile(ast.Module(body=[n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name in names], type_ignores=[]), 'pure_model_functions', 'exec'), globals())

parts = []
for p in sorted((ROOT/'原始数据').glob('sh000300_20*.json')):
    d = json.loads(p.read_text())['data']['sh000300']
    parts.extend([r[0] for r in d.get('day', d.get('qfqday', []))])
calendar = sorted(d for d in parts if d <= '2026-11-30')
assert len(set(calendar)) == len(calendar)
result = {'date': '2026-12-01', 'scope': 'h2 fixed-parameter equity price source sensitivity; not independent adjustment factors or forward evidence', 'studies': {}}
all_predictions = {}

for study_i, (pair, obj) in enumerate(data['datasets'].items()):
    symbol = obj['stock']
    code = 'sh'+symbol.split('.')[0]
    raw = json.loads((ROOT/'原始数据'/f'{symbol}.json').read_text())['chart']['result'][0]
    dates = [dt.datetime.fromtimestamp(t, ZoneInfo(raw['meta']['exchangeTimezoneName'])).strftime('%Y-%m-%d') for t in raw['timestamp']]
    factor = pd.Series(np.array(raw['indicators']['adjclose'][0]['adjclose'])/np.array(raw['indicators']['quote'][0]['close']), index=dates)
    records = []
    for path in sorted((OUT/'来源').glob(f'{code}_raw_*.json')):
        records.extend([r[:6] for r in json.loads(path.read_text())['data'][code]['day']])
    stock = pd.DataFrame(records, columns=['date', 'open', 'close', 'high', 'low', 'volume']).set_index('date').astype(float).sort_index().reindex(calendar)
    assert not stock.index.duplicated().any()
    for col in ['open', 'close', 'high', 'low']:
        stock[col] *= factor.reindex(stock.index)
    stock.loc[stock.volume.fillna(0) <= 0, ['open', 'close', 'high', 'low']] = np.nan
    sr = stock.close.pct_change(fill_method=None)
    f = pd.DataFrame(obj['rows']).set_index('date')
    f['stock_lag1'] = sr.shift(1).reindex(f.index)
    f['stock_lag5'] = (stock.close.shift(1)/stock.close.shift(6)-1).reindex(f.index)
    f['stock_vol20'] = sr.rolling(20, min_periods=20).std(ddof=0).shift(1).reindex(f.index)
    f['entry_open'] = stock.open.reindex(f.index)
    f['entry_close'] = stock.close.reindex(f.index)
    f['y_2'] = (stock.close.shift(-2)/stock.open-1).reindex(f.index)
    f['valid_features'] = f[BASE+EXTRA+['entry_open']].notna().all(axis=1) & (f.commodity_new_count > 0)
    f['pos'] = f.pos.astype(int)
    f['date'] = f.index
    old_dates = {r['date'] for r in original[pair] if r['horizon'] == 2 and r['actual'] is not None}
    model_rows = {'linear': [], 'bins': []}
    folds = []
    for first in range(504, len(CAL), 21):
        train = f[f.valid_features & f.y_2.notna() & (f.pos+2 < first)]
        test = f[f.valid_features & (f.pos >= first) & (f.pos < first+21)]
        if test.empty:
            continue
        assert max(train.exit_date_2) < CAL[first]
        y = train.y_2.to_numpy(dtype=float)
        b = fit_models(train[BASE].to_numpy(dtype=float), y)
        a = fit_models(train[BASE+EXTRA].to_numpy(dtype=float), y)
        rb, pb = predict(b, test[BASE].to_numpy(dtype=float))
        ra, pa = predict(a, test[BASE+EXTRA].to_numpy(dtype=float))
        fitted_r, fitted_p = predict(b, train[BASE].to_numpy(dtype=float))
        bins = np.searchsorted([-.02, -.005, .005, .02], train.commodity_new.to_numpy(dtype=float), side='right')
        counts = np.bincount(bins, minlength=5)
        cr = np.bincount(bins, weights=y-fitted_r, minlength=5)/(counts+50)
        cp = np.bincount(bins, weights=(y > 0).astype(float)-fitted_p, minlength=5)/(counts+50)
        folds.append({'start': CAL[first], 'train_n': len(train), 'last_label_exit': max(train.exit_date_2)})
        for k, (_, r) in enumerate(test.iterrows()):
            row = {'date': r.date, 'horizon': 2, 'pos': int(r.pos),
                   'actual': float(r.y_2) if pd.notna(r.y_2) else None,
                   'return_constant': b['train_mean'], 'probability_constant': b['train_positive_rate'],
                   'return_controls': float(rb[k]), 'probability_controls': float(pb[k])}
            model_rows['linear'].append(dict(row, return_augmented=float(ra[k]), probability_augmented=float(pa[k])))
            group = int(np.searchsorted([-.02, -.005, .005, .02], float(r.commodity_new), side='right'))
            model_rows['bins'].append(dict(row, return_augmented=float(rb[k]+cr[group]), probability_augmented=float(np.clip(pb[k]+cp[group], 1e-6, 1-1e-6))))
    summaries = {}
    for m, rows in model_rows.items():
        same = [r for r in rows if r['date'] in old_dates]
        assert len(same) == len(old_dates)
        summaries[m] = {'all_valid_dates': score(rows, True, SEED+100+study_i*10),
                        'original_scoring_dates': score(same, True, SEED+200+study_i*10),
                        'original_date_years': {year: score([r for r in same if r['date'].startswith(year)]) for year in sorted({r['date'][:4] for r in same})}}
    result['studies'][pair] = {'source': 'Tencent raw stock OHLC times frozen Yahoo same-date adjustment factors',
                             'valid_feature_dates': int(f.valid_features.sum()), 'folds': folds, 'metrics': summaries}
    all_predictions[pair] = model_rows
    print(json.dumps({'pair': pair, 'valid_feature_dates': int(f.valid_features.sum()),
                      'primary_h2_same_dates': {m: s['original_scoring_dates']['incremental']['r2_relative_controls'] for m, s in summaries.items()}}, ensure_ascii=False), flush=True)

result['input_sha256'] = {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in (OUT/'来源').glob('*_raw_*.json')}
(OUT/'equity_source_sensitivity.json').write_text(json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False))
(OUT/'equity_source_sensitivity_predictions.json').write_text(json.dumps(all_predictions, ensure_ascii=False, indent=2, allow_nan=False))
