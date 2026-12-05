"""Cloud launcher: offline/rehearsal first; explicit configuration at cutover."""
import argparse
import contextlib
import fcntl
import io
import json
import os
import platform
from pathlib import Path

import paper
import cloud_check

ROOT = Path(__file__).resolve().parent

def validate_today(date):
    records = {r['target_date']: (r, p) for r, p in paper.formal_records()}
    assert date in records, 'Formal record and valid receipt are required'
    record, protocol = records[date]
    complete = paper.completeness(record, protocol)
    return {
        'formal_record_exists_and_valid': True, 'prediction_rows': len(record['predictions']),
        'all_expected_pair_horizons_present': complete['all_expected_pair_horizons_present'],
        'skipped_pairs': record['skipped_pairs'],
        'note': 'A published empty or partial record is not a complete successful signal run.',
    }

def launch(mode):
    ROOT.joinpath('cloud_logs').mkdir(exist_ok=True)
    # OS advisory lock is released by the kernel after crash. No stale lock deletion is needed.
    with (ROOT / 'cloud_logs/runner.lock').open('a') as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise RuntimeError('Another cloud invocation is still running')
        at = paper.now()
        date = at.astimezone(paper.SH).date().isoformat()
        config = paper.read(ROOT / 'deployment_config.json')
        report = {
            'mode': mode, 'started_at_utc': at.isoformat(), 'actual_beijing_date': date,
            'deployment_id': config['deployment_id'], 'config_sha256': paper.sha(ROOT / 'deployment_config.json'),
            'platform': platform.platform(), 'status': 'started', 'actual_orders': 0,
        }
        output = io.StringIO()
        exit_code = 0
        try:
            report['offline_acceptance'] = cloud_check.check()
            if mode == 'check':
                report['status'] = 'offline_acceptance_passed'
            else:
                if mode == 'preopen':
                    assert config['cloud_preopen_enabled'] is True, 'Cloud formal execution has not been enabled'
                    assert config['local_schedule_disabled_verified'] is True, 'Verify local scheduler handover before enabling cloud'
                    assert config['first_formal_date'] and date >= config['first_formal_date'], 'Before explicit cloud cutover date'
                    rec = ROOT / '正式记录' / (date + '.json')
                    receipt = ROOT / '发布凭据' / (date + '.json')
                    if rec.exists() or receipt.exists():
                        assert rec.exists() and receipt.exists(), 'Partial publication exists; inspect instead of repairing automatically'
                        report['publication'] = validate_today(date)
                        report['status'] = 'existing_formal_record_verified_no_rerun'
                        paper.save(ROOT / 'cloud_logs' / (at.strftime('%Y%m%dT%H%M%S%fZ') + '.json'), report)
                        print(json.dumps(report, ensure_ascii=False, indent=2))
                        return 0 if report['publication']['all_expected_pair_horizons_present'] else 2
                parent = ROOT / ('演练记录' if mode == 'rehearsal' else '盘前运行')
                before = set(parent.glob('*/record.json'))
                with contextlib.redirect_stdout(output):
                    report['inner_exit_code'] = paper.run(mode)
                created = set(parent.glob('*/record.json')) - before
                assert len(created) == 1, 'Expected exactly one new actual run record'
                record_path = created.pop()
                record = paper.read(record_path)
                report['record'] = str(record_path.relative_to(ROOT))
                report['skipped_pairs'] = record['skipped_pairs']
                report['predictions'] = record['predictions']
                report['input_diagnostics'] = record.get('input_diagnostics', {})
                if (record_path.parent / 'sources.json').exists():
                    report['sources'] = paper.read(record_path.parent / 'sources.json')
                if (record_path.parent / 'publication_result.json').exists():
                    report['publication_result'] = paper.read(record_path.parent / 'publication_result.json')
                if mode == 'rehearsal':
                    assert record['mode'] == 'rehearsal'
                    try:
                        paper.completeness(record, paper.active()[2])
                        paper.validate_sources(record, paper.active()[2], record_path.parent)
                        passed = True
                    except Exception as exc:
                        passed = False
                        report['acceptance_error'] = f'{type(exc).__name__}: {exc}'
                    report['status'] = 'network_rehearsal_passed_excluded_from_formal_sample' if passed else 'network_rehearsal_incomplete'
                    exit_code = 0 if passed else 2
                else:
                    if not (ROOT / '正式记录' / (date + '.json')).exists() or not (ROOT / '发布凭据' / (date + '.json')).exists():
                        passed = False
                        report['status'] = 'formal_not_published'
                    else:
                        report['publication'] = validate_today(date)
                        passed = report['publication']['all_expected_pair_horizons_present']
                        report['status'] = 'formal_signals_complete' if passed else 'formal_integrity_failed'
                    exit_code = 0 if passed else 2
        except Exception as exc:
            report['status'] = 'failed_or_blocked'
            report['error'] = f'{type(exc).__name__}: {exc}'
            exit_code = 2
        report['stdout'] = output.getvalue()
        report['completed_at_utc'] = paper.now().isoformat()
        path = ROOT / 'cloud_logs' / (at.strftime('%Y%m%dT%H%M%S%fZ') + '.json')
        paper.save(path, report)
        report['cloud_log'] = str(path)
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return exit_code

if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('mode', choices=['check', 'rehearsal', 'preopen'])
    raise SystemExit(launch(parser.parse_args().mode))
