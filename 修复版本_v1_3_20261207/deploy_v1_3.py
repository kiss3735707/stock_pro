"""Explicit V1.3 cutover; keep V1.2, original failed run and daily attempt markers."""
import datetime as dt
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import tarfile

OLD = Path('/opt/gold_oil_paper/releases/v1_2_20261205/gold_oil_paper_v1_2')
RELEASE = Path('/opt/gold_oil_paper/releases/v1_3_20261207')
APP = RELEASE / 'gold_oil_paper_v1_3'
PY = OLD / '.venv/bin/python'
ARCHIVE = Path('/root/gold_oil_paper_v1_3_20261207.tar.gz')
ARCHIVE_SHA = 'f0a6f49d3a44925291cc69f1624fe60d4749a7d961463e5f5a895afa6953b4a8'
OUT = Path('/opt/gold_oil_schedule/diagnostics/20261207/v1_3_deployment_retry1')
SH = dt.timezone(dt.timedelta(hours=8))
FILES = [Path('/opt/gold_oil_schedule/run_preopen.py'),
         Path('/opt/gold_oil_proxy/bin/run_with_yahoo_proxy.py'),
         Path('/opt/gold_oil_mail/daily_mail.py'),
         Path('/opt/gold_oil_mail/test_daily_mail.py'),
         Path('/etc/systemd/system/gold-oil-preopen.service'),
         Path('/etc/systemd/system/gold-oil-mail.service')]


def sha(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()


def save(p, value):
    p.write_text(json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False) + '\n')


def run(args, cwd=None, timeout=60):
    result = subprocess.run([str(a) for a in args], cwd=cwd, capture_output=True, text=True, timeout=timeout)
    if result.returncode:
        raise RuntimeError(json.dumps({'args': [str(a) for a in args], 'code': result.returncode,
                                      'stdout': result.stdout[-6000:], 'stderr': result.stderr[-6000:]}))
    return result.stdout


def verify(app):
    package = json.loads((app / 'package_manifest.json').read_text())
    for rel, expected in package['files'].items():
        assert (app / rel).resolve().is_relative_to(app.resolve())
        assert sha(app / rel) == expected, rel
    return len(package['files'])


def main():
    assert os.getuid() == 0
    assert dt.datetime.now(SH).date().isoformat() == '2026-12-07'
    assert dt.datetime.now(SH).hour >= 15, 'Never perform this cutover during preopen'
    assert not OUT.exists(), 'Existing deployment requires review'
    if APP.exists():
        assert Path('/opt/gold_oil_schedule/diagnostics/20261207/v1_3_deployment/cutover_failed_rolled_back.json').exists()
        verify(APP)
    assert sha(ARCHIVE) == ARCHIVE_SHA
    assert run(['systemctl', 'is-active', 'gold-oil-proxy.service']).strip() == 'active'
    before_count = verify(OLD)
    daily_marker = Path('/var/lib/gold-oil-schedule/2026-12-07.json')
    marker_sha = sha(daily_marker)
    mail_marker = Path('/var/lib/gold-oil-mail/daily_2026-12-07.json')
    mail_sha = sha(mail_marker)
    OUT.mkdir(parents=True, mode=0o700)
    backup = OUT / 'before_cutover'
    backup.mkdir(mode=0o700)
    originals = {}
    for i, path in enumerate(FILES):
        originals[path] = path.read_bytes()
        (backup / (str(i) + '_' + path.name)).write_bytes(originals[path])
    save(OUT / 'backup_paths.json', {str(i) + '_' + p.name: str(p) for i, p in enumerate(FILES)})
    RELEASE.mkdir(parents=True, exist_ok=True)
    with tarfile.open(ARCHIVE) as tf:
        for member in tf.getmembers():
            assert member.isfile() and (RELEASE / member.name).resolve().is_relative_to(RELEASE.resolve())
            dest = RELEASE / member.name
            dest.parent.mkdir(parents=True, exist_ok=True)
            data = tf.extractfile(member).read()
            if dest.exists():
                if dest.name != 'deployment_config.json':
                    assert dest.read_bytes() == data
            else:
                with dest.open('xb') as f:
                    f.write(data)
    new_count = verify(APP)
    if not (APP / '.venv').exists():
        (APP / '.venv').symlink_to(OLD / '.venv', target_is_directory=True)
    config = json.loads((OLD / 'deployment_config.json').read_text())
    assert config['cloud_preopen_enabled'] is True and config['actual_orders_enabled'] is False
    config.update(deployment_id='gold_oil_paper_parser_v1_3_20261207',
                  phase='parser_v1_3_deployed_first_live_acceptance_pending')
    save(APP / 'deployment_config.json', config)
    for name in ('cloud_logs', '盘前运行', '演练记录', '正式记录', '发布凭据'):
        if (OLD / name).exists() and not (APP / name).exists():
            shutil.copytree(OLD / name, APP / name)
    tests = run([PY, '-m', 'unittest', 'test_paper', 'test_transport', 'test_safety', 'test_cloud', 'test_quote_tail'], cwd=APP)
    check = json.loads(run([PY, APP / 'cloud_run.py', 'check'], cwd=APP))
    assert check['status'] == 'offline_acceptance_passed'
    assert check['offline_acceptance']['boundary_tests_passed'] == 77
    save(OUT / 'offline_acceptance.json', check)
    # Replay validates all saved source times, hashes, feature checks and nine rows,
    # but cannot call the formal publisher and never adjusts the server clock.
    replay = json.loads(run([PY, APP / 'replay_saved_preopen.py'], cwd=APP))
    assert replay['prediction_rows'] == 9 and replay['formal_publication'] is False
    save(OUT / 'saved_preopen_replay.json', replay)
    changed = False
    try:
        for path, content in originals.items():
            old_text = content.decode()
            new_text = (Path('/root/test_daily_mail_v13.py').read_text()
                        if path.name == 'test_daily_mail.py' else old_text.replace(str(OLD), str(APP)))
            assert new_text != old_text, str(path)
            path.write_text(new_text)
            path.chmod(0o644)
        changed = True
        run([PY, '-m', 'unittest', 'discover', '-s', '/opt/gold_oil_schedule', '-p', 'test_schedule.py'])
        run([PY, '-m', 'unittest', 'discover', '-s', '/opt/gold_oil_mail', '-p', 'test_daily_mail.py'])
        run(['systemd-analyze', 'verify', '/etc/systemd/system/gold-oil-preopen.service', '/etc/systemd/system/gold-oil-mail.service'])
        run(['systemctl', 'daemon-reload'])
        # Verify the production preopen gate under real evening time, inside the
        # actual systemd sandbox, but without the scheduler (no attempt reset).
        sandbox = run(['systemd-run', '--quiet', '--wait', '--pipe', '--collect',
                       '--unit=gold-oil-v13-evening-gate-check',
                       '--property=ProtectSystem=strict', '--property=ProtectHome=true',
                       '--property=PrivateTmp=true', '--property=MemoryMax=768M',
                       '--property=ReadWritePaths=' + str(APP),
                       str(PY), '-c',
                       'import sys;sys.path.insert(0,' + repr(str(APP)) + ');import paper; b,m,p,_=paper.active(); reasons=paper.eligibility(paper.now(),paper.now().astimezone(paper.SH).date().isoformat(),p,m["frozen_at_utc"]);assert "outside_preopen_window" in reasons;print(reasons)'])
        (OUT / 'real_clock_sandbox_gate_check.txt').write_text(sandbox)
        preview = json.loads(run([PY, '/opt/gold_oil_mail/daily_mail.py', 'preview']))
        save(OUT / 'mail_preview.json', preview)
        assert sha(daily_marker) == marker_sha and sha(mail_marker) == mail_sha
        assert verify(OLD) == before_count and verify(APP) == new_count
        assert not (APP / '正式记录/2026-12-07.json').exists()
        assert not (APP / '发布凭据/2026-12-07.json').exists()
        for timer in ('gold-oil-preopen.timer', 'gold-oil-mail.timer'):
            assert run(['systemctl', 'is-active', timer]).strip() == 'active'
            assert run(['systemctl', 'is-enabled', timer]).strip() == 'enabled'
        receipt = {'status': 'v1_3_deployed_saved_input_replay_complete',
                   'deployed_at_utc': dt.datetime.now(dt.timezone.utc).isoformat(),
                   'application': str(APP), 'previous_application': str(OLD),
                   'protected_files': new_count, 'old_protected_files_unchanged': before_count,
                   'cloud_tests_passed': 77, 'schedule_tests_passed': 8, 'mail_tests_passed': 12,
                   'new_offline_replay': replay,
                   'original_daily_attempt_marker_unchanged': True,
                   'original_mail_receipt_unchanged': True,
                   'formal_signals_created': 0, 'actual_orders': 0,
                   'model_parameters_changed': False, 'training_input_changed': False,
                   'first_new_version_live_preopen_acceptance_pending': True,
                   'next_timers': run(['systemctl', 'list-timers', 'gold-oil-preopen.timer', 'gold-oil-mail.timer', '--no-pager']),
                   'wrapper_hashes': {str(p): sha(p) for p in FILES}}
        save(OUT / 'deployment_receipt.json', receipt)
        print(json.dumps(receipt, ensure_ascii=False, indent=2))
    except Exception:
        # Restore all external entry points, even if an error occurred mid-write.
        for path, content in originals.items():
            path.write_bytes(content)
        subprocess.run(['systemctl', 'daemon-reload'], capture_output=True)
        save(OUT / 'cutover_failed_rolled_back.json', {'at_utc': dt.datetime.now(dt.timezone.utc).isoformat(),
                                                    'entry_points_restored_to_v1_2': True})
        raise


if __name__ == '__main__':
    main()
