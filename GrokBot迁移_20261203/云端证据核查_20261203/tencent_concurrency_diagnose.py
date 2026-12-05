"""Fixed 12-request diagnostic only: no forecasts, retries or frozen edits."""
import argparse
import datetime as dt
import hashlib
import json
import math
import platform
import time
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

SYMBOLS = ['sh600988', 'sh601857', 'sh000300']
PLAN = [('r1_serial', 'serial'), ('r1_parallel', 'parallel'),
        ('r2_parallel', 'parallel'), ('r2_serial', 'serial')]
MAX_BODY = 2 * 1024 * 1024

def now():
    return dt.datetime.now(dt.timezone.utc).isoformat()

def digest(raw):
    return hashlib.sha256(raw).hexdigest()

def save(path, obj):
    with path.open('x', encoding='utf-8') as f:
        json.dump(obj, f, ensure_ascii=False, indent=2, allow_nan=False)
        f.write('\n')

class RedirectLog(urllib.request.HTTPRedirectHandler):
    def __init__(self):
        super().__init__()
        self.events = []

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        self.events.append({'code': code, 'from': req.full_url, 'to': newurl,
                            'headers': list(headers.items()), 'observed_at_utc': now()})
        # No following a challenge to a different host or insecure scheme.
        old, new = urllib.parse.urlsplit(req.full_url), urllib.parse.urlsplit(newurl)
        if (new.scheme, new.hostname) != (old.scheme, old.hostname):
            return None
        return super().redirect_request(req, fp, code, msg, headers, newurl)

def inspect(raw, symbol):
    obj = json.loads(raw)
    if obj.get('code') != 0:
        raise ValueError('Missing/nonzero Tencent result code')
    rows = obj.get('data', {}).get(symbol, {}).get('day')
    if not isinstance(rows, list) or len(rows) < 26:
        raise ValueError('Fewer than 26 unadjusted bars')
    seen = set()
    for row in rows:
        if not isinstance(row, list) or len(row) < 6:
            raise ValueError('Invalid bar schema')
        dt.date.fromisoformat(row[0])
        if row[0] in seen:
            raise ValueError('Duplicate date')
        seen.add(row[0])
        o, c, h, l, v = map(float, row[1:6])
        if not all(math.isfinite(x) and x > 0 for x in [o, c, h, l, v]) or not l <= min(o, c) <= max(o, c) <= h:
            raise ValueError('Invalid OHLCV')
    return {'bars': len(rows), 'last_date_label': max(seen), 'schema_ok': True}

def probe(symbol, out):
    url = 'https://web.ifzq.gtimg.cn/appstock/app/fqkline/get?' + urllib.parse.urlencode({'param': symbol + ',day,,,70,'})
    req = urllib.request.Request(url, headers={'User-Agent': 'Mozilla/5.0'})
    redir = RedirectLog()
    opener = urllib.request.build_opener(redir)
    item = {'symbol': symbol, 'url': url, 'started_at_utc': now(),
            'request_headers_before_send': dict(req.header_items()), 'status': None,
            'schema_ok': False, 'automatic_retry': False}
    started = time.monotonic(); raw = None
    try:
        with opener.open(req, timeout=20) as response:
            item.update({'status': response.status, 'final_url': response.url,
                         'response_headers': list(response.headers.items()),
                         'http_date': response.headers.get('Date')})
            raw = response.read(MAX_BODY + 1)
    except urllib.error.HTTPError as exc:
        item.update({'status': exc.code, 'final_url': exc.url,
                     'response_headers': list(exc.headers.items()),
                     'http_date': exc.headers.get('Date'), 'error': str(exc)})
        raw = exc.read(MAX_BODY + 1)
        exc.close()
    except Exception as exc:
        item['error'] = f'{type(exc).__name__}: {exc}'
    finally:
        item['received_at_utc'] = now()
        item['elapsed_seconds'] = time.monotonic() - started
        item['redirects'] = redir.events
    if raw is not None:
        path = out / (symbol + '.raw'); path.write_bytes(raw)
        item.update({'raw_file': path.name, 'bytes': len(raw), 'sha256': digest(raw),
                     'contains_tencent_waf_501_page': b'waf.tencent.com/501page.html' in raw})
        try:
            if item['status'] != 200 or len(raw) > MAX_BODY:
                raise ValueError('Non-200 or oversized response; not usable daily bars')
            item.update(inspect(raw, symbol))
        except Exception as exc:
            item['validation_error'] = f'{type(exc).__name__}: {exc}'
    save(out / (symbol + '.json'), item)
    return item

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--out', type=Path, default=Path('tencent_concurrency_diagnostics'))
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    out = args.out / dt.datetime.now(dt.timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')
    out.mkdir(exist_ok=False)
    report = {'started_at_utc': now(), 'python': platform.python_version(),
              'platform': platform.platform(), 'script_sha256': digest(Path(__file__).read_bytes()),
              'fixed_plan': PLAN, 'symbols_per_group': SYMBOLS, 'planned_requests': 12,
              'group_interval_seconds': 10, 'timeout_seconds': 20,
              'scope': 'Independent diagnostic; no retries, alternate host, credentials, models or signals',
              'proxy_environment_may_apply': True, 'groups': [],
              'inference_limit': 'Two paired rounds can suggest patterns; cannot identify root cause or certify future reliability.'}
    save(out / 'plan.json', report)
    try:
        for i, (name, mode) in enumerate(PLAN):
            group = out / name; group.mkdir()
            if mode == 'serial':
                rows = [probe(symbol, group) for symbol in SYMBOLS]
            else:
                with ThreadPoolExecutor(max_workers=3) as pool:
                    rows = list(pool.map(lambda symbol: probe(symbol, group), SYMBOLS))
            report['groups'].append({'group': name, 'mode': mode, 'requests': rows})
            if i < len(PLAN) - 1:
                time.sleep(10)
        report['status'] = 'diagnostic_completed'
    except (Exception, KeyboardInterrupt) as exc:
        report['status'] = 'diagnostic_interrupted_no_automatic_resume'
        report['error'] = f'{type(exc).__name__}: {exc}'
    report['completed_at_utc'] = now()
    report['summary'] = []
    for mode in ['serial', 'parallel']:
        for symbol in SYMBOLS:
            rows = [r for g in report['groups'] if g['mode'] == mode for r in g['requests'] if r['symbol'] == symbol]
            report['summary'].append({'mode': mode, 'symbol': symbol, 'attempts': len(rows),
                                      'http_statuses': [r['status'] for r in rows],
                                      'valid_daily_responses': sum(r['schema_ok'] for r in rows)})
    save(out / 'diagnostic.json', report)
    lines = [digest(p.read_bytes()) + '  ' + str(p.relative_to(out))
             for p in sorted(out.rglob('*')) if p.is_file()]
    (out / 'SHA256SUMS.txt').write_text('\n'.join(lines) + '\n')
    print(json.dumps({'directory': str(out.resolve()), 'status': report['status'],
                      'summary': report['summary'], 'formal_signals_created': 0}, ensure_ascii=False, indent=2))

if __name__ == '__main__':
    main()
