"""Read-only offline audit of supplied files; never execute attached code."""
from pathlib import Path
import datetime as dt
import email.utils
import hashlib
import json
import math
import urllib.parse
from decimal import Decimal, ROUND_HALF_UP
from zoneinfo import ZoneInfo

BASE = Path(__file__).resolve().parent
E = BASE / 'gold_oil_paper_urlencoded_v1_1_rehearsal3_deliverables'
PROJECT = BASE.parent / '编码采集新版本_20261203/gold_oil_paper_urlencoded_v1_1'
OLD = BASE.parent / '云端证据核查_20261203/gold_oil_paper_urlencoded_v1_1_deliverables'
ARCHIVE = Path('/Users/hd/Downloads/gold_oil_paper_urlencoded_v1_1_rehearsal3_deliverables.zip')
load = lambda p: json.loads(p.read_text())
sha = lambda p: hashlib.sha256(p.read_bytes()).hexdigest()


def main():
    names = []
    for line in (E / 'SHA256SUMS.txt').read_text().splitlines():
        digest, name = line.split('  ', 1)
        p = (E / name).resolve()
        assert p.is_relative_to(E.resolve()) and sha(p) == digest, name
        assert name not in names
        names.append(name)
    assert set(names) == {str(p.relative_to(E)) for p in E.rglob('*') if p.is_file() and p.name != 'SHA256SUMS.txt'}
    logname = 'cloud_logs_rehearsal_20261203T140043399222Z.json'
    for name in [logname, 'sources.json', 'record.json']:
        assert (E / name).read_bytes() == (Path('/Users/hd/Downloads') / name).read_bytes()
    cloud, record, sources = load(E / logname), load(E / 'record.json'), load(E / 'sources.json')
    assert cloud['sources'] == sources
    assert record['predictions'] == cloud['predictions'] == []
    assert record['skipped_pairs'] == cloud['skipped_pairs']
    assert {p['pair'] for p in record['skipped_pairs']} == {'gold_chifeng', 'brent_petrochina', 'wti_petrochina'}
    assert sha(E / 'sources.json') == record['sources_sha256']
    assert {k: v for k, v in load(E / 'stdout.json').items() if k != 'cloud_log'} == cloud
    assert (E / 'stderr.txt').read_bytes() == b''
    inner = json.loads(cloud['stdout'])
    assert inner['sources_passed'] == 3 and inner['prediction_pair_horizon_rows'] == 0
    assert inner['formal_publication'] is False and cloud['actual_orders'] == record['actual_orders'] == 0
    assert record['status'] == 'rehearsal_excluded_from_formal_sample'
    assert cloud['status'] == 'network_rehearsal_incomplete'
    bundle = PROJECT / record['bundle']
    assert bundle.resolve().is_relative_to(PROJECT.resolve())
    manifest = load(bundle / 'manifest.json')
    assert sha(bundle / 'manifest.json') == record['bundle_manifest_sha256'] == cloud['offline_acceptance']['manifest_sha256']
    assert sha(bundle / 'protocol.json') == record['protocol_sha256']
    for name, digest in manifest['files'].items():
        p = (bundle / name).resolve()
        assert p.is_relative_to(bundle.resolve()) and sha(p) == digest
    assert sha(PROJECT / 'paper.py') == manifest['files']['paper.py']
    assert sha(PROJECT / 'deployment_config.json') == cloud['config_sha256']
    assert load(PROJECT / 'deployment_config.json')['cloud_preopen_enabled'] is False
    distribution = load(PROJECT / 'package_manifest.json')
    assert len(distribution['files']) - 1 == cloud['offline_acceptance']['immutable_distribution_files_checked'] == 63
    assert cloud['offline_acceptance']['boundary_tests_passed'] == 26
    expected = []
    for symbol in ['GC=F', 'BZ=F', 'CL=F', '600988.SS', '601857.SS']:
        expected.append({'id': 'yahoo_' + symbol.replace('=', '_'), 'provider': 'yahoo', 'symbol': symbol,
                         'url': 'https://query1.finance.yahoo.com/v8/finance/chart/' + urllib.parse.quote(symbol, safe='') + '?range=3mo&interval=1d&events=div%2Csplits'})
    for symbol in ['sh600988', 'sh601857', 'sh000300']:
        expected.append({'id': 'tencent_' + symbol, 'provider': 'tencent', 'symbol': symbol,
                         'url': 'https://web.ifzq.gtimg.cn/appstock/app/fqkline/get?' + urllib.parse.urlencode({'param': symbol + ',day,,,70,'})})
    assert [{k: s[k] for k in ['id', 'provider', 'symbol', 'url']} for s in sources] == expected
    failures, bars, skews = [], {}, []
    for s in sources:
        p = (E / 'raw' / s['raw_file']).resolve()
        assert p.is_relative_to((E / 'raw').resolve()) and sha(p) == s['sha256']
        start, end = [dt.datetime.fromisoformat(s[k]) for k in ['started_at_utc', 'received_at_utc']]
        assert abs((end-start).total_seconds() - s['elapsed_seconds']) < 1e-6
        if s['provider'] == 'yahoo':
            assert s['ok'] is False and s['http_status'] == 403
            text = p.read_text()
            assert '<html' in text and 'mainland China' in text and '2021' in text
            failures.append(s)
            continue
        assert s['ok'] is True and s['http_status'] == 200 and s['final_url'] == s['url']
        payload = load(p)
        assert payload['code'] == 0
        days = payload['data'][s['symbol']]['day']
        assert len(days) == len({r[0] for r in days}) == 70
        assert [r[0] for r in days] == sorted(r[0] for r in days)
        for row in days:
            dt.date.fromisoformat(row[0])
            o, c, h, l, v = map(float, row[1:6])
            assert all(math.isfinite(x) and x > 0 for x in [o, c, h, l, v])
            assert l <= min(o, c) <= max(o, c) <= h
        bars[s['symbol']] = days
        skews.append(abs((end-email.utils.parsedate_to_datetime(s['http_date'])).total_seconds()))
    assert len(failures) == 5 and len({s['sha256'] for s in failures}) == 1
    assert max(skews) <= 120
    old_sources = load(OLD / 'sources.json')
    required = load(OLD / 'record.json')['predictions'][0]['input_evidence']['stock_history_dates']
    cents = lambda x: Decimal(str(x)).quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)
    comparisons = []
    for symbol in ['sh600988', 'sh601857']:
        spec = next(s for s in old_sources if s['id'] == 'yahoo_' + symbol[2:] + '.SS')
        raw = OLD / 'raw' / spec['raw_file']
        assert sha(raw) == spec['sha256']
        obj = load(raw)['chart']['result'][0]
        q = obj['indicators']['quote'][0]
        dates = [dt.datetime.fromtimestamp(t, ZoneInfo(obj['meta']['exchangeTimezoneName'])).date().isoformat() for t in obj['timestamp']]
        day = {r[0]: r for r in bars[symbol]}
        for date in required:
            assert date in day and date in dates
            i = dates.index(date)
            for key, col in [('open', 1), ('close', 2), ('high', 3), ('low', 4)]:
                assert cents(day[date][col]) == cents(q[key][i]), (symbol, date, key)
        comparisons.append({'symbol': symbol, 'days': len(required), 'ohlc_fields': len(required)*4,
                            'missing': [], 'mismatches': [], 'reference_received_at_utc': spec['received_at_utc']})
    assert bars['sh000300'] == load(OLD / 'raw/tencent_sh000300.raw')['data']['sh000300']['day']
    result = {
        'audit_status': 'passed_evidence_integrity_checks_network_rehearsal_failed',
        'archive_sha256': sha(ARCHIVE), 'checksum_entries_verified': len(names),
        'standalone_files_byte_identical_to_zip': True, 'raw_responses_verified': len(sources),
        'started_at_beijing': dt.datetime.fromisoformat(cloud['started_at_utc']).astimezone(ZoneInfo('Asia/Shanghai')).isoformat(),
        'completed_at_beijing': dt.datetime.fromisoformat(cloud['completed_at_utc']).astimezone(ZoneInfo('Asia/Shanghai')).isoformat(),
        'local_frozen_manifest_files_verified': len(manifest['files']),
        'reported_bundle_protocol_config_hashes_match_distributed_v1_1': True,
        'cloud_offline_check_result': cloud['offline_acceptance'],
        'sources_successful': 3, 'sources_required': 8, 'prediction_rows': 0,
        'prediction_rows_required': 9, 'skipped_pairs': 3,
        'tencent': [{'symbol': s, 'http_status': 200, 'bars': len(d), 'latest_label': d[-1][0]} for s, d in bars.items()],
        'max_tencent_http_clock_skew_seconds': max(skews),
        'stocks_compared_to_earlier_2051_yahoo_snapshot': comparisons,
        'csi300_all_70_daily_bars_equal_earlier_snapshot': True,
        'yahoo': {'http_status': 403, 'failed_endpoints': [s['id'] for s in failures],
                  'all_bodies_identical': True, 'bytes_each': (E / 'raw' / failures[0]['raw_file']).stat().st_size,
                  'response_type': 'HTML notice saying Yahoo services inaccessible from mainland China',
                  'failure_headers_captured': all('headers' in s or 'response_headers' in s for s in failures),
                  'failure_final_urls_captured': all('final_url' in s for s in failures)},
        'network_egress_location_or_proxy_change_proven': False,
        'interpretation': 'Provider/network accessibility failed. No evidence of a model calculation failure; no current predictions can be validated because none were generated.',
        'remote_integrity_limit': 'Cloud files/config are not supplied; hashes and offline results are self-reported cloud logs consistent with local distribution, not independent remote attestation.',
        'formal_sample_added': False, 'new_network_requests_by_audit': 0, 'attachment_code_executed': False,
    }
    (BASE / '第三次完整演练核查结果.json').write_text(json.dumps(result, ensure_ascii=False, indent=2))
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
