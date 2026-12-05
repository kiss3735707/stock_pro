"""Frozen-signal trading audit: cash paths and all calendar phases."""
import hashlib
import json
from collections import Counter

import numpy as np

from audit_trade_inputs import ROOT, OUT, CAL, POS, PREDS, RESULTS, yahoo, tencent, dump
from audit_corporate_actions import verified_dividends
from cash_trade_engine import simulate, unit_slot, THRESHOLD

REPS = 2000
SEED = 20261201
BLOCK = 5
MODELS = ['controls','augmented']

def compact(result):
    out = {k:v for k,v in result.items() if k not in ['trades','daily','blocked']}
    out['total_costs'] = dict.fromkeys(['commission','transfer','stamp','slippage','dividend_tax'],0.)
    for trade in result['trades']:
        for side in ['costs','sell_costs']:
            for key,value in trade[side].items(): out['total_costs'][key] += value
        out['total_costs']['dividend_tax'] += trade['dividend_tax']
    out['gross_dividends'] = sum(t['gross_dividends'] for t in result['trades'])
    out['maximum_holding_calendar_days'] = max(((np.datetime64(t['exit_date'])-np.datetime64(t['entry_date'])).astype(int).item() for t in result['trades']), default=0)
    return out

def block_ci(values):
    x = np.array(values,dtype=float)
    if len(x) == 0: return None
    rng = np.random.default_rng(SEED)
    starts = rng.integers(0,len(x),size=(REPS,(len(x)+BLOCK-1)//BLOCK))
    indices = (starts[:,:,None]+np.arange(BLOCK)) % len(x)
    means = x[indices.reshape(REPS,-1)[:,:len(x)]].mean(axis=1)
    return {'mean_per_slot':float(x.mean()),'percentile95':np.quantile(means,[.025,.975]).tolist(),
            'block_slots':BLOCK,'replicates':REPS,'seed':SEED,
            'interpretation':'retrospective paired mean diagnostic; no multiple-comparison adjustment'}

def random_same_count(rows, model):
    rng = np.random.default_rng(SEED)
    totals = np.zeros(REPS)
    chosen_by_year = {}
    for year in sorted(set(r['date'][:4] for r in rows)):
        group = [r for r in rows if r['date'].startswith(year)]
        returns = np.array([r['unit_return'] for r in group])
        n = sum(r[model] for r in group)
        chosen_by_year[year] = {'available':len(group),'selected':n}
        for rep in range(REPS):
            if n: totals[rep] += returns[rng.choice(len(group),n,replace=False)].sum()
    observed = sum(r['unit_return'] for r in rows if r[model])
    return {'observed_sum_of_equal_capital_unit_returns':observed,
            'random_median':float(np.median(totals)),
            'random_percentile95':np.quantile(totals,[.025,.975]).tolist(),
            'fraction_random_ge_observed':float((1+np.sum(totals>=observed))/(REPS+1)),
            'selected_counts_by_year':chosen_by_year,'seed':SEED,'replicates':REPS,
            'interpretation':'year-stratified same-count unit-slot diagnostic, not a self-financing portfolio or confirmatory p value'}

def selection_diagnostic(prices, div, predictions, h, phase):
    rows = []
    for pred in predictions:
        i = POS[pred['date']]
        if pred['horizon'] != h or i+h >= len(CAL) or (i-504)%(h+1) != phase: continue
        slot = unit_slot(prices,div,pred['date'],h)
        assert not slot.get('unresolved_position')
        controls,augmented = [bool(pred['return_'+m] > THRESHOLD) for m in MODELS]
        unit = slot['unit_account_return'] if slot['valid'] else 0.
        rows.append(dict(date=pred['date'],controls=controls,augmented=augmented,
                         group=('both_buy' if controls and augmented else 'controls_only' if controls else 'augmented_only' if augmented else 'neither_buy'),
                         unit_return=unit,delta=(int(augmented)-int(controls))*unit,
                         execution=slot))
    groups = {}
    for key in ['both_buy','controls_only','augmented_only','neither_buy']:
        g = [r for r in rows if r['group'] == key]
        groups[key] = {'count':len(g),'sum_unit_returns':sum(r['unit_return'] for r in g),
                       'mean_unit_return':float(np.mean([r['unit_return'] for r in g])) if g else None,
                       'incremental_sum_unit_return':sum(r['delta'] for r in g)}
    annual = {}
    for year in sorted(set(r['date'][:4] for r in rows)):
        g = [r for r in rows if r['date'].startswith(year)]
        annual[year] = {'slots':len(g),'mean_paired_delta':float(np.mean([r['delta'] for r in g])),
                        'sum_paired_delta':sum(r['delta'] for r in g)}
    return {'horizon':h,'phase':phase,'slots':len(rows), 'groups':groups,
            'bootstrap':block_ci([r['delta'] for r in rows]),'annual':annual,
            'entry_or_exit_unfilled_count':sum(not r['execution']['valid'] for r in rows),
            'random_same_count':{m:random_same_count(rows,m) for m in MODELS},'rows':rows}

def run():
    all_summaries, ledgers, fixed, selection, other_horizons, concentration = {},{},{},{},{},{}
    for pair,study in RESULTS['studies'].items():
        symbol = study['stock']
        yp,div,_ = yahoo(symbol)
        div = verified_dividends(symbol,div)
        sources = {'yahoo':yp,'tencent':tencent(symbol)}
        all_summaries[pair], ledgers[pair], fixed[pair], selection[pair], other_horizons[pair], concentration[pair] = {},{},{},{},{},{}
        for source,prices in sources.items():
            scenarios = {}
            for barrier in ['daily_price','conservative']:
                for slip in [0.,.0005,.001]:
                    key = f'{barrier}_slip{int(slip*10000)}bp'
                    scenarios[key] = {m:compact(simulate(prices,div,PREDS[pair],m,slip=slip,barrier=barrier)) for m in MODELS}
            scenarios['opening_price_hindsight_5bp'] = {m:compact(simulate(prices,div,PREDS[pair],m,sizing='opening_price_hindsight')) for m in MODELS}
            all_summaries[pair][source] = scenarios
            main = {m:simulate(prices,div,PREDS[pair],m) for m in MODELS}
            ledgers[pair][source] = main
            fixed[pair][source] = {}
            selection[pair][source] = {}
            for phase in range(3):
                f = {m:simulate(prices,div,PREDS[pair],m,phase=phase) for m in MODELS}
                f['always'] = simulate(prices,div,PREDS[pair],'controls',phase=phase,always=True)
                fixed[pair][source][str(phase)] = {m:compact(r) for m,r in f.items()}
                # Keep full ledgers for every actual self-financing primary-horizon path.
                ledgers[pair][source]['phase'+str(phase)] = f
                selection[pair][source][str(phase)] = selection_diagnostic(prices,div,PREDS[pair],2,phase)
            ledgers[pair][source]['buy_hold'] = simulate(prices,div,PREDS[pair],'controls',buy_hold=True)
            concentration[pair][source] = {}
            for m in MODELS:
                top = main[m]['top5_dates']
                remaining = {t['entry_date'] for t in main[m]['trades'] if t['entry_date'] not in top}
                counterfactual = simulate(prices,div,PREDS[pair],m,allowed_entries=remaining)
                assert set(t['entry_date'] for t in counterfactual['trades']) <= remaining
                concentration[pair][source][m] = {'removed_entry_dates':top,'remaining_original_entry_dates':sorted(remaining),'recalculated_account':compact(counterfactual)}
            other_horizons[pair][source] = {}
            for h in [1,3]:
                other_horizons[pair][source][str(h)] = {
                  'unconstrained_schedule':{m:compact(simulate(prices,div,PREDS[pair],m,horizon=h)) for m in MODELS},
                  'all_fixed_phases':{str(ph):{m:compact(simulate(prices,div,PREDS[pair],m,horizon=h,phase=ph)) for m in MODELS} for ph in range(h+1)}}
        print(json.dumps({'completed':pair,'primary_returns':{s:{m:all_summaries[pair][s]['conservative_slip5bp'][m]['marked_path_return'] for m in MODELS} for s in sources},'fixed_phase_deltas_yahoo':[fixed[pair]['yahoo'][str(p)]['augmented']['marked_path_return']-fixed[pair]['yahoo'][str(p)]['controls']['marked_path_return'] for p in range(3)]},ensure_ascii=False),flush=True)
        dump(OUT/'cash_sensitivity_summary.json',all_summaries)
    dump(OUT/'cash_ledgers.json',ledgers)
    dump(OUT/'fixed_schedule_accounts.json',fixed)
    dump(OUT/'fixed_schedule_selection.json',selection)
    dump(OUT/'horizon_sensitivity.json',other_horizons)
    dump(OUT/'top5_exclusion_counterfactual.json',concentration)
    paths = [ROOT/'交易模拟审计方案_20261201.md',ROOT/'预测研究数据/rolling_predictions.json',ROOT/'预测研究数据/forecast_dataset.json',ROOT/'预测研究数据/forecast_results.json']
    paths += sorted((ROOT/'原始数据').glob('*trade*.py'))+[ROOT/'原始数据/cash_trade_engine.py',ROOT/'原始数据/audit_corporate_actions.py',ROOT/'原始数据/audit_action_factors.py']
    paths += [OUT/'corporate_actions_and_rules.json',OUT/'official_source_excerpts.json',OUT/'adjustment_factor_audit.json']
    paths += [ROOT/'原始数据'/f'{s}.json' for s in ['600988.SS','601857.SS','GC_F','BZ_F','CL_F']]
    paths += sorted((ROOT/'稳健性验证数据/来源').glob('sh*_raw_*.json'))
    dump(OUT/'audit_input_manifest.json',{'as_of':'2026-12-01','sha256':{str(p.relative_to(ROOT)):hashlib.sha256(p.read_bytes()).hexdigest() for p in paths},'seed':SEED,'bootstrap_block_slots':BLOCK,'simulations_are':'retrospective conditional scenarios, not actual execution'})

if __name__ == '__main__': run()
