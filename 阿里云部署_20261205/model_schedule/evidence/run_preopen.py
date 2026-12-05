"""Dispatch the immutable preopen launcher once per real Beijing trading day."""
import datetime as dt
import fcntl
import hashlib
import json
import os
from pathlib import Path
import subprocess
from zoneinfo import ZoneInfo

APP = Path('/opt/gold_oil_paper/releases/v1_2_20261205/gold_oil_paper_v1_2')
STATE = Path('/var/lib/gold-oil-schedule')
LAUNCHER = Path('/opt/gold_oil_proxy/bin/run_with_yahoo_proxy.py')
SH = ZoneInfo('Asia/Shanghai')


def read(path):
    return json.loads(path.read_text())


def save(path, obj):
    temp = path.with_name(path.name + '.tmp')
    fd = os.open(temp, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    with os.fdopen(fd, 'w') as f:
        json.dump(obj, f, ensure_ascii=False, indent=2)
        f.write('\n')
        f.flush()
        os.fsync(f.fileno())
    os.replace(temp, path)


def dispatch_gate(at, protocol, config):
    if at.tzinfo is None:
        raise ValueError('Timezone required')
    local = at.astimezone(SH)
    day = local.date().isoformat()
    cal = protocol['calendar']
    if not cal['start'] <= day <= cal['end']:
        return 'blocked_unverified_calendar'
    if local.weekday() >= 5 or any(a <= day <= b for a, b in cal['holiday_ranges_inclusive']):
        return 'skipped_nontrading_day'
    if config.get('cloud_preopen_enabled') is not True or config.get('local_schedule_disabled_verified') is not True:
        return 'blocked_cloud_or_handover_disabled'
    if not config.get('first_formal_date') or day < config['first_formal_date']:
        return 'blocked_before_cutover'
    if not dt.time.fromisoformat(protocol['input_window_start']) <= local.time().replace(tzinfo=None) < dt.time.fromisoformat(protocol['input_deadline_exclusive']):
        return 'blocked_outside_preopen_window'
    return 'ready'


def attempt(app=APP, state=STATE, now=None, runner=subprocess.run):
    # The command line exposes no date/time override. Tests inject time only into this function.
    at = now or dt.datetime.now(dt.timezone.utc)
    day = at.astimezone(SH).date().isoformat()
    state.mkdir(mode=0o700, parents=True, exist_ok=True)
    with (state / 'dispatch.lock').open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        path = state / (day + '.json')
        if path.exists():
            old = read(path)
            result = {'date': day, 'status': 'already_attempted_no_rerun', 'previous_status': old['status']}
            print(json.dumps(result, ensure_ascii=False))
            return result
        result = {'date': day, 'started_at_utc': at.isoformat(), 'status': 'started',
                  'collection_invocations': 0, 'actual_orders': 0}
        save(path, result)
        try:
            package = read(app / 'package_manifest.json')
            for name, expected in package['files'].items():
                p = (app / name).resolve()
                assert p.is_relative_to(app.resolve())
                assert hashlib.sha256(p.read_bytes()).hexdigest() == expected, 'Immutable file changed'
            result['protected_files_checked'] = len(package['files'])
            protocol = read(app / 'protocol.json')
            config = read(app / 'deployment_config.json')
            assert config.get('actual_orders_enabled') is False
            result['config_sha256'] = hashlib.sha256((app / 'deployment_config.json').read_bytes()).hexdigest()
            result['status'] = dispatch_gate(at, protocol, config)
            if result['status'] == 'ready':
                result['status'] = 'model_invocation_started'
                result['collection_invocations'] = 1
                save(path, result)
                child = runner([str(app / '.venv/bin/python'), str(LAUNCHER), 'preopen'],
                               capture_output=True, text=True, timeout=100, cwd=app)
                (state / (day + '.stdout.json')).write_text(child.stdout)
                (state / (day + '.stderr.log')).write_text(child.stderr)
                result['exit_code'] = child.returncode
                report = json.loads(child.stdout)
                result['status'] = report.get('status', 'invalid_model_report')
                result['prediction_rows'] = len(report.get('predictions', []))
                result['record'] = report.get('record')
                result['publication'] = report.get('publication')
                result['cloud_log'] = report.get('cloud_log')
                result['source_success_count'] = sum(x.get('ok') is True for x in report.get('sources', []))
                result['source_count'] = len(report.get('sources', []))
        except Exception as exc:
            result['status'] = 'dispatch_failed_or_interrupted'
            result['error_type'] = type(exc).__name__
        result['completed_at_utc'] = dt.datetime.now(dt.timezone.utc).isoformat()
        save(path, result)
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return result


if __name__ == '__main__':
    result = attempt()
    ok = result['status'] in {'skipped_nontrading_day', 'formal_signals_complete', 'existing_formal_record_verified_no_rerun'}
    raise SystemExit(0 if ok else 2)
