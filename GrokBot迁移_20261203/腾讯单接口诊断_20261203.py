"""Two one-shot diagnostic probes only. Never edit models or publish signals."""
import argparse
import datetime as dt
import hashlib
import json
import math
import tempfile
import urllib.error
import urllib.parse
import urllib.request
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path

SYMBOL = 'sh601857'
PARAM = urllib.parse.urlencode({'param': SYMBOL + ',day,,,70,'})
SPECS = [
    ('original_host_standard_encoding', 'https://web.ifzq.gtimg.cn/appstock/app/fqkline/get?' + PARAM),
    ('alternate_tencent_host_candidate', 'https://ifzq.gtimg.cn/appstock/app/fqkline/get?' + PARAM),
]

def now():
    return dt.datetime.now(dt.timezone.utc)

def save(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False), encoding='utf-8')

def parse_bars(raw):
    payload = json.loads(raw)
    assert payload.get('code') == 0, 'Missing/nonzero Tencent code'
    rows = payload.get('data', {}).get(SYMBOL, {}).get('day')
    assert isinstance(rows, list) and len(rows) >= 26, 'Need at least 26 unadjusted daily bars'
    bars = {}
    for row in rows:
        assert isinstance(row, list) and len(row) >= 6, 'Unexpected row schema'
        dt.date.fromisoformat(row[0])
        assert row[0] not in bars, 'Duplicate daily label'
        vals = {k: float(v) for k, v in zip(['open', 'close', 'high', 'low', 'volume'], row[1:6])}
        assert all(math.isfinite(v) and v > 0 for v in vals.values()), 'Invalid price/volume'
        assert vals['low'] <= min(vals['open'], vals['close']) <= max(vals['open'], vals['close']) <= vals['high'], 'Invalid OHLC'
        bars[row[0]] = vals
    return bars

def compare_snapshot(bars, snapshot):
    # Diagnose against retained Yahoo bytes, not a fresh extra network request.
    from zoneinfo import ZoneInfo
    sources = json.loads((snapshot / 'sources.json').read_text())
    source = next(r for r in sources if r['id'] == 'yahoo_601857.SS')
    raw = (snapshot / source['raw_file']).read_bytes()
    assert hashlib.sha256(raw).hexdigest() == source['sha256'], 'Reference raw hash mismatch'
    obj = json.loads(raw)['chart']['result'][0]
    assert obj['meta']['symbol'] == '601857.SS', 'Wrong reference symbol'
    quotes = obj['indicators']['quote'][0]
    dates = [dt.datetime.fromtimestamp(t, ZoneInfo(obj['meta']['exchangeTimezoneName'])).date().isoformat() for t in obj['timestamp']]
    assert len(dates) == len(set(dates)), 'Duplicate Yahoo daily label'
    record = json.loads((snapshot / 'record.json').read_text())
    target = record['target_date']
    # Explicit required dates from the frozen calendar, not arbitrary shared rows.
    protocol_path = snapshot.parent.parent / 'protocol.json'
    p = json.loads(protocol_path.read_text())
    start = dt.date.fromisoformat(p['calendar']['start']); end = dt.date.fromisoformat(p['calendar']['end'])
    cal = []
    while start <= end:
        day = start.isoformat()
        if start.weekday() < 5 and not any(a <= day <= b for a, b in p['calendar']['holiday_ranges_inclusive']):
            cal.append(day)
        start += dt.timedelta(days=1)
    assert target in cal and cal.index(target) >= 26, 'Reference target not covered by frozen calendar'
    required = cal[cal.index(target)-26:cal.index(target)]
    cents = lambda x: Decimal(str(x)).quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)
    mismatches = []; missing = []
    for date in required:
        if date not in bars or date not in dates:
            missing.append(date); continue
        i = dates.index(date)
        for key in ['open', 'close', 'high', 'low']:
            value = quotes[key][i]
            if value is None or not math.isfinite(value) or value <= 0:
                missing.append(date + '/' + key)
            elif cents(value) != cents(bars[date][key]):
                mismatches.append({'date': date, 'field': key, 'yahoo': value, 'candidate': bars[date][key]})
    return {'snapshot_target_date': target, 'reference_received_at_utc': source['received_at_utc'],
            'required_history_dates': required, 'missing': missing, 'mismatches': mismatches,
            'all_required_ohlc_match_to_cent': not missing and not mismatches,
            'note': 'Historical snapshot comparison only; not certification of current preopen availability.'}

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--snapshot', type=Path, help='Existing failing rehearsal directory with sources.json and record.json')
    parser.add_argument('--out', type=Path, default=Path('tencent_diagnostics'))
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    out = args.out / now().strftime('%Y%m%dT%H%M%S%fZ')
    out.mkdir(exist_ok=False)
    results = []
    for name, url in SPECS:
        started = now(); item = {'name': name, 'url': url, 'started_at_utc': started.isoformat(), 'json_schema_ok': False}
        raw = None
        try:
            request = urllib.request.Request(url, headers={'User-Agent': 'Mozilla/5.0'})
            with urllib.request.urlopen(request, timeout=20) as response:
                item.update({'status': response.status, 'final_url': response.url,
                             'headers': dict(response.headers.items())})
                raw = response.read(2 * 1024 * 1024 + 1)
        except urllib.error.HTTPError as exc:
            item.update({'status': exc.code, 'final_url': exc.url, 'headers': dict(exc.headers.items()),
                         'error': str(exc)})
            raw = exc.read(2 * 1024 * 1024 + 1)
        except Exception as exc:
            item['error'] = f'{type(exc).__name__}: {exc}'
        received = now()
        item.update({'received_at_utc': received.isoformat(), 'elapsed_seconds': (received-started).total_seconds()})
        if raw is not None:
            (out / (name + '.raw')).write_bytes(raw)
            item['raw_sha256'] = hashlib.sha256(raw).hexdigest()
            item['raw_file'] = name + '.raw'
            try:
                assert len(raw) <= 2 * 1024 * 1024, 'Oversized response'
                assert item['status'] == 200, 'HTTP not 200; do not interpret as a usable daily response'
                bars = parse_bars(raw)
                item.update({'json_schema_ok': True, 'bars': len(bars), 'latest_date_label': max(bars)})
                if args.snapshot:
                    item['reference_comparison'] = compare_snapshot(bars, args.snapshot.resolve())
            except Exception as exc:
                item['validation_error'] = f'{type(exc).__name__}: {exc}'
        results.append(item)
    report = {'scope': 'diagnostic only; no frozen changes, formal signals, proxy, credentials or retries',
              'symbol': SYMBOL, 'probes': results, 'formal_records_created': 0,
              'candidate_host_access_and_equivalence_not_certified_in_advance': True}
    save(out / 'diagnostic.json', report)
    print(json.dumps({'report': str((out/'diagnostic.json').resolve()), 'results': results}, ensure_ascii=False, indent=2))

if __name__ == '__main__':
    main()
