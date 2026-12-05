"""Read supplied evidence only. No network, signal publication or package edits."""
from pathlib import Path
import ast
import datetime as dt
import hashlib
import importlib.util
import json
import sys
from decimal import Decimal, ROUND_HALF_UP

BASE = Path(__file__).resolve().parent
E = BASE / 'gold_oil_paper_urlencoded_v1_1_deliverables'
PROJECT = BASE.parent / '编码采集新版本_20261203/gold_oil_paper_urlencoded_v1_1'
ARCHIVE = Path('/Users/hd/Downloads/gold_oil_paper_urlencoded_v1_1_deliverables.zip')

def load(p):
    return json.loads(p.read_text())

def sha(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()

def main():
    checks = []
    for line in (E / 'SHA256SUMS.txt').read_text().splitlines():
        digest, name = line.split('  ', 1)
        path = (E / name).resolve()
        assert path.is_relative_to(E.resolve())
        assert sha(path) == digest, name
        checks.append(name)
    actual = {str(p.relative_to(E)) for p in E.rglob('*') if p.is_file() and p.name != 'SHA256SUMS.txt'}
    assert actual == set(checks)
    sources = load(E / 'sources.json')
    record = load(E / 'record.json')
    cloud = load(E / 'cloud_logs_rehearsal_20261203T125128370664Z.json')
    check = load(E / 'cloud_logs_check_20261203T125120822454Z.json')
    assert sha(E / 'sources.json') == record['sources_sha256']
    assert record['predictions'] == cloud['predictions']
    stdout = load(E / 'stdout.json')
    assert {k: v for k, v in stdout.items() if k != 'cloud_log'} == cloud
    for s in sources:
        assert sha(E / 'raw' / s['raw_file']) == s['sha256']
    spec = importlib.util.spec_from_file_location('audit_frozen_paper', PROJECT / 'paper.py')
    paper = importlib.util.module_from_spec(spec); spec.loader.exec_module(paper)
    bundle, manifest, protocol, models = paper.active()
    assert record['bundle_manifest_sha256'] == sha(bundle / 'manifest.json')
    assert record['protocol_sha256'] == sha(bundle / 'protocol.json')
    assert record['bundle'] == str(bundle.relative_to(PROJECT))
    config = PROJECT / 'deployment_config.json'
    assert cloud['config_sha256'] == check['config_sha256'] == sha(config)
    assert load(config)['cloud_preopen_enabled'] is False
    # Source list is byte-verified, and URLs are checked against the delivered code.
    assert [{k: s[k] for k in ['id', 'provider', 'symbol', 'url']} for s in sources] == paper.source_specs()
    values, _ = paper.features_for('gold_chifeng', record['target_date'], sources, E / 'raw', protocol)
    errors = []
    for pred in record['predictions']:
        assert pred['pair'] == 'gold_chifeng'
        assert max(abs(values[k] - pred['features'][k]) for k in values) < 1e-12
        for name, saved in pred['models'].items():
            estimated = paper.forecast(models[f"gold_chifeng/h{pred['horizon']}/{name}"], values)
            errors.extend(abs(estimated[k] - saved[k]) for k in estimated)
    assert max(errors) < 1e-10
    diag_dir = E / 'tencent_diagnostics_20261203T123938182422Z'
    diag = load(diag_dir / 'diagnostic.json')
    stock = next(s for s in sources if s['id'] == 'yahoo_601857.SS')
    yf = paper.yahoo_frame(load(E / 'raw' / stock['raw_file']))
    cal = paper.calendar(protocol); target = record['target_date']; pos = cal.index(target)
    required = cal[pos - 26:pos]
    cent = lambda x: Decimal(str(x)).quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)
    comparisons = []; tf = []
    for probe in diag['probes']:
        assert sha(diag_dir / probe['raw_file']) == probe['raw_sha256']
        bars = paper.tencent_frame(load(diag_dir / probe['raw_file']), 'sh601857')
        assert all(paper.valid_bar(v) for v in bars.values())
        missing = [date for date in required if date not in bars or date not in yf]
        mismatches = [{'date': date, 'field': key, 'candidate': bars[date][key], 'yahoo': yf[date][key]}
                      for date in required if date not in missing
                      for key in ['open', 'close', 'high', 'low'] if cent(bars[date][key]) != cent(yf[date][key])]
        assert not missing and not mismatches
        assert probe['reference_comparison']['required_history_dates'] == required
        comparisons.append({'name': probe['name'], 'daily_bars': len(bars), 'latest_label': max(bars),
                            'days_compared': len(required), 'ohlc_fields_compared': 4 * len(required),
                            'missing': missing, 'mismatches': mismatches,
                            'reference_received_at_utc': stock['received_at_utc']})
        tf.append(bars)
    assert tf[0] == tf[1]
    target_source = next(s for s in sources if s['id'] == 'tencent_sh601857')
    waf = (E / 'raw' / target_source['raw_file']).read_text()
    assert 'https://waf.tencent.com/501page.html' in waf
    assert diag['probes'][0]['url'] == target_source['url']
    tencent = [s for s in sources if s['provider'] == 'tencent']
    latest_start = max(dt.datetime.fromisoformat(s['started_at_utc']) for s in tencent)
    earliest_end = min(dt.datetime.fromisoformat(s['received_at_utc']) for s in tencent)
    overlap = max(0., (earliest_end - latest_start).total_seconds())
    distribution = load(PROJECT / 'package_manifest.json')
    assert len(distribution['files']) - 1 == check['offline_acceptance']['immutable_distribution_files_checked']
    output = {
        'status': 'evidence_integrity_and_offline_recomputation_passed',
        'archive_sha256': sha(ARCHIVE), 'manifest_file_hashes_verified': len(checks),
        'raw_rehearsal_responses_verified': len(sources), 'diagnostic_responses_verified': 2,
        'frozen_bundle_manifest_sha256': sha(bundle / 'manifest.json'),
        'cloud_python': check['offline_acceptance']['python'],
        'cloud_numpy': check['offline_acceptance']['numpy'],
        'cloud_immutable_distribution_count_matches_final_package': True,
        'gold_pair_horizon_rows_recomputed': len(record['predictions']),
        'gold_return_and_probability_max_error': max(errors),
        'successful_diagnostic_comparison_against_2051_yahoo_snapshot': comparisons,
        'both_successful_tencent_payloads_have_identical_parsed_daily_bars': tf[0] == tf[1],
        'failed_response_contains_tencent_waf_javascript_redirect': True,
        'original_host_success_and_failure_urls_exactly_equal': True,
        'three_tencent_requests_overlap_seconds': overlap,
        'failed_response_headers_saved': 'headers' in target_source,
        'failed_response_http_date_saved': 'http_date' in target_source,
        'failed_response_final_url_saved': 'final_url' in target_source,
        'diagnostic_original_yahoo_reference_included': False,
        'diagnostic_reference_limitation': '12:29 Yahoo bytes absent; independently compared to supplied 12:51 Yahoo instead.',
        'causality_conclusion': 'No controlled evidence establishes concurrency, host, encoding, route or cache as the failure cause.',
        'actual_new_network_requests': 0, 'formal_signals_generated_by_audit': 0,
        'trust_limit': 'Hashes and local timestamps establish consistency, not independent third-party timing or unforgeability.',
    }
    (BASE / '证据核查结果.json').write_text(json.dumps(output, ensure_ascii=False, indent=2))
    print(json.dumps(output, ensure_ascii=False, indent=2))

if __name__ == '__main__':
    main()
