import bisect
import datetime as dt
import hashlib
import json
from pathlib import Path
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd

ROOT=Path(__file__).parent.parent
RAW=ROOT/'原始数据'
OUT=ROOT/'预测研究数据'
ds=json.loads((OUT/'forecast_dataset.json').read_text())
r=json.loads((OUT/'forecast_results.json').read_text())
pred=json.loads((OUT/'rolling_predictions.json').read_text())
BASE=ds['methodology']['base_features']
EXTRA=ds['methodology']['added_features']
CAL=ds['methodology']['calendar']


def close_enough(a,b,why):
    assert np.isclose(a,b,atol=1e-11,rtol=1e-9),(why,a,b)


def raw_yahoo(symbol,stock=False):
    obj=json.loads((RAW/(symbol.replace('=','_')+'.json')).read_text())['chart']['result'][0]
    z=ZoneInfo(obj['meta']['exchangeTimezoneName'])
    quotes=obj['indicators']['quote'][0]
    adjusted=obj['indicators'].get('adjclose',[{}])[0].get('adjclose')
    output={}
    for i,t in enumerate(obj['timestamp']):
        date=dt.datetime.fromtimestamp(t,z).strftime('%Y-%m-%d')
        close=quotes['close'][i]
        if close is None or close<=0:continue
        valid=not stock or (quotes['volume'][i] is not None and quotes['volume'][i]>0)
        adj=adjusted[i] if adjusted is not None else close
        output[date]={'close':adj if stock and valid else (close if not stock else np.nan),'open':quotes['open'][i]*adj/close if quotes['open'][i] is not None and valid else np.nan}
    return output


market={}
for p in RAW.glob('sh000300_20*.json'):
    d=json.loads(p.read_text())['data']['sh000300']
    for row in d.get('day',d.get('qfqday',[])):
        assert row[0] not in market
        market[row[0]]=float(row[2])
FULLCAL=sorted(d for d in market if d<='2026-11-30')
assert CAL==[d for d in FULLCAL if d>='2021-11-30']
features_verified=0
targets_verified=0
ridge_predictions_verified=0
folds_verified=0
simulated_trades_verified=0

for name,expected in ds['methodology']['source_sha256'].items():
    assert hashlib.sha256((RAW/name).read_bytes()).hexdigest()==expected,name

for name,obj in ds['datasets'].items():
    stock=raw_yahoo(obj['stock'],True)
    commodity=raw_yahoo(obj['commodity'])
    cdates=sorted(d for d in commodity if d<='2026-11-27')
    f=pd.DataFrame(obj['rows'])
    by_date={x['date']:x for x in obj['rows']}
    for row in obj['rows']:
        date=row['date'];i=FULLCAL.index(date)
        assert row['feature_stock_max_date']<date
        assert row['commodity_last_date']<date
        if not row['valid_features']:continue
        previous=FULLCAL[i-1]
        assert previous==row['feature_stock_max_date']
        sclose=lambda j:stock.get(FULLCAL[j],{}).get('close',np.nan)
        close_enough(row['stock_lag1'],sclose(i-1)/sclose(i-2)-1,(name,date,'stock_lag1'))
        close_enough(row['stock_lag5'],sclose(i-1)/sclose(i-6)-1,(name,date,'stock_lag5'))
        daily=[sclose(j)/sclose(j-1)-1 for j in range(i-20,i)]
        close_enough(row['stock_vol20'],np.std(daily,ddof=0),(name,date,'stock_vol20'))
        close_enough(row['market_lag1'],market[previous]/market[FULLCAL[i-2]]-1,(name,date,'market_lag1'))
        close_enough(row['market_lag5'],market[previous]/market[FULLCAL[i-6]]-1,(name,date,'market_lag5'))
        left=bisect.bisect_left(cdates,previous);right=bisect.bisect_left(cdates,date)
        assert right-left==row['commodity_new_count']>0
        cclose=lambda j:commodity[cdates[j]]['close']
        close_enough(row['commodity_new'],cclose(right-1)/cclose(left-1)-1,(name,date,'commodity_new'))
        close_enough(row['commodity_lag5'],cclose(right-1)/cclose(right-6)-1,(name,date,'commodity_lag5'))
        features_verified+=7
        for h in [0,1,2,3]:
            if row[f'y_{h}'] is None:continue
            exitday=FULLCAL[i+h]
            assert exitday==row[f'exit_date_{h}']
            close_enough(row[f'y_{h}'],stock[exitday]['close']/stock[date]['open']-1,(name,date,'target',h))
            targets_verified+=1

    for p in pred[name]:
        assert p['model_training_label_cutoff']<p['date']
        source=by_date[p['date']]
        if p['actual'] is not None:close_enough(p['actual'],source[f'y_{p["horizon"]}'],(name,p['date'],'prediction_actual'))
    for fold in r['studies'][name]['folds']:
        assert fold['train_last_label_exit']<fold['prediction_block_start']
        assert max(fold['controls_gradient'],fold['augmented_gradient'])<1e-4
        folds_verified+=1
    # Independent centered ridge solution for first/middle/last blocks of each horizon.
    for h in [1,2,3]:
        folds=[x for x in r['studies'][name]['folds'] if x['horizon']==h]
        for fold in [folds[0],folds[len(folds)//2],folds[-1]]:
            start=fold['prediction_block_start']
            train=f[f.valid_features.astype(bool)&f[f'y_{h}'].notna()&(f[f'exit_date_{h}']<start)]
            assert len(train)==fold['train_n']
            tests=[p for p in pred[name] if p['horizon']==h and start<=p['date']<=fold['prediction_block_end']]
            for model,columns in [('controls',BASE),('augmented',BASE+EXTRA)]:
                x=train[columns].to_numpy(dtype=float);y=train[f'y_{h}'].to_numpy(dtype=float)
                mean=x.mean(axis=0);scale=x.std(axis=0)
                scale=np.where(scale>1e-12,scale,1.)
                centered=(x-mean)/scale
                beta=np.linalg.solve(centered.T@centered+10*np.eye(len(columns)),centered.T@(y-y.mean()))
                for p in tests:
                    test=np.array([by_date[p['date']][c] for c in columns],dtype=float)
                    expected=y.mean()+((test-mean)/scale)@beta
                    close_enough(p['return_'+model],expected,(name,p['date'],'independent_ridge',h,model))
                    ridge_predictions_verified+=1
    for h in [1,2,3]:
        points=[p for p in pred[name] if p['horizon']==h and p['actual'] is not None]
        y=np.array([p['actual'] for p in points]);dy=(y>0).astype(float)
        m=r['studies'][name]['rolling_metrics'][str(h)]
        assert len(points)==m['n']
        for model in ['constant','controls','augmented']:
            rp=np.array([p['return_'+model] for p in points]);pp=np.array([p['probability_'+model] for p in points])
            assert ((pp>0)&(pp<1)).all()
            close_enough(np.mean((y-rp)**2),m[model]['mse'],(name,h,model,'MSE'))
            close_enough(np.mean((dy-pp)**2),m[model]['brier'],(name,h,model,'Brier'))
            close_enough(np.mean((pp>.5)==dy),m[model]['direction_accuracy'],(name,h,model,'accuracy'))
    for model,simulations in r['studies'][name]['mechanical_price_path_illustrations'].items():
        common_entries=None
        for cost,s in simulations.items():
            assert not s['blocked_positions']
            entries=[t['entry_date'] for t in s['trades']]
            if common_entries is None:common_entries=entries
            else:assert entries==common_entries
            cash=1.;last_exit=''
            for trade in s['trades']:
                assert trade['entry_date']>last_exit
                last_exit=trade['exit_date']
                close_enough(trade['gross_return'],stock[last_exit]['close']/stock[trade['entry_date']]['open']-1,(name,'trade_price'))
                close_enough(trade['net_return'],trade['gross_return']-float(cost),(name,'trade_cost'))
                cash*=1+trade['net_return']
                simulated_trades_verified+=1
            close_enough(cash-1,s['cumulative_price_path_return'],(name,model,cost,'compound'))
            if s['daily_nav'] is not None:
                nav=np.array(s['daily_nav'])
                close_enough(nav[-1],cash,(name,model,'last_nav'))
                peaks=np.maximum.accumulate(np.r_[1.,nav])[1:]
                close_enough((nav/peaks-1).min(),s['maximum_marked_close_drawdown'],(name,model,'drawdown'))

summary={'status':'passed','source_hashes_verified':len(ds['methodology']['source_sha256']),'independently_verified_feature_values':features_verified,'independently_verified_target_returns':targets_verified,'training_folds_temporally_verified':folds_verified,'independent_centered_ridge_predictions':ridge_predictions_verified,'simulated_trade_price_and_cost_checks':simulated_trades_verified,'rolling_score_recalculation':'passed for all 9 pair/window combinations','logistic_gradient_check':r['solver_check'],'notes':'These checks validate calculations and temporal isolation; they do not validate data-vendor correctness, exchange limit fills, causality or future predictive performance.'}
(OUT/'validation.json').write_text(json.dumps(summary,ensure_ascii=False,indent=2))
print(json.dumps(summary,ensure_ascii=False))
