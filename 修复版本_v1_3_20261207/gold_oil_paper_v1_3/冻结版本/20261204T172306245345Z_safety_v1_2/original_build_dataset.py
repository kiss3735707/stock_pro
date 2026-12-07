import datetime as dt
import hashlib
import json
from pathlib import Path
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd

ROOT=Path(__file__).parent
OUT=ROOT.parent/'预测研究数据'
OUT.mkdir(exist_ok=True)
START='2021-11-30'
END_C='2026-11-27'
END_A='2026-11-30'
BASE=['stock_lag1','stock_lag5','stock_vol20','market_lag1','market_lag5']
ADDED=['commodity_new','commodity_lag5']
PAIRS=[('gold_chifeng','600988.SS','GC=F'),('brent_petrochina','601857.SS','BZ=F'),('wti_petrochina','601857.SS','CL=F')]


def yahoo(symbol):
    p=ROOT/(symbol.replace('=','_')+'.json')
    r=json.loads(p.read_text())['chart']['result'][0]
    z=ZoneInfo(r['meta']['exchangeTimezoneName'])
    ix=[dt.datetime.fromtimestamp(t,z).strftime('%Y-%m-%d') for t in r['timestamp']]
    f=pd.DataFrame(r['indicators']['quote'][0],index=ix)
    adj=r['indicators'].get('adjclose',[{}])[0].get('adjclose')
    if adj is not None:
        factors=np.asarray(adj,dtype=float)/f['close'].to_numpy()
        for name in ['open','high','low','close']:
            f[name]=f[name]*factors
    assert not f.index.duplicated().any(),symbol
    return f.sort_index()


parts=[]
for p in sorted(ROOT.glob('sh000300_20*.json')):
    d=json.loads(p.read_text())['data']['sh000300']
    parts.extend([row[:6] for row in d.get('day',d.get('qfqday',[]))])
market=pd.DataFrame(parts,columns=['date','open','close','high','low','volume']).set_index('date').astype(float).sort_index().loc[:END_A]
assert not market.index.duplicated().any()
calendar=market.index.tolist()
study_calendar=[d for d in calendar if d>=START]
study_pos={d:i for i,d in enumerate(study_calendar)}
mr=market['close'].pct_change(fill_method=None)
datasets={}
audit={}

for name,ss,cc in PAIRS:
    stock=yahoo(ss).loc[:END_A].reindex(calendar)
    stock.loc[stock['volume'].fillna(0)<=0,['open','high','low','close']]=np.nan
    commodity=yahoo(cc).dropna(subset=['close']).loc[:END_C]
    commodity=commodity[commodity['close']>0]
    cr=commodity['close'].pct_change(fill_method=None)
    cr5=commodity['close'].pct_change(5,fill_method=None)
    sr=stock['close'].pct_change(fill_method=None)
    f=pd.DataFrame(index=calendar)
    f['stock_lag1']=sr.shift(1)
    f['stock_lag5']=stock['close'].shift(1)/stock['close'].shift(6)-1
    f['stock_vol20']=sr.rolling(20,min_periods=20).std(ddof=0).shift(1)
    f['market_lag1']=mr.shift(1)
    f['market_lag5']=market['close'].shift(1)/market['close'].shift(6)-1
    f['entry_open']=stock['open']
    f['entry_close']=stock['close']
    f['opening_gap']=stock['open']/stock['close'].shift(1)-1
    f['reaction_close_to_close']=stock['close']/stock['close'].shift(1)-1
    for h in [0,1,2,3]:
        f[f'y_{h}']=stock['close'].shift(-h)/stock['open']-1
        f[f'market_y_{h}']=market['close'].shift(-h)/market['open']-1
    commodity_dates=commodity.index.to_numpy()
    extra={}
    for i,date in enumerate(calendar):
        if date<START or i==0:
            continue
        previous=calendar[i-1]
        k=int(np.searchsorted(commodity_dates,date,side='left'))
        first=int(np.searchsorted(commodity_dates,previous,side='left'))
        new=cr.iloc[first:k].dropna()
        last_date=str(commodity_dates[k-1]) if k>0 else None
        newret=float(np.prod(1+new.to_numpy())-1) if len(new)>0 else np.nan
        lag5=float(cr5.iloc[k-1]) if k>0 and pd.notna(cr5.iloc[k-1]) else np.nan
        extra[date]={'commodity_new':newret,'commodity_lag5':lag5,'commodity_new_count':len(new),'commodity_last_date':last_date,'feature_stock_max_date':previous,'pos':study_pos[date]}
    x=pd.DataFrame.from_dict(extra,orient='index')
    f=f.join(x).loc[study_calendar]
    reasons={}
    invalid=[]
    for date,row in f.iterrows():
        reason=[]
        if pd.isna(row['entry_open']):reason.append('entry_suspended_or_missing')
        if row['commodity_new_count']==0:reason.append('no_new_completed_commodity_observation')
        if row[BASE].isna().any():reason.append('missing_stock_or_market_history')
        if row[ADDED].isna().any() and row['commodity_new_count']!=0:reason.append('missing_commodity_history')
        for item in reason:reasons[item]=reasons.get(item,0)+1
        if reason:invalid.append({'date':date,'reasons':reason})
    f['valid_features']=f[BASE+ADDED+['entry_open']].notna().all(axis=1)&(f['commodity_new_count']>0)
    for h in [0,1,2,3]:
        endings=pd.Series(calendar,index=calendar).shift(-h).loc[study_calendar]
        f[f'exit_date_{h}']=endings
    f['date']=f.index
    records=json.loads(f.reset_index(drop=True).to_json(orient='records',double_precision=15))
    datasets[name]={'stock':ss,'commodity':cc,'rows':records}
    audit[name]={
        'calendar_rows':len(f),'valid_feature_rows':int(f.valid_features.sum()),
        'usable_targets':{str(h):int((f.valid_features&f[f'y_{h}'].notna()).sum()) for h in [0,1,2,3]},
        'invalid_feature_reasons_counts_nonexclusive':reasons,'invalid_feature_rows':invalid,
        'merged_holiday_rows':int((f['commodity_new_count']>1).sum()),
        'last_date':f.index[-1],
    }
    assert all(r['commodity_last_date']<r['date'] for r in records if r['commodity_last_date'] is not None)
    assert all(r['feature_stock_max_date']<r['date'] for r in records)

sources={p.name:hashlib.sha256(p.read_bytes()).hexdigest() for p in ROOT.glob('*.json') if p.name!='results.json'}
result={'methodology':{'start':START,'commodity_cutoff':END_C,'equity_cutoff':END_A,'base_features':BASE,'added_features':ADDED,'calendar':study_calendar,'initial_training_sessions':504,'refit_sessions':21,'source_sha256':sources},'audit':audit,'datasets':datasets}
(OUT/'forecast_dataset.json').write_text(json.dumps(result,ensure_ascii=False,indent=2,allow_nan=False))
print(json.dumps({'output':str(OUT/'forecast_dataset.json'),'coverage':{k:{a:b for a,b in v.items() if a!='invalid_feature_rows'} for k,v in audit.items()}},ensure_ascii=False))
