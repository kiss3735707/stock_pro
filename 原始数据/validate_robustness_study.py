"""Independent arithmetic and chronological audit of the new outputs."""
import hashlib
import json
import math
from pathlib import Path

import numpy as np

ROOT = Path(__file__).parent.parent
OUT = ROOT/'稳健性验证数据'
data = json.loads((ROOT/'预测研究数据/forecast_dataset.json').read_text())
result = json.loads((OUT/'binned_results.json').read_text())
predictions = json.loads((OUT/'binned_predictions.json').read_text())
BASE = data['methodology']['base_features']
checks = {'all_passed': False, 'folds_checked': 0, 'row_predictions_checked': 0,
          'independent_training_residual_values_checked': 0, 'independent_score_groups_checked': 0}

def bin_number(x):
    if x < -.02: return 0
    if x < -.005: return 1
    if x < .005: return 2
    if x < .02: return 3
    return 4

for path, sha in result['input_sha256'].items():
    assert hashlib.sha256((ROOT/path).read_bytes()).hexdigest() == sha

for pair, study in result['studies'].items():
    rows = data['datasets'][pair]['rows']
    folds = {r['id']: r for r in study['folds']}
    for fold in folds.values():
        h, first = fold['horizon'], fold['first_pos']
        train = [r for r in rows if r['valid_features'] and r[f'y_{h}'] is not None and int(r['pos'])+h < first]
        assert len(train) == fold['train_n']
        assert max(r[f'exit_date_{h}'] for r in train) == fold['last_label_exit'] < fold['prediction_block_start']
        model = fold['baseline_model']
        counts, sr, sp = [0]*5, [0.]*5, [0.]*5
        for r in train:
            z = [1.]+[(r[c]-model['mean'][j])/model['scale'][j] for j, c in enumerate(BASE)]
            fitted = math.fsum(a*b for a, b in zip(z, model['ridge']))
            linear = math.fsum(a*b for a, b in zip(z, model['logistic']))
            probability = 1/(1+math.exp(-max(-40, min(40, linear))))
            b = bin_number(r['commodity_new'])
            counts[b] += 1
            sr[b] += r[f'y_{h}']-fitted
            sp[b] += int(r[f'y_{h}'] > 0)-probability
            checks['independent_training_residual_values_checked'] += 2
        assert counts == fold['bin_n']
        assert np.allclose(sr, fold['bin_return_residual_sums'], atol=1e-11, rtol=0)
        assert np.allclose(sp, fold['bin_probability_residual_sums'], atol=1e-10, rtol=0)
        assert np.allclose([x/(n+50) for x, n in zip(sr, counts)], fold['return_correction'], atol=1e-12, rtol=0)
        assert np.allclose([x/(n+50) for x, n in zip(sp, counts)], fold['probability_correction'], atol=1e-12, rtol=0)
        checks['folds_checked'] += 1
    for r in predictions[pair]:
        fold = folds[r['fold_id']]
        b = bin_number(r['commodity_new'])
        assert b == r['commodity_bin']
        assert math.isclose(r['return_augmented'], r['return_controls']+fold['return_correction'][b], abs_tol=1e-12)
        pp = max(1e-6, min(1-1e-6, r['probability_controls']+fold['probability_correction'][b]))
        assert math.isclose(pp, r['probability_augmented'], abs_tol=1e-12)
        checks['row_predictions_checked'] += 1
    for h in [1, 2, 3]:
        use = [r for r in predictions[pair] if r['horizon'] == h and r['actual'] is not None]
        for year in [None]+list(study['yearly_metrics'][str(h)]):
            g = use if year is None else [r for r in use if r['date'].startswith(year)]
            score = study['rolling_metrics'][str(h)] if year is None else study['yearly_metrics'][str(h)][year]
            assert score['n'] == len(g)
            errors = {}
            for m in ['controls', 'augmented']:
                errors[m] = math.fsum((r['actual']-r[f'return_{m}'])**2 for r in g)/len(g)
                brier = math.fsum((int(r['actual'] > 0)-r[f'probability_{m}'])**2 for r in g)/len(g)
                assert math.isclose(errors[m], score[m]['mse'], abs_tol=1e-14)
                assert math.isclose(brier, score[m]['brier'], abs_tol=1e-14)
            assert math.isclose(1-errors['augmented']/errors['controls'], score['incremental']['r2_relative_controls'], abs_tol=1e-12)
            checks['independent_score_groups_checked'] += 1
    for offset in range(3):
        g = [r for r in predictions[pair] if r['horizon'] == 2 and r['actual'] is not None and r['pos']%3 == offset]
        assert all(b['pos'] > a['pos']+2 for a, b in zip(g, g[1:]))
        assert len(g) == study['nonoverlap_primary_h2']['new_bins'][str(offset)]['n']

source_audit = json.loads((OUT/'second_source_audit.json').read_text())
for name, sha in source_audit['source_sha256'].items():
    assert hashlib.sha256((OUT/'来源'/name).read_bytes()).hexdigest() == sha
checks['second_source_hashes_checked'] = len(source_audit['source_sha256'])

sensitivity = json.loads((OUT/'equity_source_sensitivity.json').read_text())
alt_predictions = json.loads((OUT/'equity_source_sensitivity_predictions.json').read_text())
old_predictions = json.loads((ROOT/'预测研究数据/rolling_predictions.json').read_text())
checks['alternative_source_score_groups_checked'] = 0
for pair, study in sensitivity['studies'].items():
    old_dates = {r['date'] for r in old_predictions[pair] if r['horizon'] == 2 and r['actual'] is not None}
    for fold in study['folds']:
        assert fold['last_label_exit'] < fold['start']
    for model, metrics in study['metrics'].items():
        rows = [r for r in alt_predictions[pair][model] if r['actual'] is not None]
        for population, group in [('all_valid_dates', rows), ('original_scoring_dates', [r for r in rows if r['date'] in old_dates])]:
            s = metrics[population]
            assert s['n'] == len(group)
            if population == 'original_scoring_dates':
                assert {r['date'] for r in group} == old_dates
            errors = {}
            for name in ['controls', 'augmented']:
                errors[name] = math.fsum((r['actual']-r[f'return_{name}'])**2 for r in group)/len(group)
                assert math.isclose(errors[name], s[name]['mse'], abs_tol=1e-14)
            assert math.isclose(1-errors['augmented']/errors['controls'], s['incremental']['r2_relative_controls'], abs_tol=1e-12)
            checks['alternative_source_score_groups_checked'] += 1

checks['all_passed'] = True
(OUT/'robustness_validation.json').write_text(json.dumps(checks, ensure_ascii=False, indent=2))
print(json.dumps(checks, ensure_ascii=False))
