"""Run one acceptance attempt per mode and export cloud evidence."""
import datetime as dt
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tarfile

BASE = Path('/opt/gold_oil_paper/releases/v1_2_20261205')
APP = BASE / 'gold_oil_paper_v1_2'


def read(path):
    return json.loads(path.read_text(encoding='utf-8'))


def save(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')


def attempt(mode):
    if mode not in ('check', 'rehearsal'):
        raise ValueError('Only offline checks and rehearsal are allowed')
    if mode == 'rehearsal':
        assert read(BASE / 'check_stdout.json')['status'] == 'offline_acceptance_passed'
    with (BASE / (mode + '_attempt.json')).open('x') as marker:
        json.dump({'mode': mode, 'started_at_utc': dt.datetime.now(dt.timezone.utc).isoformat()}, marker)
    result = subprocess.run([str(APP / '.venv/bin/python'), str(APP / 'cloud_run.py'), mode],
                            cwd=str(APP), capture_output=True, text=True, timeout=120)
    (BASE / (mode + '_stdout.json')).write_text(result.stdout, encoding='utf-8')
    (BASE / (mode + '_stderr.log')).write_text(result.stderr, encoding='utf-8')
    report = json.loads(result.stdout)
    offline = report.get('offline_acceptance', {})
    summary = {'mode': mode, 'returncode': result.returncode, 'status': report.get('status'),
               'started_at_utc': report.get('started_at_utc'), 'completed_at_utc': report.get('completed_at_utc'),
               'python': offline.get('python'), 'numpy': offline.get('numpy'),
               'protected_files_checked': offline.get('immutable_distribution_files_checked'),
               'models_checked': offline.get('frozen_models_checked'),
               'tests_passed': offline.get('boundary_tests_passed'),
               'independent_ridge_max_error': offline.get('independent_ridge_max_error'),
               'prediction_rows': len(report.get('predictions', [])),
               'skipped_pairs': report.get('skipped_pairs'),
               'acceptance_error': report.get('acceptance_error'), 'error': report.get('error')}
    if 'sources' in report:
        summary['sources'] = [{k: item.get(k) for k in ('id', 'http_status', 'ok', 'error', 'elapsed_seconds')}
                              for item in report['sources']]
    save(BASE / (mode + '_summary.json'), summary)
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return result.returncode


def export():
    package = read(APP / 'package_manifest.json')
    for relative, expected in package['files'].items():
        assert hashlib.sha256((APP / relative).read_bytes()).hexdigest() == expected, relative
    config = read(APP / 'deployment_config.json')
    assert config['cloud_preopen_enabled'] is False and config['first_formal_date'] is None
    assert config['actual_orders_enabled'] is False
    summary = {'exported_at_utc': dt.datetime.now(dt.timezone.utc).isoformat(),
               'application_root': str(APP), 'protected_files_checked_after_rehearsal': len(package['files']),
               'offline': read(BASE / 'check_summary.json'), 'rehearsal': read(BASE / 'rehearsal_summary.json'),
               'deployment_config': config,
               'new_formal_records': len(list((APP / '正式记录').glob('*.json'))),
               'new_publication_receipts': len(list((APP / '发布凭据').glob('*.json'))),
               'active_version': read(APP / 'active_version.json')}
    save(BASE / 'deployment_result.json', summary)
    target = BASE / 'cloud_evidence_20261205.tar.gz'
    assert not target.exists(), 'Do not overwrite an evidence export'
    with tarfile.open(target, 'w:gz') as archive:
        for path in sorted(BASE.glob('*.json')):
            archive.add(path, arcname=path.relative_to(BASE))
        for path in sorted(BASE.glob('*_stderr.log')):
            archive.add(path, arcname=path.relative_to(BASE))
        for directory in ('cloud_logs', '演练记录'):
            archive.add(APP / directory, arcname=directory)
        for name in ('deployment_config.json', 'active_version.json', 'package_manifest.json'):
            archive.add(APP / name, arcname='application/' + name)
        receipt = Path('/opt/gold_oil_paper/runtime/py31214_numpy235/runtime_install_receipt.json')
        archive.add(receipt, arcname=receipt.name)
    result = {'file': str(target), 'bytes': target.stat().st_size,
              'sha256': hashlib.sha256(target.read_bytes()).hexdigest(), 'summary': summary}
    save(BASE / 'cloud_evidence_receipt.json', result)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == '__main__':
    raise SystemExit(export() if sys.argv[1] == 'export' else attempt(sys.argv[1]))
