"""Offline migration acceptance: frozen files, model parity, replay and tests."""
import contextlib
import datetime as dt
import hashlib
import importlib.metadata
import io
import json
import platform
import tempfile
import unittest
from pathlib import Path

import numpy as np
import paper

ROOT = Path(__file__).resolve().parent

def check():
    package = json.loads((ROOT / 'package_manifest.json').read_text())
    # This explicit operational configuration is mutable only at cutover.
    immutable = {name: expected for name, expected in package['files'].items()
                 if name != 'deployment_config.json'}
    for name, expected in immutable.items():
        assert paper.sha(ROOT / name) == expected, 'Package changed: ' + name
    assert platform.python_version_tuple()[:2] == ('3', '12'), 'Python 3.12 is required for this acceptance version'
    assert np.__version__ == '2.3.5', 'Install the pinned NumPy version'
    bundle, manifest, protocol, models = paper.active()
    assert len(models) == 18
    for local, offset in [('2026-12-04T08:50:00', -5), ('2026-06-26T08:50:00', -4)]:
        instant = dt.datetime.fromisoformat(local).replace(tzinfo=paper.SH)
        assert instant.utcoffset() == dt.timedelta(hours=8)
        assert instant.astimezone(paper.NY).utcoffset() == dt.timedelta(hours=offset)
    with tempfile.TemporaryDirectory(prefix='cloud_hardlink_check_', dir=ROOT) as tmp:
        src = Path(tmp) / 'source'; src.write_bytes(b'migration_test_only')
        paper.os.link(src, Path(tmp) / 'link')
        assert src.read_bytes() == (Path(tmp) / 'link').read_bytes()
    data = paper.read(bundle / 'training_dataset.json')
    independent_errors = []
    for key, model in models.items():
        pair, htext, _ = key.split('/')
        rows = paper.train_rows(data['datasets'][pair], protocol['base_features'] + protocol['added_features'],
                                int(htext[1:]), cutoff=protocol['training_label_cutoff'])
        x = np.array([[r[k] for k in model['features']] for r in rows])
        y = np.array([r['y_' + htext[1:]] for r in rows])
        mean = x.mean(0); scale = x.std(0)
        scale = np.where(scale > 1e-12, scale, 1.)
        z = np.column_stack([np.ones(len(x)), (x - mean) / scale])
        penalty = np.column_stack([np.zeros(x.shape[1]), np.eye(x.shape[1])]) * np.sqrt(10.)
        beta = np.linalg.lstsq(np.vstack([z, penalty]), np.r_[y, np.zeros(x.shape[1])], rcond=None)[0]
        error = float(np.max(abs(beta - np.array(model['ridge']))))
        assert error < 1e-10, key
        independent_errors.append(error)
    replay_dir = ROOT / 'historical_rehearsal/20261202T130142123785Z'
    old = paper.read(replay_dir / 'record.json')
    sources = paper.read(replay_dir / 'sources.json')
    assert paper.sha(replay_dir / 'sources.json') == old['sources_sha256']
    feature_error = return_error = probability_error = 0.
    for pred in old['predictions']:
        values, _ = paper.features_for(pred['pair'], old['target_date'], sources, replay_dir, protocol)
        feature_error = max(feature_error, max(abs(values[k] - pred['features'][k]) for k in values))
        for name, saved in pred['models'].items():
            value = paper.forecast(models[f"{pred['pair']}/h{pred['horizon']}/{name}"], values)
            return_error = max(return_error, abs(value['gross_return_prediction'] - saved['gross_return_prediction']))
            probability_error = max(probability_error, abs(value['positive_return_probability'] - saved['positive_return_probability']))
    assert feature_error < 1e-12 and return_error < 1e-10 and probability_error < 1e-10
    import test_paper
    import test_transport
    import test_safety
    import test_cloud
    import test_quote_tail
    import test_bounded_history
    assert protocol['commodity_close_guard_new_york_hour'] == paper.commodity_history.GUARD_HOUR
    stream = io.StringIO()
    suite = unittest.TestSuite([
        unittest.defaultTestLoader.loadTestsFromModule(test_paper),
        unittest.defaultTestLoader.loadTestsFromModule(test_transport),
        unittest.defaultTestLoader.loadTestsFromModule(test_safety),
        unittest.defaultTestLoader.loadTestsFromModule(test_cloud),
        unittest.defaultTestLoader.loadTestsFromModule(test_quote_tail),
        unittest.defaultTestLoader.loadTestsFromModule(test_bounded_history),
    ])
    with contextlib.redirect_stdout(stream), contextlib.redirect_stderr(stream):
        result = unittest.TextTestRunner(stream=stream, verbosity=2).run(suite)
    assert result.wasSuccessful(), stream.getvalue()
    failure_dir = ROOT / 'regression_fixtures/20261204_preopen_failure'
    failure = paper.read(failure_dir / 'record.json')
    failure_sources = paper.read(failure_dir / 'sources.json')
    assert paper.sha(failure_dir / 'sources.json') == failure['sources_sha256']
    for source in failure_sources:
        assert paper.sha(failure_dir / source['raw_file']) == source['sha256']
    failure_diagnostics = {}
    for pair in protocol['pairs']:
        diagnostic = {}
        try:
            paper.features_for(pair, failure['target_date'], failure_sources, failure_dir, protocol, diagnostic)
        except ValueError as exc:
            assert 'invalid commodity close' in str(exc)
            assert len(diagnostic['commodity_daily_parse']['excluded_appended_quotes']) == 1
            failure_diagnostics[pair] = {'outcome': 'blocked_missing_canonical_daily_close',
                                        'error': str(exc), 'diagnostics': diagnostic}
        else:
            raise AssertionError('Historical null-close fixture must not produce forecasts')
    return {
        'status': 'passed', 'checked_at_utc': paper.now().isoformat(),
        'platform': platform.platform(), 'python': platform.python_version(), 'numpy': np.__version__,
        'bundle': str(bundle.relative_to(ROOT)), 'manifest_sha256': paper.sha(bundle / 'manifest.json'),
        'immutable_distribution_files_checked': len(immutable), 'frozen_models_checked': len(models),
        'independent_ridge_max_error': max(independent_errors), 'replay_pair_horizon_rows': len(old['predictions']),
        'replay_max_feature_error': feature_error, 'replay_max_return_error': return_error,
        'replay_max_probability_error': probability_error, 'boundary_tests_passed': result.testsRun,
        'dec4_failure_replay': failure_diagnostics,
        'network_requests': 0, 'new_formal_records': 0,
        'scope': 'offline only; target-cloud network, scheduling and receipt times are not certified',
    }

if __name__ == '__main__':
    print(json.dumps(check(), ensure_ascii=False, indent=2))
