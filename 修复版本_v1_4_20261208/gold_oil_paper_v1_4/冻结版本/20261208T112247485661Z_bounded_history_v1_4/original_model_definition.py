import json
from pathlib import Path

import numpy as np
import pandas as pd

ROOT=Path(__file__).parent.parent
OUT=ROOT/'预测研究数据'
data=json.loads((OUT/'forecast_dataset.json').read_text())
BASE=data['methodology']['base_features']
EXTRA=data['methodology']['added_features']
CAL=data['methodology']['calendar']
FIRST=504
REFIT=21
SEED=20261130


def standardize(x):
    mean=x.mean(axis=0)
    scale=x.std(axis=0,ddof=0)
    scale=np.where(scale>1e-12,scale,1.)
    return mean,scale


def design(x,mean,scale):
    return np.column_stack([np.ones(len(x)),(x-mean)/scale])


def sigmoid(z):
    return 1./(1.+np.exp(-np.clip(z,-40,40)))


def fit_models(x,y):
    mean,scale=standardize(x)
    z=design(x,mean,scale)
    pen=np.eye(z.shape[1])
    pen[0,0]=0.
    ridge=np.linalg.solve(z.T@z+10.*pen,z.T@y)
    direction=(y>0).astype(float)
    frequency=np.clip(direction.mean(),1e-6,1-1e-6)
    beta=np.zeros(z.shape[1])
    beta[0]=np.log(frequency/(1-frequency))
    def objective(b):
        v=z@b
        return float(np.sum(np.logaddexp(0.,v)-direction*v)+.5*b@pen@b)
    iterations=0
    for iterations in range(1000):
        p=sigmoid(z@beta)
        grad=z.T@(p-direction)+pen@beta
        if np.max(np.abs(grad))<1e-6:
            break
        weights=p*(1-p)
        hess=z.T@(z*weights[:,None])+pen
        step=np.linalg.solve(hess,grad)
        loss=objective(beta)
        scale_step=1.
        for _ in range(40):
            candidate=beta-scale_step*step
            if objective(candidate)<=loss-1e-4*scale_step*(grad@step):
                beta=candidate
                break
            scale_step*=.5
        else:
            if np.max(np.abs(grad))<1e-4:
                break
            raise RuntimeError('Logistic line search failed')
    grad=z.T@(sigmoid(z@beta)-direction)+pen@beta
    if np.max(np.abs(grad))>1e-4:
        raise RuntimeError('Logistic solver did not converge')
    return {'mean':mean,'scale':scale,'ridge':ridge,'logistic':beta,'iterations':iterations+1,'max_gradient':float(np.max(np.abs(grad))),'train_mean':float(y.mean()),'train_positive_rate':float(frequency)}


def predict(model,x):
    z=design(x,model['mean'],model['scale'])
    return z@model['ridge'],sigmoid(z@model['logistic'])


def loss_rows(y,p):
    p=np.clip(p,1e-10,1-1e-10)
    return -(y*np.log(p)+(1-y)*np.log(1-p))


def auc(y,p):
    pos=int(y.sum())
    neg=len(y)-pos
    if not pos or not neg:return None
    ranks=pd.Series(p).rank(method='average').to_numpy()
    return float((ranks[y==1].sum()-pos*(pos+1)/2)/(pos*neg))


def bootstrap_comparison(y,rb,ra,pb,pa,seed):
    n=len(y)
    block=min(20,n)
    rng=np.random.default_rng(seed)
    starts=rng.integers(0,n-block+1,size=(2000,int(np.ceil(n/block))))
    indices=(starts[:,:,None]+np.arange(block)[None,None,:]).reshape(2000,-1)[:,:n]
    eb=(y-rb)**2
    ea=(y-ra)**2
    r2=1.-ea[indices].mean(axis=1)/eb[indices].mean(axis=1)
    dy=(y>0).astype(float)
    logdiff=loss_rows(dy,pb)-loss_rows(dy,pa)
    ll=logdiff[indices].mean(axis=1)
    brier=(dy-pb)**2-(dy-pa)**2
    bd=brier[indices].mean(axis=1)
    return {'method':'moving block bootstrap; 20 observations; 2000 resamples; unadjusted approximate intervals','r2_relative_controls_95_interval':np.quantile(r2,[.025,.975]).tolist(),'log_loss_improvement_95_interval':np.quantile(ll,[.025,.975]).tolist(),'brier_improvement_95_interval':np.quantile(bd,[.025,.975]).tolist()}


def score(rows,intervals=False,seed=SEED):
    f=pd.DataFrame(rows)
    f=f[f['actual'].notna()]
    if f.empty:return {'n':0}
    y=f.actual.to_numpy(dtype=float)
    dy=(y>0).astype(float)
    summary={'n':len(f),'first_prediction':f.date.iloc[0],'last_prediction':f.date.iloc[-1],'actual_mean_return':float(y.mean()),'actual_positive_rate':float(dy.mean())}
    for name in ['constant','controls','augmented']:
        rp=f['return_'+name].to_numpy(dtype=float)
        pp=f['probability_'+name].to_numpy(dtype=float)
        summary[name]={'mse':float(np.mean((y-rp)**2)),'mae':float(np.mean(np.abs(y-rp))),'brier':float(np.mean((dy-pp)**2)),'log_loss':float(loss_rows(dy,pp).mean()),'direction_accuracy':float(np.mean((pp>.5)==dy)),'auc':auc(dy,pp),'mean_return_forecast':float(rp.mean())}
    base=summary['controls']
    aug=summary['augmented']
    constant=summary['constant']
    summary['incremental']={'r2_relative_controls':float(1-aug['mse']/base['mse']),'r2_relative_historical_mean':float(1-aug['mse']/constant['mse']),'controls_r2_relative_historical_mean':float(1-base['mse']/constant['mse']),'brier_improvement':base['brier']-aug['brier'],'log_loss_improvement':base['log_loss']-aug['log_loss'],'direction_accuracy_improvement':aug['direction_accuracy']-base['direction_accuracy']}
    if intervals:
        summary['uncertainty']=bootstrap_comparison(y,f.return_controls.to_numpy(),f.return_augmented.to_numpy(),f.probability_controls.to_numpy(),f.probability_augmented.to_numpy(),seed)
    return summary


def describe(f,h):
    use=f[f.valid_features.astype(bool)&f[f'y_{h}'].notna()].copy()
    if use.empty:return {'n':0}
    y=use[f'y_{h}'].to_numpy(dtype=float)
    return {'n':len(use),'mean':float(y.mean()),'median':float(np.median(y)),'positive_rate':float((y>0).mean()),'corr_new_commodity':float(use['commodity_new'].corr(use[f'y_{h}'])),'corr_opening_gap':float(use['commodity_new'].corr(use['opening_gap'])),'corr_close_to_close':float(use['commodity_new'].corr(use['reaction_close_to_close'])),'mean_opening_gap':float(use.opening_gap.mean())}


def bins(f,h):
    result=[]
    edges=[-np.inf,-.02,-.005,.005,.02,np.inf]
    names=['<-2%','[-2%,-0.5%)','[-0.5%,+0.5%)','[+0.5%,+2%)','>=+2%']
    for i,name in enumerate(names):
        subset=f[(f.commodity_new>=edges[i])&(f.commodity_new<edges[i+1])]
        item=describe(subset,h)
        item['bin']=name
        result.append(item)
    return result


def simulate(predictions,frame,model,cost):
    # Fixed T0+2 holding period, no leverage and no overlapping positions.
    dates=CAL[FIRST:]
    lookup={r['date']:r for r in predictions if r['horizon']==2}
    price=frame.set_index('date')['entry_close'].to_dict()
    nav=np.ones(len(dates),dtype=float)
    cash=1.
    trades=[]
    blocked=[]
    i=0
    while i<len(dates):
        date=dates[i]
        nav[i]=cash
        row=lookup.get(date)
        if row is None or row['return_'+model]<=.002:
            i+=1
            continue
        pos=FIRST+i
        planned=pos+2
        if planned>=len(CAL):
            i+=1
            continue
        actual=planned
        while actual<len(CAL) and (price.get(CAL[actual]) is None or pd.isna(price.get(CAL[actual]))):
            actual+=1
        if actual>=len(CAL):
            blocked.append({'entry_date':date,'reason':'no_available_exit_close_before_cutoff'})
            # Do not recycle cash after an unpriceable position.
            nav[i:]=cash
            break
        entry=float(row['entry_open'])
        last_mark=entry
        for j in range(pos,actual+1):
            v=price.get(CAL[j])
            if v is not None and pd.notna(v):last_mark=float(v)
            nav[j-FIRST]=cash*last_mark/entry
        gross=float(price[CAL[actual]]/entry-1)
        net=gross-cost
        cash*=1+net
        nav[actual-FIRST]=cash
        trades.append({'entry_date':date,'planned_exit_date':CAL[planned],'exit_date':CAL[actual],'forecast':row['return_'+model],'gross_return':gross,'net_return':net,'delayed_exit':actual>planned})
        i=actual-FIRST+1
    peak=np.maximum.accumulate(np.r_[1.,nav])[1:]
    drawdowns=nav/peak-1
    return {'model':model,'cost_round_trip_assumption':cost,'entry_hurdle_fixed':.002,'horizon':2,'n_trades':len(trades),'first_date':dates[0],'last_date':dates[-1],'cumulative_price_path_return':float(cash-1),'maximum_marked_close_drawdown':float(drawdowns.min()),'mean_net_trade_return':float(np.mean([x['net_return'] for x in trades])) if trades else None,'profitable_trade_rate':float(np.mean([x['net_return']>0 for x in trades])) if trades else None,'delayed_exit_count':sum(x['delayed_exit'] for x in trades),'blocked_positions':blocked,'trades':trades,'daily_nav':nav.tolist() if cost==.002 else None,'note':'Unaudited mechanical price-path illustration, not executable strategy performance; fractional position sizing, no limit-order/liquidity audit; costs deducted at exit.'}


result={'fixed_methodology':data['methodology'],'evaluation_notes':['All five historical years have been seen in earlier exploratory summaries: this is retrospective walk-forward evaluation, not pristine unseen validation.','No standardization, label or feature fitting uses future test rows.','Monthly refits use only labels whose exit date is strictly before the first prediction date in the block.','Economic examples are unaudited price paths, not realized returns.','No claim is made about all A-shares or nonlinear/news-based models.'],'studies':{}}
all_predictions={}
max_solver_gradient=0.
fits=0
for study_i,(name,obj) in enumerate(data['datasets'].items()):
    f=pd.DataFrame(obj['rows'])
    for c in BASE+EXTRA+['entry_open','entry_close','commodity_new','opening_gap']+[f'y_{h}' for h in [0,1,2,3]]:
        f[c]=pd.to_numeric(f[c],errors='coerce')
    f['pos']=f.pos.astype(int)
    predictions=[]
    folds=[]
    for h in [1,2,3]:
        for first in range(FIRST,len(CAL),REFIT):
            test_start=CAL[first]
            train=f[f.valid_features.astype(bool)&f[f'y_{h}'].notna()&(f.pos+h<first)]
            test=f[f.valid_features.astype(bool)&(f.pos>=first)&(f.pos<first+REFIT)]
            if test.empty:continue
            if len(train)<252:raise RuntimeError('Insufficient fixed training history')
            assert max(train[f'exit_date_{h}'])<test_start
            y=train[f'y_{h}'].to_numpy(dtype=float)
            b=fit_models(train[BASE].to_numpy(dtype=float),y)
            a=fit_models(train[BASE+EXTRA].to_numpy(dtype=float),y)
            fits+=2
            max_solver_gradient=max(max_solver_gradient,b['max_gradient'],a['max_gradient'])
            rb,pb=predict(b,test[BASE].to_numpy(dtype=float))
            ra,pa=predict(a,test[BASE+EXTRA].to_numpy(dtype=float))
            folds.append({'horizon':h,'prediction_block_start':test_start,'prediction_block_end':CAL[min(first+REFIT-1,len(CAL)-1)],'train_n':len(train),'train_first_entry':train.date.iloc[0],'train_last_entry':train.date.iloc[-1],'train_last_label_exit':max(train[f'exit_date_{h}']),'controls_gradient':b['max_gradient'],'augmented_gradient':a['max_gradient'],'controls_standardized_return_coefficients':b['ridge'].tolist(),'augmented_standardized_return_coefficients':a['ridge'].tolist()})
            for k,(_,row) in enumerate(test.iterrows()):
                predictions.append({'date':row.date,'pos':int(row.pos),'horizon':h,'exit_date':row[f'exit_date_{h}'],'actual':float(row[f'y_{h}']) if pd.notna(row[f'y_{h}']) else None,'entry_open':float(row.entry_open),'commodity_new':float(row.commodity_new),'return_constant':b['train_mean'],'probability_constant':b['train_positive_rate'],'return_controls':float(rb[k]),'probability_controls':float(pb[k]),'return_augmented':float(ra[k]),'probability_augmented':float(pa[k]),'model_training_label_cutoff':max(train[f'exit_date_{h}'])})
    predictions.sort(key=lambda r:(r['date'],r['horizon']))
    metrics={}
    by_year={}
    for h in [1,2,3]:
        rows=[r for r in predictions if r['horizon']==h]
        metrics[str(h)]=score(rows,True,SEED+10*study_i+h)
        by_year[str(h)]={year:score([r for r in rows if r['date'].startswith(year)]) for year in sorted(set(r['date'][:4] for r in rows))}
    simulations={}
    for model in ['controls','augmented']:
        simulations[model]={str(c):simulate(predictions,f,model,c) for c in [.001,.002,.003]}
    descriptive={str(h):describe(f,h) for h in [0,1,2,3]}
    test_frame=f[f.pos>=FIRST]
    result['studies'][name]={'stock':obj['stock'],'commodity':obj['commodity'],'coverage':data['audit'][name],'descriptive_all_valid_days':descriptive,'commodity_return_bins_primary_h2':{'all_valid':bins(f,2),'rolling_prediction_period':bins(test_frame,2)},'rolling_metrics':metrics,'yearly_rolling_metrics':by_year,'folds':folds,'mechanical_price_path_illustrations':simulations}
    all_predictions[name]=predictions
    print(json.dumps({'study':name,'primary_h2':metrics['2'],'completed_model_fits':fits},ensure_ascii=False),flush=True)

result['solver_check']={'model_fits':fits,'maximum_logistic_gradient':max_solver_gradient,'label_cutoffs_verified':True}
(OUT/'forecast_results.json').write_text(json.dumps(result,ensure_ascii=False,indent=2,allow_nan=False))
(OUT/'rolling_predictions.json').write_text(json.dumps(all_predictions,ensure_ascii=False,indent=2,allow_nan=False))
print(json.dumps({'saved':str(OUT/'forecast_results.json'),'solver':result['solver_check']},ensure_ascii=False),flush=True)
