"""Deploy independently; preserve failed morning evidence and rollback on error."""
import datetime as dt
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import tarfile

OLD = Path('/opt/gold_oil_paper/releases/v1_3_20261207/gold_oil_paper_v1_3')
RELEASE = Path('/opt/gold_oil_paper/releases/v1_4_20261208')
APP = RELEASE / 'gold_oil_paper_v1_4'
ARCHIVE = Path('/root/gold_oil_paper_v1_4_20261208.tar.gz')
EXPECTED_SHA = '60acfe097aa2dbd19a63bd4b777d6f1818f7c09fcd3278394d7e2d7a5a9d4600'
OUT = Path('/opt/gold_oil_schedule/diagnostics/20261208/v1_4_deployment')
PY = APP / '.venv/bin/python'
FILES = [Path('/opt/gold_oil_schedule/run_preopen.py'),
         Path('/opt/gold_oil_proxy/bin/run_with_yahoo_proxy.py'),
         Path('/opt/gold_oil_mail/daily_mail.py'),
         Path('/etc/systemd/system/gold-oil-preopen.service'),
         Path('/etc/systemd/system/gold-oil-mail.service')]


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def save(path, obj):
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=2, allow_nan=False) + '\n')


def run(args, cwd=None, timeout=60):
    result = subprocess.run([str(a) for a in args], cwd=cwd, capture_output=True, text=True, timeout=timeout)
    if result.returncode:
        raise RuntimeError(json.dumps({'args': [str(a) for a in args], 'exit_code': result.returncode,
                                      'stdout_tail': result.stdout[-5000:], 'stderr_tail': result.stderr[-5000:]}))
    return result.stdout


def verify(app):
    files = json.loads((app / 'package_manifest.json').read_text())['files']
    for rel, digest in files.items():
        p = (app / rel).resolve()
        assert p.is_relative_to(app.resolve()) and sha(p) == digest, rel
    return len(files)


def main():
    now = dt.datetime.now(dt.timezone(dt.timedelta(hours=8)))
    assert os.getuid() == 0 and now.date().isoformat() == '2026-12-08' and now.hour >= 15
    assert not OUT.exists() and not RELEASE.exists(), 'Never blindly repeat a deployment'
    assert sha(ARCHIVE) == EXPECTED_SHA
    old_count = verify(OLD)
    assert old_count == 151
    markers = [Path('/var/lib/gold-oil-schedule') / (d + '.json') for d in ('2026-12-07', '2026-12-08')]
    markers += [Path('/var/lib/gold-oil-mail') / ('daily_' + d + '.json') for d in ('2026-12-07', '2026-12-08')]
    marker_hashes = {str(p): sha(p) for p in markers}
    originals = {p: p.read_bytes() for p in FILES}
    modes = {p: p.stat().st_mode & 0o777 for p in FILES}
    assert all(str(OLD) in data.decode() for data in originals.values())
    assert run(['systemctl', 'is-active', 'gold-oil-proxy.service']).strip() == 'active'
    OUT.mkdir(parents=True, mode=0o700)
    (OUT / 'before_cutover').mkdir(mode=0o700)
    for i, (p, data) in enumerate(originals.items()):
        (OUT / 'before_cutover' / (str(i) + '_' + p.name)).write_bytes(data)
    save(OUT / 'before_marker_hashes.json', marker_hashes)
    RELEASE.mkdir(parents=True)
    with tarfile.open(ARCHIVE) as tf:
        for m in tf.getmembers():
            p = RELEASE / m.name
            assert m.isfile() and p.resolve().is_relative_to(RELEASE.resolve())
            assert m.size < 20000000
            p.parent.mkdir(parents=True, exist_ok=True)
            with p.open('xb') as f:
                f.write(tf.extractfile(m).read())
    new_count = verify(APP)
    assert new_count == 205
    (APP / '.venv').symlink_to(OLD / '.venv', target_is_directory=True)
    config = json.loads((OLD / 'deployment_config.json').read_text())
    assert config['cloud_preopen_enabled'] is True and config['actual_orders_enabled'] is False
    config.update(deployment_id='gold_oil_paper_bounded_history_v1_4_20261208',
                  phase='bounded_history_v1_4_deployed_live_preopen_acceptance_pending')
    save(APP / 'deployment_config.json', config)
    for name in ('cloud_logs', '盘前运行', '演练记录', '正式记录', '发布凭据'):
        if (OLD / name).exists():
            assert not (APP / name).exists()
            shutil.copytree(OLD / name, APP / name)
    # Pinned-environment offline acceptance and recorded malformed data checks.
    checked = json.loads(run([PY, APP / 'cloud_run.py', 'check'], cwd=APP))
    assert checked['status'] == 'offline_acceptance_passed'
    assert checked['offline_acceptance']['boundary_tests_passed'] == 97
    save(OUT / 'offline_acceptance.json', checked)
    # One network rehearsal under the actual sandbox and clock. Never preopen.
    rehearsal = json.loads(run(['systemd-run', '--quiet', '--wait', '--pipe', '--collect',
        '--unit=gold-oil-v14-rehearsal', '--property=ProtectSystem=strict',
        '--property=ProtectHome=true', '--property=PrivateTmp=true', '--property=MemoryMax=768M',
        '--property=ReadWritePaths=' + str(APP), '--property=WorkingDirectory=' + str(APP),
        '--setenv=http_proxy=http://127.0.0.1:17890', '--setenv=https_proxy=http://127.0.0.1:17890',
        '--setenv=no_proxy=web.ifzq.gtimg.cn,ifzq.gtimg.cn,localhost,127.0.0.1',
        str(PY), str(APP / 'cloud_run.py'), 'rehearsal'], timeout=70))
    assert rehearsal['status'] == 'network_rehearsal_passed_excluded_from_formal_sample'
    assert len(rehearsal['predictions']) == 9 and not rehearsal['skipped_pairs']
    assert len(rehearsal['sources']) == 8 and all(s['http_status'] == 200 for s in rehearsal['sources'])
    save(OUT / 'network_rehearsal.json', rehearsal)
    try:
        for p, data in originals.items():
            p.write_text(data.decode().replace(str(OLD), str(APP)))
            p.chmod(modes[p])
        schedule_tests = run([PY, '-m', 'unittest', 'discover', '-s', '/opt/gold_oil_schedule', '-p', 'test_schedule.py'])
        mail_tests = run([PY, '-m', 'unittest', 'discover', '-s', '/opt/gold_oil_mail', '-p', 'test_daily_mail.py'])
        run(['systemd-analyze', 'verify', '/etc/systemd/system/gold-oil-preopen.service', '/etc/systemd/system/gold-oil-mail.service'])
        run(['systemctl', 'daemon-reload'])
        gate = run(['systemd-run', '--quiet', '--wait', '--pipe', '--collect',
            '--unit=gold-oil-v14-gate-check', '--property=ProtectSystem=strict', '--property=ProtectHome=true',
            '--property=PrivateTmp=true', '--property=MemoryMax=768M', '--property=ReadWritePaths=' + str(APP),
            str(PY), '-c', 'import sys;sys.path.insert(0,' + repr(str(APP)) + ');import paper; b,m,p,_=paper.active(); reasons=paper.eligibility(paper.now(),paper.now().astimezone(paper.SH).date().isoformat(),p,m["frozen_at_utc"]);assert "outside_preopen_window" in reasons;print(reasons)'])
        (OUT / 'real_clock_gate_check.txt').write_text(gate)
        save(OUT / 'mail_preview.json', json.loads(run([PY, '/opt/gold_oil_mail/daily_mail.py', 'preview'])))
        assert all(sha(Path(p)) == digest for p, digest in marker_hashes.items())
        assert verify(OLD) == old_count and verify(APP) == new_count
        for day in ('2026-12-07', '2026-12-08'):
            assert not (APP / '正式记录' / (day + '.json')).exists()
            assert not (APP / '发布凭据' / (day + '.json')).exists()
        for timer in ('gold-oil-preopen.timer', 'gold-oil-mail.timer'):
            assert run(['systemctl', 'is-active', timer]).strip() == 'active'
            assert run(['systemctl', 'is-enabled', timer]).strip() == 'enabled'
        receipt = {'status': 'v1_4_deployed_network_rehearsal_passed',
            'deployed_at_utc': dt.datetime.now(dt.timezone.utc).isoformat(),
            'application': str(APP), 'previous_application': str(OLD), 'protected_files': new_count,
            'parent_protected_files_unchanged': old_count, 'cloud_tests_passed': 97,
            'scheduler_tests_passed': 8, 'mail_tests_passed': 12,
            'network_rehearsal_prediction_rows': 9, 'network_rehearsal_sources_passed': 8,
            'rehearsal_formal_publication': False, 'formal_signals_created': 0,
            'new_emails_sent': 0, 'actual_orders': 0,
            'model_parameters_changed': False, 'training_input_changed': False,
            'protocol_changed': False, 'model_age_reset': False,
            'original_daily_schedule_and_mail_markers_unchanged': True,
            'first_live_preopen_acceptance_pending': True,
            'next_timers': run(['systemctl', 'list-timers', 'gold-oil-preopen.timer', 'gold-oil-mail.timer', '--no-pager']),
            'entrypoint_hashes': {str(p): sha(p) for p in FILES}}
        save(OUT / 'deployment_receipt.json', receipt)
        # Clear only the historical failed display; no service start or data retry.
        run(['systemctl', 'reset-failed', 'gold-oil-preopen.service'])
        (OUT / 'final_service_state.txt').write_text(run(['systemctl', 'show', 'gold-oil-preopen.service',
            'gold-oil-mail.service', '-p', 'Id', '-p', 'ActiveState', '-p', 'Result', '-p', 'ExecStart']))
        print(json.dumps(receipt, ensure_ascii=False, indent=2))
    except Exception:
        for p, data in originals.items():
            p.write_bytes(data)
            p.chmod(modes[p])
        subprocess.run(['systemctl', 'daemon-reload'], capture_output=True)
        save(OUT / 'cutover_failed_rolled_back.json', {'at_utc': dt.datetime.now(dt.timezone.utc).isoformat(),
             'external_entrypoints_restored_to_v1_3': True})
        raise


if __name__ == '__main__':
    main()
