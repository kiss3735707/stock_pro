"""Offline audit of supplied evidence. No attached code execution or network."""
from pathlib import Path
import ast
import datetime as dt
import email.utils
import hashlib
import json

BASE = Path(__file__).resolve().parent
ROOT = BASE / 'yahoo_403_path_diag'
RUN = ROOT / '20261203T141205980874Z'
OLD = BASE.parent / '云端证据核查_20261203/gold_oil_paper_urlencoded_v1_1_deliverables'
RECENT = BASE.parent / '第三次完整演练核查_20261203/gold_oil_paper_urlencoded_v1_1_rehearsal3_deliverables'
ARCHIVE = Path('/Users/hd/Downloads/yahoo_403_path_diag_deliverables.zip')
load = lambda p: json.loads(p.read_text())
sha = lambda p: hashlib.sha256(p.read_bytes()).hexdigest()


def main():
    checked = []
    for line in (RUN / 'SHA256SUMS.txt').read_text().splitlines():
        expected, name = line.split('  ', 1)
        p = (ROOT / name).resolve()
        assert p.is_relative_to(ROOT.resolve()) and sha(p) == expected
        assert name not in checked
        checked.append(name)
    assert set(checked) == {str(p.relative_to(ROOT)) for p in ROOT.rglob('*') if p.is_file() and p.name != 'SHA256SUMS.txt'}
    assert (RUN / 'diagnostic.json').read_bytes() == Path('/Users/hd/Downloads/diagnostic.json').read_bytes()
    d = load(RUN / 'diagnostic.json'); p = d['probe']; env = load(RUN / 'environment_readonly.json')
    assert d['probe_count'] == 1 and p['status'] == 403 and d['formal_records_created'] == 0
    assert p['follow_redirects'] is False and p['retries'] == 0
    assert p['headers_sent'] == {'User-Agent': 'Mozilla/5.0'} and p['timeout_seconds'] == 20
    assert p['url_as_sent'] == p['final_url']
    headers = load(RUN / p['headers_file'])
    assert headers == p['response_headers_redacted']
    lower = {k.lower(): v for k, v in headers.items()}
    assert 'location' not in lower and 'via' not in lower
    assert lower['server'] == 'ATS' and lower['content-type'] == 'text/html'
    raw = RUN / p['raw_file']
    assert sha(raw) == p['raw_sha256'] and raw.stat().st_size == p['raw_bytes'] == int(lower['content-length']) == 3369
    assert 'no longer be accessible from mainland China' in raw.read_text()
    start, end = [dt.datetime.fromisoformat(p[k]) for k in ['started_at_utc', 'received_at_utc']]
    assert abs((end-start).total_seconds() - p['elapsed_seconds']) < 1e-6
    skew = abs((end - email.utils.parsedate_to_datetime(lower['date'])).total_seconds())
    old = load(OLD / 'cloud_logs_rehearsal_20261203T125128370664Z.json')
    recent = load(RECENT / 'cloud_logs_rehearsal_20261203T140043399222Z.json')
    for key in ['deployment_id', 'config_sha256', 'platform']:
        assert old[key] == recent[key] == env['historical_comparison_from_existing_logs']['comparable_fields_identical'][key]
    for key in ['python', 'numpy']:
        assert old['offline_acceptance'][key] == recent['offline_acceptance'][key] == env['historical_comparison_from_existing_logs']['comparable_fields_identical'][key]
    old_gc = next(s for s in old['sources'] if s['id'] == 'yahoo_GC_F')
    recent_gc = next(s for s in recent['sources'] if s['id'] == 'yahoo_GC_F')
    assert old_gc['url'] == recent_gc['url'] == p['url_as_sent']
    assert old_gc['http_status'] == 200 and recent_gc['http_status'] == 403
    assert sha(OLD / 'raw' / old_gc['raw_file']) == old_gc['sha256']
    old_obj = load(OLD / 'raw' / old_gc['raw_file'])
    assert old_obj['chart']['result'][0]['meta']['symbol'] == 'GC=F'
    assert env['historical_comparison_from_existing_logs']['yahoo_GC_F_20_51']['sha256'] == old_gc['sha256']
    recent_yahoo = [s for s in recent['sources'] if s['provider'] == 'yahoo']
    assert len(recent_yahoo) == 5
    for s in recent_yahoo:
        assert sha(RECENT / 'raw' / s['raw_file']) == s['sha256'] == sha(raw)
        assert (RECENT / 'raw' / s['raw_file']).read_bytes() == raw.read_bytes()
    assert env['proxy_check']['http_proxy_https_proxy_all_proxy_no_proxy_set'] is False
    assert env['proxy_check']['urllib_request_getproxies'] == env['proxy_check']['urllib_request_getproxies_environment'] == {}
    # Inspect syntax and structure only; never import/execute the attached diagnostic.
    script = ROOT / 'yahoo_gc_f_once.py'
    tree = ast.parse(script.read_text())
    main_node = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == 'main')
    opens = [n for n in ast.walk(main_node) if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and isinstance(n.func.value, ast.Name) and n.func.value.id == 'opener' and n.func.attr == 'open']
    assert len(opens) == 1
    assert not any(isinstance(n, (ast.For, ast.While, ast.AsyncFor)) for n in ast.walk(main_node))
    handler = next(n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == 'NoRedirect')
    assert any(isinstance(n, ast.Return) and isinstance(n.value, ast.Constant) and n.value.value is None for n in ast.walk(handler))
    assert isinstance(main_node.body[-1], ast.Return) and main_node.body[-1].value.value == 0
    result = {
        'status': 'evidence_integrity_passed_yahoo_403_reproduced',
        'archive_sha256': sha(ARCHIVE), 'listed_files_verified': len(checked),
        'standalone_diagnostic_identical_to_zip': True,
        'probe_started_at_beijing': p['started_at_beijing'], 'probe_received_at_beijing': p['received_at_beijing'],
        'recorded_top_level_requests': 1, 'status_code': 403, 'body_bytes': 3369,
        'body_identical_to_all_five_prior_2200_failures': True,
        'original_url_preserved': True, 'redirect_handler_disallows_following': True,
        'http_location_present': False, 'via_header_present': False, 'server_header': 'ATS',
        'http_clock_skew_seconds': skew,
        'earlier_2051_gc_success_hash_verified': True,
        'historical_comparable_environment_fields_match_saved_logs': True,
        'proxy_environment_empty_as_reported': True,
        'network_region_or_fixed_egress_verified': False,
        'same_vm_across_historical_runs_verified': False,
        'remote_protected_files_verified_from_this_package': False,
        'diagnostic_script_exit_zero_is_not_http_success': True,
        'limits': [
            'Environment snapshot is supplied testimony; collection commands and historical public egress were not captured.',
            'No explicit proxy in Python does not exclude platform NAT, gateways, or transparent proxying.',
            'Server ATS and absence of Via/Location do not authenticate geographic origin or exclude intermediaries.',
            'Report claims protected hashes unchanged, but before/after hashes and remote protected files are not included.',
            'One recorded application request and code structure do not attest all platform outbound traffic.',
        ],
        'next_step': 'Request platform-supported region/egress and data-source reachability information; preserve frozen V1.1 and keep formal cloud run disabled. Do not repeat rehearsals until new evidence or a supported network change warrants it.',
        'new_network_requests_by_audit': 0, 'attachment_code_executed': False, 'formal_signals_generated_by_audit': 0,
    }
    (BASE / 'Yahoo访问路径核查结果.json').write_text(json.dumps(result, ensure_ascii=False, indent=2))
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
