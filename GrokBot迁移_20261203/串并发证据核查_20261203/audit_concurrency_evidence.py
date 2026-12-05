"""Offline validation of supplied diagnostic; never execute its script."""
from pathlib import Path
import ast
import collections
import datetime as dt
import email.utils
import hashlib
import json
import math
import urllib.parse
from decimal import Decimal, ROUND_HALF_UP

BASE = Path(__file__).resolve().parent
E = BASE / 'tencent_501_concurrency_diag'
OLD = BASE.parent / '云端证据核查_20261203/gold_oil_paper_urlencoded_v1_1_deliverables'
ZIP = Path('/Users/hd/Downloads/tencent_501_concurrency_diag_deliverables.zip')
load = lambda p: json.loads(p.read_text())
sha = lambda p: hashlib.sha256(p.read_bytes()).hexdigest()
instant = dt.datetime.fromisoformat

def main():
    checked = []
    for line in (E / 'SHA256SUMS.txt').read_text().splitlines():
        expected, name = line.split('  ', 1)
        p = (E / name).resolve()
        assert p.is_relative_to(E.resolve()) and sha(p) == expected, name
        checked.append(name)
    assert set(checked) == {str(p.relative_to(E)) for p in E.rglob('*') if p.is_file() and p.name != 'SHA256SUMS.txt'}
    diagnostic = load(E / 'diagnostic.json'); probes = diagnostic['probes']
    assert diagnostic['request_count'] == len(probes) == 12
    assert [p['seq'] for p in probes] == list(range(1, 13))
    groups = diagnostic['groups']
    assert [g['mode'] for g in groups] == ['serial', 'concurrent', 'concurrent', 'serial']
    assert [g['round'] for g in groups] == [1, 1, 2, 2]
    assert load(E / 'stdout.json')['summary'] == diagnostic['summary']
    days_by_symbol = collections.defaultdict(list)
    rows = []; skews = []
    for p in probes:
        assert p['status'] == 200
        assert p['headers_sent'] == {'User-Agent': 'Mozilla/5.0'}
        assert p['timeout_seconds'] == 20
        expected = 'https://web.ifzq.gtimg.cn/appstock/app/fqkline/get?' + urllib.parse.urlencode({'param': p['symbol'] + ',day,,,70,'})
        assert p['url_as_sent'] == p['final_url'] == expected
        raw = E / p['raw_file']
        assert sha(raw) == p['raw_sha256'] and raw.stat().st_size == p['raw_bytes']
        obj = load(raw); assert obj['code'] == 0
        day = obj['data'][p['symbol']]['day']
        seen = set()
        for bar in day:
            dt.date.fromisoformat(bar[0]); assert bar[0] not in seen; seen.add(bar[0])
            o, c, h, l, v = map(float, bar[1:6])
            assert all(math.isfinite(x) and x > 0 for x in [o, c, h, l, v])
            assert l <= min(o, c) <= max(o, c) <= h
        assert len(day) == 70
        start, end = instant(p['started_at_utc']), instant(p['received_at_utc'])
        assert abs((end-start).total_seconds() - p['elapsed_seconds']) < 1e-6
        skew = abs((end-email.utils.parsedate_to_datetime(p['response_headers']['Date'])).total_seconds())
        assert skew <= 120; skews.append(skew)
        days_by_symbol[p['symbol']].append(day)
        rows.append({'group': p['group_index'], 'mode': p['mode'], 'symbol': p['symbol'],
                     'status': 200, 'daily_bars': len(day), 'latest_label': max(seen)})
    timing = []
    for idx, g in enumerate(groups):
        items = [p for p in probes if p['group_index'] == g['group_index']]
        assert [p['symbol'] for p in items] == ['sh600988', 'sh601857', 'sh000300']
        starts = [instant(p['started_at_utc']) for p in items]
        ends = [instant(p['received_at_utc']) for p in items]
        overlap = max(0., (min(ends)-max(starts)).total_seconds())
        if g['mode'] == 'serial':
            assert all(starts[i+1] >= ends[i] for i in range(2))
        else:
            assert overlap > 0
        next_start = min(instant(p['started_at_utc']) for p in probes if p['group_index'] == g['group_index']+1) if idx < 3 else None
        gap = (next_start-max(ends)).total_seconds() if next_start else None
        assert gap is None or gap >= 10
        timing.append({'group': g['group_index'], 'mode': g['mode'], 'three_request_overlap_seconds': overlap,
                       'gap_to_next_group_seconds': gap})
    for symbol, groups_day in days_by_symbol.items():
        assert len(groups_day) == 4 and all(day == groups_day[0] for day in groups_day)
    # Cross-check against the earlier supplied Yahoo stock snapshots, without using current prices.
    old_sources = load(OLD / 'sources.json'); cents = lambda x: Decimal(str(x)).quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)
    comparisons = []
    for symbol in ['sh600988', 'sh601857']:
        spec = next(s for s in old_sources if s['id'] == 'yahoo_' + symbol[2:] + '.SS')
        raw = OLD / 'raw' / spec['raw_file']; assert sha(raw) == spec['sha256']
        obj = load(raw)['chart']['result'][0]; quote = obj['indicators']['quote'][0]
        from zoneinfo import ZoneInfo
        dates = [dt.datetime.fromtimestamp(t, ZoneInfo(obj['meta']['exchangeTimezoneName'])).date().isoformat() for t in obj['timestamp']]
        required = load(OLD / 'record.json')['predictions'][0]['input_evidence']['stock_history_dates']
        day = {r[0]: r for r in days_by_symbol[symbol][0]}
        mismatches = []
        for date in required:
            assert date in day and date in dates
            i = dates.index(date)
            for name, col in [('open', 1), ('close', 2), ('high', 3), ('low', 4)]:
                if cents(day[date][col]) != cents(quote[name][i]): mismatches.append([date, name])
        assert not mismatches
        comparisons.append({'symbol': symbol, 'required_days': len(required), 'ohlc_fields':len(required)*4,
                            'mismatches':mismatches,'reference_received_at_utc':spec['received_at_utc']})
    old_market = load(OLD / 'raw/tencent_sh000300.raw')['data']['sh000300']['day']
    assert days_by_symbol['sh000300'][0] == old_market
    own = BASE.parent / '云端证据核查_20261203/tencent_concurrency_diagnose.py'
    actual_script = E / 'diagnose_concurrency.py'
    ast.parse(actual_script.read_text())  # Syntax read only; do not import or execute attachment.
    result = {
        'status':'passed_offline_evidence_validation', 'archive_sha256':sha(ZIP),
        'listed_file_hashes_verified':len(checked), 'raw_responses_independently_parsed':12,
        'started_at_beijing': diagnostic['started_at_beijing'], 'completed_at_beijing': diagnostic['completed_at_beijing'],
        'counts':dict(collections.Counter((p['mode'] for p in probes))),
        'statuses':dict(collections.Counter(str(p['status']) for p in probes)),
        'petrochina_statuses':{mode:[p['status'] for p in probes if p['symbol']=='sh601857' and p['mode']==mode]
                               for mode in ['serial','concurrent']},
        'group_timing':timing, 'max_http_clock_skew_seconds':max(skews),
        'same_symbol_all_four_daily_sequences_identical':True,
        'stocks_cross_checked_to_earlier_yahoo_snapshot':comparisons,
        'market_daily_sequence_matches_earlier_2051_tencent':True,
        'script_is_byte_identical_to_provided_script':sha(own)==sha(actual_script),
        'provided_script_sha256':sha(own),'actual_script_sha256':sha(actual_script),
        'actual_script_review':'Separate Grok-generated implementation; same 4 group order, URL/UA/timeout and 12 top-level calls. Its JSON classifier is weaker; auditor independently validated all OHLCV.',
        'redirect_history_recorded':False,
        'proxy_and_network_egress_unchanged_independently_verified':False,
        'request_count_limit':'12 recorded top-level urlopen requests consistent with source plan; no packet or platform-wide audit proves total outbound network count.',
        'conclusion':'No failure reproduced. No evidence here that serial is more reliable. Three-Tencent-only test is not the original full eight-endpoint collector.',
        'next_step':'Keep V1.1 unchanged. One separately retained full eight-endpoint rehearsal; no retry or fallback, then review complete 9 pair-horizon outputs.',
        'attachment_code_executed':False, 'new_network_requests':0, 'new_formal_signals':0,
    }
    (BASE / '串并发核查结果.json').write_text(json.dumps(result,ensure_ascii=False,indent=2))
    print(json.dumps(result,ensure_ascii=False,indent=2))

if __name__ == '__main__':
    main()
