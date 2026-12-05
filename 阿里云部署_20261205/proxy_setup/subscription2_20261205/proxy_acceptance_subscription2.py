"""One diagnostic and one rehearsal for the new explicit proxy transport."""
import datetime as dt
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tarfile
import urllib.request

APP = Path('/opt/gold_oil_paper/releases/v1_2_20261205/gold_oil_paper_v1_2')
OUT = Path('/opt/gold_oil_proxy/evidence_20261205_transport002')
LAUNCHER = '/opt/gold_oil_proxy/bin/run_with_yahoo_proxy.py'


def save(p, value):
    p.write_text(json.dumps(value, ensure_ascii=False, indent=2) + '\n')


def read(p):
    return json.loads(p.read_text())


def integrity():
    package = read(APP / 'package_manifest.json')
    for name, expected in package['files'].items():
        assert hashlib.sha256((APP / name).read_bytes()).hexdigest() == expected, name
    config = read(APP / 'deployment_config.json')
    assert config['cloud_preopen_enabled'] is False
    assert config['actual_orders_enabled'] is False
    assert config['first_formal_date'] is None
    return {'immutable_files_checked': len(package['files']), 'deployment_config': config,
            'formal_records': len(list((APP / '正式记录').glob('*.json'))),
            'publication_receipts': len(list((APP / '发布凭据').glob('*.json')))}


def environment():
    os.environ.update(http_proxy='http://127.0.0.1:17890', https_proxy='http://127.0.0.1:17890',
                      no_proxy='web.ifzq.gtimg.cn,ifzq.gtimg.cn,localhost,127.0.0.1')
    for key in list(os.environ):
        if key.lower() in {'http_proxy', 'https_proxy', 'all_proxy', 'no_proxy'} and key not in {'http_proxy', 'https_proxy', 'no_proxy'}:
            del os.environ[key]


def main(mode):
    OUT.mkdir(parents=True, exist_ok=True)
    if mode == 'export':
        state = integrity()
        state['service_active'] = subprocess.check_output(['systemctl', 'is-active', 'gold-oil-proxy.service'], text=True).strip()
        state['service_enabled'] = subprocess.check_output(['systemctl', 'is-enabled', 'gold-oil-proxy.service'], text=True).strip()
        state['service_resources'] = subprocess.check_output(['systemctl', 'show', 'gold-oil-proxy.service', '--property=MemoryCurrent,CPUUsageNSec,TasksCurrent'], text=True).strip()
        state['listener'] = subprocess.check_output(['ss', '-ltnp', 'sport', '=', ':17890'], text=True).strip()
        state['project_cron_matches'] = subprocess.run(['bash', '-c', "grep -R -l -E 'gold_oil|gold-oil|cloud_run.py' /etc/cron.d /etc/crontab /var/spool/cron/crontabs 2>/dev/null"], capture_output=True, text=True).stdout.splitlines()
        state['project_timer_matches'] = [s for s in subprocess.check_output(['systemctl', 'list-timers', '--all', '--no-pager'], text=True).splitlines() if any(x in s for x in ('gold_oil', 'gold-oil', 'cloud_run'))]
        save(OUT / 'post_verification.json', state)
        archive_path = OUT.parent / (OUT.name + '.tar.gz')
        assert not archive_path.exists()
        with tarfile.open(archive_path, 'w:gz') as archive:
            for p in sorted(OUT.iterdir()):
                archive.add(p, arcname='proxy_evidence/' + p.name)
            report = read(OUT / 'rehearsal_stdout.json') if (OUT / 'rehearsal_stdout.json').exists() else {}
            if report.get('record'):
                path = APP / report['record']
                archive.add(path.parent, arcname='new_rehearsal/' + path.parent.name)
            if report.get('cloud_log'):
                archive.add(report['cloud_log'], arcname='new_cloud_log.json')
        receipt = {'path': str(archive_path), 'sha256': hashlib.sha256(archive_path.read_bytes()).hexdigest(), 'bytes': archive_path.stat().st_size}
        save(OUT.parent / 'evidence_receipt_20261205_transport002.json', receipt)
        print(json.dumps({'receipt': receipt, 'verification': state}, ensure_ascii=False, indent=2))
        return 0
    with (OUT / (mode + '_attempt.json')).open('x') as f:
        json.dump({'started_at_utc': dt.datetime.now(dt.timezone.utc).isoformat(), 'mode': mode}, f)
    save(OUT / (mode + '_before_integrity.json'), integrity())
    environment()
    route = {'http_proxy': os.environ['http_proxy'], 'https_proxy': os.environ['https_proxy'],
             'no_proxy': os.environ['no_proxy'],
             'yahoo_bypassed': urllib.request.proxy_bypass('query1.finance.yahoo.com'),
             'tencent_bypassed': urllib.request.proxy_bypass('web.ifzq.gtimg.cn'),
             'node_alias': 'YAHOO_FIXED', 'automatic_switching': False}
    assert route['yahoo_bypassed'] is False and route['tencent_bypassed'] is True
    save(OUT / 'transport_manifest.json', route)
    if mode == 'diagnose':
        sys.path.insert(0, str(APP))
        import paper
        spec = next(x for x in paper.source_specs() if x['provider'] == 'yahoo' and x['symbol'] == 'GC=F')
        result = paper.fetch(spec, OUT)
        save(OUT / 'diagnostic.json', result)
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0 if result['ok'] else 2
    assert mode == 'rehearsal'
    assert read(OUT / 'diagnostic.json')['ok'] is True
    process = subprocess.run([str(APP / '.venv/bin/python'), LAUNCHER, 'rehearsal'], cwd=APP, capture_output=True, text=True, timeout=150)
    (OUT / 'rehearsal_stdout.json').write_text(process.stdout)
    (OUT / 'rehearsal_stderr.log').write_text(process.stderr)
    report = json.loads(process.stdout)
    summary = {k: report.get(k) for k in ('status', 'started_at_utc', 'completed_at_utc', 'actual_beijing_date', 'acceptance_error', 'error', 'record', 'skipped_pairs', 'input_diagnostics')}
    summary.update(returncode=process.returncode, prediction_rows=len(report.get('predictions', [])),
                   sources=[{k: s.get(k) for k in ('id', 'http_status', 'ok', 'elapsed_seconds', 'error')} for s in report.get('sources', [])])
    save(OUT / 'rehearsal_summary.json', summary)
    save(OUT / 'rehearsal_after_integrity.json', integrity())
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return process.returncode


if __name__ == '__main__':
    raise SystemExit(main(sys.argv[1]))
