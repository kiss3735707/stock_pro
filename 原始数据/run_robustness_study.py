"""Fixed second-round grouping check. Does not rewrite the first study."""
import ast
import hashlib
import json
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).parent.parent
OUT = ROOT / '稳健性验证数据'
OUT.mkdir(exist_ok=True)
DATA_PATH = ROOT / '预测研究数据/forecast_dataset.json'
PRED_PATH = ROOT / '预测研究数据/rolling_predictions.json'
data = json.loads(DATA_PATH.read_text())
old_predictions = json.loads(PRED_PATH.read_text())
BASE = data['methodology']['base_features']
CAL = data['methodology']['calendar']
FIRST, REFIT, SHRINK, SEED = 504, 21, 50, 20261201
EDGES = np.array([-.02, -.005, .005, .02])
NAMES = ['<-2%', '[-2%,-0.5%)', '[-0.5%,+0.5%)', '[+0.5%,+2%)', '>=+2%']

# Reuse only pure functions, without executing or changing first-round results.
tree = ast.parse((ROOT / '原始数据/run_forecast_study.py').read_text())
keep = {'standardize', 'design', 'sigmoid', 'fit_models', 'predict',
        'loss_rows', 'auc', 'bootstrap_comparison', 'score'}
module = ast.Module(body=[n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name in keep], type_ignores=[])
exec(compile(module, 'first_round_pure_functions', 'exec'), globals())

result = {
    'date': '2026-12-01',
    'interpretation': 'Retrospective robustness check; all history previously inspected; no genuine forward validation.',
    'fixed_method': {'initial_training_sessions': FIRST, 'refit_sessions': REFIT,
                     'bin_edges': EDGES.tolist(), 'shrinkage_equivalent_observations': SHRINK,
                     'primary_horizon': 2, 'seed': SEED,
                     'correction': 'sum(training observed minus fitted baseline by bin)/(bin n + 50)',
                     'probability_clipping': [1e-6, 1-1e-6]},
    'input_sha256': {str(p.relative_to(ROOT)): hashlib.sha256(p.read_bytes()).hexdigest()
                     for p in [DATA_PATH, PRED_PATH, ROOT / '稳健性检验方案_20261201_初始快照.md']},
    'studies': {},
}
all_predictions = {}
total_folds = 0
verified_prediction_pairs = 0
for pair_i, (pair, obj) in enumerate(data['datasets'].items()):
    f = pd.DataFrame(obj['rows'])
    for c in BASE + ['commodity_new'] + [f'y_{h}' for h in [1, 2, 3]]:
        f[c] = pd.to_numeric(f[c], errors='coerce')
    f['pos'] = f.pos.astype(int)
    old_map = {(r['date'], r['horizon']): r for r in old_predictions[pair]}
    rows, folds = [], []
    for h in [1, 2, 3]:
        for first in range(FIRST, len(CAL), REFIT):
            train = f[f.valid_features.astype(bool) & f[f'y_{h}'].notna() & (f.pos + h < first)]
            test = f[f.valid_features.astype(bool) & (f.pos >= first) & (f.pos < first + REFIT)]
            if test.empty:
                continue
            assert max(train[f'exit_date_{h}']) < CAL[first]
            y = train[f'y_{h}'].to_numpy(dtype=float)
            model = fit_models(train[BASE].to_numpy(dtype=float), y)
            fitted_r, fitted_p = predict(model, train[BASE].to_numpy(dtype=float))
            rb, pb = predict(model, test[BASE].to_numpy(dtype=float))
            train_bins = np.searchsorted(EDGES, train.commodity_new.to_numpy(dtype=float), side='right')
            counts = np.bincount(train_bins, minlength=5)
            return_sums = np.bincount(train_bins, weights=y-fitted_r, minlength=5)
            probability_sums = np.bincount(train_bins, weights=(y > 0).astype(float)-fitted_p, minlength=5)
            corrections_r = return_sums / (counts+SHRINK)
            corrections_p = probability_sums / (counts+SHRINK)
            fold_id = f'{pair}:{h}:{CAL[first]}'
            folds.append({'id': fold_id, 'horizon': h, 'first_pos': first,
                          'prediction_block_start': CAL[first],
                          'train_n': len(train), 'last_label_exit': max(train[f'exit_date_{h}']),
                          'bin_n': counts.tolist(), 'bin_return_residual_sums': return_sums.tolist(),
                          'bin_probability_residual_sums': probability_sums.tolist(),
                          'return_correction': corrections_r.tolist(),
                          'probability_correction': corrections_p.tolist(),
                          'baseline_model': {k: v.tolist() if isinstance(v, np.ndarray) else v
                                             for k, v in model.items()}})
            for k, (_, r) in enumerate(test.iterrows()):
                original = old_map[(r.date, h)]
                assert np.isclose(rb[k], original['return_controls'], rtol=0, atol=1e-11)
                assert np.isclose(pb[k], original['probability_controls'], rtol=0, atol=1e-10)
                verified_prediction_pairs += 1
                b = int(np.searchsorted(EDGES, float(r.commodity_new), side='right'))
                row = dict(original)
                row.update({'fold_id': fold_id, 'commodity_bin': b,
                            'return_augmented': float(rb[k]+corrections_r[b]),
                            'probability_augmented': float(np.clip(pb[k]+corrections_p[b], 1e-6, 1-1e-6))})
                rows.append(row)
            total_folds += 1
    rows.sort(key=lambda r: (r['date'], r['horizon']))
    metrics, yearly = {}, {}
    for h in [1, 2, 3]:
        use = [r for r in rows if r['horizon'] == h]
        metrics[str(h)] = score(use, True, SEED+pair_i*10+h)
        yearly[str(h)] = {year: score([r for r in use if r['date'].startswith(year)])
                          for year in sorted({r['date'][:4] for r in use})}
    nonoverlap = {}
    for label, candidate in [('original_linear', old_predictions[pair]), ('new_bins', rows)]:
        nonoverlap[label] = {}
        for offset in range(3):
            use = [r for r in candidate if r['horizon'] == 2 and r['actual'] is not None and r['pos'] % 3 == offset]
            assert all(b['pos'] > a['pos']+2 for a, b in zip(use, use[1:]))
            nonoverlap[label][str(offset)] = score(use)
    all_predictions[pair] = rows
    result['studies'][pair] = {'stock': obj['stock'], 'commodity': obj['commodity'],
                             'rolling_metrics': metrics, 'yearly_metrics': yearly,
                             'nonoverlap_primary_h2': nonoverlap, 'folds': folds}
    print(json.dumps({'pair': pair, 'h2': metrics['2']['incremental'],
                      'h2_interval': metrics['2']['uncertainty']['r2_relative_controls_95_interval'],
                      'yearly_h2': {y: v['incremental']['r2_relative_controls']
                                    for y, v in yearly['2'].items()},
                      'nonoverlap': {m: {o: v['incremental']['r2_relative_controls'] for o, v in a.items()}
                                     for m, a in nonoverlap.items()}}, ensure_ascii=False), flush=True)

result['runtime_checks'] = {'matured_label_folds': total_folds,
                            'original_baseline_prediction_pairs_reproduced': verified_prediction_pairs}
(OUT / 'binned_results.json').write_text(json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False))
(OUT / 'binned_predictions.json').write_text(json.dumps(all_predictions, ensure_ascii=False, indent=2, allow_nan=False))

