"""Offline investigation only. No collection, training, publication or trading."""
import copy
import datetime as dt
import hashlib
import json
from pathlib import Path
import sys
from unittest.mock import patch
from zoneinfo import ZoneInfo

HERE = Path(__file__).resolve().parent
APP = HERE.parents[1] / '修复版本_v1_2_20261205/gold_oil_paper_v1_2'
sys.path.insert(0, str(APP))
import paper


def read(path):
    return json.loads(path.read_text())


def diagnostic_exclude_tail(payload, **kwargs):
    """Test a hypothesis on an in-memory copy, never a production parser change."""
    if kwargs.get('commodity'):
        payload = copy.deepcopy(payload)
        obj = payload['chart']['result'][0]
        stamps = obj['timestamp']
        observed = kwargs['observed']
        stamp = dt.datetime.fromtimestamp(stamps[-1], ZoneInfo('America/New_York'))
        assert stamp.time() not in (dt.time(0), dt.time(9, 30))
        assert stamp.date() == observed.astimezone(paper.NY).date()
        assert stamps[-1] == obj['meta']['regularMarketTime']
        assert stamps[-1] <= observed.timestamp()
        assert all(stamp.date() != dt.datetime.fromtimestamp(t, paper.NY).date() for t in stamps[:-1])
        stamps.pop()
        for quote in obj['indicators']['quote']:
            for values in quote.values():
                values.pop()
        for adj in obj['indicators'].get('adjclose', []):
            adj['adjclose'].pop()
    return ORIGINAL_PARSER(payload, **kwargs)


ORIGINAL_PARSER = paper.yahoo_frame


def main():
    evidence = HERE / 'evidence'
    checks = read(evidence / 'SHA256SUMS.json')
    for name, expected in checks.items():
        assert hashlib.sha256((evidence / name).read_bytes()).hexdigest() == expected
    run = evidence / 'run'
    sources = read(run / 'sources.json')
    record = read(run / 'record.json')
    protocol = read(APP / 'protocol.json')
    bundle = read(APP / 'active_version.json')['bundle']
    models = read(APP / bundle / 'models.json')
    report = {
        'purpose': 'offline_root_cause_investigation_only',
        'target_date': record['target_date'],
        'saved_raw_hashes_verified': 8,
        'network_requests': 0,
        'formal_publication': False,
        'production_files_changed': False,
        'original_parser_results': {},
        'tail_exclusion_hypothesis': {},
        'diagnostic_pair_horizon_rows': 0,
        'warning': 'Not a formal forecast. An in-memory exclusion tests the cause; no frozen production contract is changed.',
    }
    for pair in protocol['pairs']:
        try:
            paper.features_for(pair, record['target_date'], sources, run, protocol)
        except Exception as exc:
            report['original_parser_results'][pair] = {'error': str(exc), 'type': type(exc).__name__}
        try:
            with patch.object(paper, 'yahoo_frame', diagnostic_exclude_tail):
                features, detail = paper.features_for(pair, record['target_date'], sources, run, protocol)
            outputs = [paper.forecast(models[f'{pair}/h{h}/{model}'], features)
                       for h in protocol['horizons'] for model in ('controls', 'augmented')]
            assert len(outputs) == 6
            report['tail_exclusion_hypothesis'][pair] = {
                'all_other_feature_checks_passed': True,
                'stock_history_session_count': len(detail['stock_history_dates']),
                'previous_stock_session': detail['previous_stock_session'],
                'commodity': detail['commodity'],
                'all_model_outputs_finite_and_probabilities_valid': all(
                    paper.math.isfinite(p['gross_return_prediction']) and 0 <= p['positive_return_probability'] <= 1
                    for p in outputs),
                'note': 'Diagnostic values are deliberately not presented as a retroactive trading signal.',
            }
            report['diagnostic_pair_horizon_rows'] += len(protocol['horizons'])
        except Exception as exc:
            report['tail_exclusion_hypothesis'][pair] = {'error': str(exc), 'type': type(exc).__name__}
    (HERE / 'offline_replay_results.json').write_text(json.dumps(report, ensure_ascii=False, indent=2) + '\n')
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
