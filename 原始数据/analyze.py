import bisect
import datetime as dt
import json
from pathlib import Path
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd

ROOT = Path(__file__).parent
START = '2021-11-30'
END_COMMODITY = '2026-11-27'
END_EQUITY = '2026-11-30'
HORIZONS = (0, 1, 2, 3, 5, 20)


def yahoo(symbol):
    obj = json.loads((ROOT / (symbol.replace('=', '_') + '.json')).read_text())
    r = obj['chart']['result'][0]
    z = ZoneInfo(r['meta']['exchangeTimezoneName'])
    dates = [dt.datetime.fromtimestamp(t, z).strftime('%Y-%m-%d') for t in r['timestamp']]
    q = r['indicators']['quote'][0]
    data = pd.DataFrame(q, index=dates)
    adj = r['indicators'].get('adjclose', [{}])[0].get('adjclose')
    if adj is not None:
        factor = np.array(adj, dtype=float) / data['close'].to_numpy(dtype=float)
        for col in ['open', 'high', 'low', 'close']:
            data[col] *= factor
    data = data.dropna(subset=['open', 'close'])
    assert not data.index.duplicated().any(), symbol
    assert (data[['open', 'close']] > 0).all().all(), symbol
    return data, r


bench_parts = []
for f in sorted(ROOT.glob('sh000300_20*.json')):
    d = json.loads(f.read_text())['data']['sh000300']
    rows = d.get('day', d.get('qfqday', []))
    bench_parts.extend(rows)
benchmark = pd.DataFrame(bench_parts, columns=['date', 'open', 'close', 'high', 'low', 'volume']).set_index('date').astype(float)
assert not benchmark.index.duplicated().any()
benchmark = benchmark.sort_index().loc[:END_EQUITY]
calendar = benchmark.index.tolist()


def stock_frame(symbol):
    frame, raw = yahoo(symbol)
    frame = frame.loc[:END_EQUITY]
    # Leave suspension/missing observations unavailable; do not invent execution prices.
    frame.loc[frame['volume'].fillna(0) <= 0, ['open', 'close', 'high', 'low']] = np.nan
    return frame.reindex(calendar), raw


def signal_events(commodity, trigger):
    returns = commodity['close'].pct_change(fill_method=None)
    out = []
    run_start = None
    run_factor = 1.
    crossed = False
    for i in range(1, len(commodity)):
        date = commodity.index[i]
        r = float(returns.iloc[i])
        if trigger == 'daily_5':
            if r > .05 and START <= date <= END_COMMODITY:
                out.append(dict(signal_date=date, episode_start=date, commodity_return=r, run_sessions=1))
        elif trigger == 'consecutive_15':
            if r > 0:
                if run_start is None:
                    run_start = commodity.index[i-1]
                    run_n = 0
                run_factor *= 1 + r
                run_n += 1
                if not crossed and run_factor - 1 > .15:
                    crossed = True
                    if START <= date <= END_COMMODITY:
                        out.append(dict(signal_date=date, episode_start=run_start, commodity_return=run_factor-1, run_sessions=run_n))
            else:
                run_start = None
                run_factor = 1.
                crossed = False
    return out


def enrich(events, stock):
    out = []
    for original in events:
        e = dict(original)
        i = bisect.bisect_right(calendar, e['signal_date'])
        if i >= len(calendar):
            e['status'] = 'no_later_a_session'
            out.append(e)
            continue
        date = calendar[i]
        e['entry_date'] = date
        e['entry_index'] = i
        e['entry_open_adjusted'] = float(stock.iloc[i]['open']) if pd.notna(stock.iloc[i]['open']) else None
        e['status'] = 'available' if e['entry_open_adjusted'] is not None else 'suspended_or_missing_open'
        if i > 0 and pd.notna(stock.iloc[i-1]['close']) and pd.notna(stock.iloc[i]['close']):
            e['reaction_close_to_close'] = float(stock.iloc[i]['close'] / stock.iloc[i-1]['close'] - 1)
            e['opening_gap'] = float(stock.iloc[i]['open'] / stock.iloc[i-1]['close'] - 1)
        if e['status'] == 'available':
            e['flat_opening_bar'] = bool(stock.iloc[i]['open'] == stock.iloc[i]['high'] == stock.iloc[i]['low'])
            for horizon in HORIZONS:
                end_i = i+horizon
                if end_i < len(calendar) and pd.notna(stock.iloc[end_i]['close']):
                    ret = float(stock.iloc[end_i]['close'] / stock.iloc[i]['open'] - 1)
                    benchret = float(benchmark.iloc[end_i]['close'] / benchmark.iloc[i]['open'] - 1)
                    e[f'return_{horizon}'] = ret
                    e[f'benchmark_{horizon}'] = benchret
                    e[f'excess_{horizon}'] = ret-benchret
                    e[f'exit_date_{horizon}'] = calendar[end_i]
        out.append(e)
    return out


def dedupe(events, spacing):
    result = []
    last = -100000
    for e in events:
        if 'entry_index' in e and e['entry_index'] > last+spacing:
            result.append(e)
            last = e['entry_index']
    return result


def summarize(events):
    result = {'raw_events':len(events), 'unique_entry_days':len(set(e.get('entry_date') for e in events if 'entry_date' in e))}
    for h in HORIZONS:
        valid = [e for e in events if f'return_{h}' in e and not e.get('flat_opening_bar')]
        values = np.array([e[f'return_{h}'] for e in valid])
        excess = np.array([e[f'excess_{h}'] for e in valid])
        if len(values):
            result[str(h)] = dict(n=len(values), mean=float(values.mean()), median=float(np.median(values)), win_rate=float((values>0).mean()), mean_excess=float(excess.mean()), median_excess=float(np.median(excess)), excess_win_rate=float((excess>0).mean()), min=float(values.min()), max=float(values.max()))
    return result


def correlation(commodity, stock):
    changes = commodity['close'].pct_change(fill_method=None)
    grouped = {}
    for date, value in changes.items():
        if START <= date <= END_COMMODITY and pd.notna(value):
            i = bisect.bisect_right(calendar, date)
            if i < len(calendar):
                grouped[calendar[i]] = grouped.get(calendar[i],1.)*(1+float(value))
    x = pd.Series({d:f-1 for d,f in grouped.items()},name='commodity')
    y = stock['close'].pct_change(fill_method=None).rename('stock')
    market = benchmark['close'].pct_change(fill_method=None).rename('market')
    join = pd.concat([x,y,market],axis=1).dropna()
    mat = np.column_stack([np.ones(len(join)),join['commodity'],join['market']])
    coefficients = np.linalg.lstsq(mat,join['stock'],rcond=None)[0]
    predicted = mat@coefficients
    r2 = 1- np.sum((join['stock']-predicted)**2)/np.sum((join['stock']-join['stock'].mean())**2)
    return dict(n=len(join), prior_commodity_vs_next_a_return_pearson=float(join['commodity'].corr(join['stock'])), beta_commodity_controlling_csi300=float(coefficients[1]), r_squared_two_factors=float(r2))


results = {
    'methodology':{
        'event_start':START,'commodity_cutoff':END_COMMODITY,'equity_cutoff':END_EQUITY,
        'gold':'Yahoo GC=F continuous COMEX gold futures USD, not spot',
        'oil_primary':'Yahoo BZ=F continuous Brent futures USD',
        'oil_sensitivity':'Yahoo CL=F continuous WTI futures USD',
        'stock_prices':'Yahoo dividend/split adjusted OHLC; Tencent recent daily OHLC cross-check',
        'benchmark':'Tencent CSI300 price index; excludes dividends, so excess returns vs adjusted stock mildly favor stock',
        'daily_trigger':'close/previous close - 1 > 5%',
        'consecutive_trigger':'first close crossing +15% in uninterrupted strictly positive daily closes; zero/negative resets run',
        'entry':'first CSI300 trading day strictly after US commodity date, adjusted stock open; skip missing/suspension',
        'exit':'close h CSI300 trading sessions after entry day, h=0,1,2,3,5,20; h=0 is an intraday price reaction only, not an executable same-day round trip for these A-shares; h>=1 permits next-day minimum holding in theory',
        'holding_windows':list(HORIZONS),
        'selection_direction':'Commodity threshold selects every signal; stock return is an outcome, not an inclusion filter. No positive-stock-return condition or causal attribution is imposed.',
        'deduplication':'raw events retained; same-entry dedup and separate greedy 20-session spacing summaries also reported',
        'limitations':['Public continuous futures can contain roll artifacts; settlement/roll confirmation pending.','Indicative open-to-close outcomes are not executed strategy returns; no transaction costs or slippage.','No complete historical limit-up entry/limit-down exit feasibility audit.','Event-news attribution remains separate and incomplete.','Gold daily >5% sample may be too small to infer predictive power.','CSI300 is a price index vs stock dividend-adjusted series.'],
    },'studies':{},'cross_checks':{}
}

for stock_symbol,commodity_symbol,label in [('600988.SS','GC=F','赤峰黄金_黄金'),('601857.SS','BZ=F','中国石油_布伦特'),('601857.SS','CL=F','中国石油_WTI')]:
    stock, raw = stock_frame(stock_symbol)
    commodity,_ = yahoo(commodity_symbol)
    commodity = commodity.loc[:END_COMMODITY]
    study = {'stock':stock_symbol,'commodity':commodity_symbol,'correlation':correlation(commodity,stock),'triggers':{}}
    baseline = []
    for i,date in enumerate(calendar):
        if START <= date <= END_EQUITY and i > 0:
            baseline.append(dict(signal_date=calendar[i-1],episode_start=calendar[i-1],commodity_return=0.,run_sessions=0))
    study['unconditional_all_entry_days'] = summarize(enrich(baseline,stock))
    for trigger in ['daily_5','consecutive_15']:
        events = enrich(signal_events(commodity,trigger),stock)
        study['triggers'][trigger] = dict(raw=summarize(events),unique_entry=summarize(dedupe(events,0)),spaced_20=summarize(dedupe(events,20)),events=events)
    results['studies'][label]=study

for symbol in ['600988.SS','601857.SS']:
    f,raw = yahoo(symbol)
    d=json.loads((ROOT/('sh'+symbol[:6]+'_check.json')).read_text())['data']['sh'+symbol[:6]]
    t=pd.DataFrame([row[:6] for row in d.get('qfqday',d.get('day'))],columns=['date','open','close','high','low','volume']).set_index('date').astype(float)
    # Compare daily changes, not absolute adjusted level, because qfq and Yahoo dividend factors can differ.
    common=pd.concat([f['close'].pct_change(fill_method=None).rename('yahoo'),t['close'].pct_change(fill_method=None).rename('tencent')],axis=1).dropna()
    diff=(common.yahoo-common.tencent).abs()
    bad=common[diff>.002].copy()
    results['cross_checks'][symbol] = dict(compared_sessions=len(common),median_absolute_return_difference=float(diff.median()),max_absolute_return_difference=float(diff.max()),over_20bp=bad.reset_index().to_dict(orient='records'))

out = ROOT/'results.json'
out.write_text(json.dumps(results,ensure_ascii=False,indent=2,allow_nan=False))
for label,s in results['studies'].items():
    print(label, json.dumps({'correlation':s['correlation'],'baseline':s['unconditional_all_entry_days'],'triggers':{k:{z:v[z] for z in ['raw','unique_entry','spaced_20']} for k,v in s['triggers'].items()}},ensure_ascii=False))
    for trigger,v in s['triggers'].items():
        print('EVENT_DATES',label,trigger,[(e['signal_date'],round(e['commodity_return']*100,2),e.get('entry_date'),round(e.get('return_5',float('nan'))*100,2)) for e in v['events']])
print('CROSS_CHECKS',json.dumps(results['cross_checks'],ensure_ascii=False))
print('SAVED',out)
