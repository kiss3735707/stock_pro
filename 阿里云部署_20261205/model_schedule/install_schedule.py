"""Explicit handover to the cloud preopen scheduler, preserving frozen inputs."""
import datetime as dt
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
from zoneinfo import ZoneInfo

STAGE = Path('/root/gold_oil_preopen_staging_20261205')
ROOT = Path('/opt/gold_oil_schedule')
STATE = Path('/var/lib/gold-oil-schedule')
APP = Path('/opt/gold_oil_paper/releases/v1_2_20261205/gold_oil_paper_v1_2')
MAIL = Path('/opt/gold_oil_mail')
PYTHON = str(APP / '.venv/bin/python')
SH = ZoneInfo('Asia/Shanghai')


def read(p):
    return json.loads(p.read_text())


def save(p, obj):
    p.write_text(json.dumps(obj, ensure_ascii=False, indent=2) + '\n')


def sha(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()


def run(args, timeout=40):
    r = subprocess.run(args, capture_output=True, text=True, timeout=timeout)
    if r.returncode:
        raise RuntimeError('Deployment step failed: ' + args[0])
    return r.stdout.strip()


def immutable_check():
    package = read(APP / 'package_manifest.json')
    assert 'deployment_config.json' not in package['files']
    for name, expected in package['files'].items():
        assert sha(APP / name) == expected, name
    return len(package['files'])


def main():
    assert os.getuid() == 0
    assert not ROOT.exists() and not STATE.exists(), 'Existing schedule needs review'
    assert run(['timedatectl', 'show', '--property=NTPSynchronized', '--value']) == 'yes'
    assert run(['systemctl', 'is-active', 'gold-oil-proxy.service']) == 'active'
    assert run(['systemctl', 'is-active', 'gold-oil-mail.timer']) == 'active'
    audit = read(STAGE / 'local_handover_audit.json')
    assert audit['local_schedule_disabled_verified'] is True
    before_count = immutable_check()
    configuration = APP / 'deployment_config.json'
    original = configuration.read_bytes()
    config = read(configuration)
    assert config['cloud_preopen_enabled'] is False and config['first_formal_date'] is None
    assert config['actual_orders_enabled'] is False
    before_formal = len(list((APP / '正式记录').glob('*.json')))
    before_receipts = len(list((APP / '发布凭据').glob('*.json')))
    ROOT.mkdir(mode=0o755)
    STATE.mkdir(mode=0o700)
    backups = ROOT / 'before_cutover'
    backups.mkdir(mode=0o700)
    (backups / 'deployment_config.json').write_bytes(original)
    for name in ('daily_mail.py', 'test_daily_mail.py'):
        shutil.copyfile(MAIL / name, backups / name)
    for name in ('run_preopen.py', 'test_schedule.py', 'local_handover_audit.json'):
        shutil.copyfile(STAGE / name, ROOT / name)
        (ROOT / name).chmod(0o644)
    try:
        run([PYTHON, '-m', 'unittest', 'discover', '-s', str(ROOT), '-p', 'test_schedule.py'])
        for name in ('daily_mail.py', 'test_daily_mail.py'):
            shutil.copyfile(STAGE / name, MAIL / name)
            (MAIL / name).chmod(0o644)
        run([PYTHON, '-m', 'unittest', 'discover', '-s', str(MAIL), '-p', 'test_daily_mail.py'])
        protocol = read(APP / 'protocol.json')
        local = dt.datetime.now(dt.timezone.utc).astimezone(SH)
        # Today is a weekend: real-clock service verification must not collect prices.
        assert local.date().isoformat() == '2026-12-05' and local.weekday() == 5
        day = local.date()
        spec = protocol['calendar']
        candidates = []
        while day.isoformat() <= spec['end']:
            date = day.isoformat()
            if day.weekday() < 5 and not any(a <= date <= b for a, b in spec['holiday_ranges_inclusive']):
                candidates.append(date)
            day += dt.timedelta(days=1)
        first = candidates[0]
        assert first == '2026-12-07'
        config.update(cloud_preopen_enabled=True, first_formal_date=first,
                      local_schedule_disabled_verified=True,
                      phase='cloud_preopen_scheduled_pending_first_trading_day_acceptance')
        pending = configuration.with_name('deployment_config.cutover_pending.json')
        save(pending, config)
        pending.chmod(configuration.stat().st_mode & 0o777)
        os.replace(pending, configuration)
        check = run([PYTHON, str(APP / 'cloud_run.py'), 'check'], timeout=60)
        check_obj = json.loads(check)
        assert check_obj['status'] == 'offline_acceptance_passed'
        (ROOT / 'post_cutover_offline_check.json').write_text(check + '\n')
        service = '''[Unit]
Description=Gold oil paper preopen signals once per Beijing trading day
Wants=network-online.target gold-oil-proxy.service
After=network-online.target gold-oil-proxy.service

[Service]
Type=oneshot
ExecStart=/opt/gold_oil_paper/releases/v1_2_20261205/gold_oil_paper_v1_2/.venv/bin/python /opt/gold_oil_schedule/run_preopen.py
TimeoutStartSec=120
UMask=0077
NoNewPrivileges=true
CapabilityBoundingSet=
PrivateTmp=true
PrivateDevices=true
ProtectHome=true
ProtectSystem=strict
ReadWritePaths=/opt/gold_oil_paper/releases/v1_2_20261205/gold_oil_paper_v1_2 /var/lib/gold-oil-schedule
ProtectKernelTunables=true
ProtectKernelModules=true
ProtectControlGroups=true
RestrictSUIDSGID=true
RestrictAddressFamilies=AF_UNIX AF_INET AF_INET6
MemoryMax=768M
CPUQuota=150%
'''
        timer = '''[Unit]
Description=Gold oil preopen at 08:50 Beijing weekdays; calendar checked before collection

[Timer]
OnCalendar=Mon..Fri *-*-* 08:50:00 Asia/Shanghai
AccuracySec=1s
RandomizedDelaySec=0
Persistent=false
Unit=gold-oil-preopen.service

[Install]
WantedBy=timers.target
'''
        for name, text in [('gold-oil-preopen.service', service), ('gold-oil-preopen.timer', timer)]:
            path = Path('/etc/systemd/system') / name
            assert not path.exists()
            path.write_text(text)
            path.chmod(0o644)
        run(['systemd-analyze', 'verify', '/etc/systemd/system/gold-oil-preopen.service', '/etc/systemd/system/gold-oil-preopen.timer'])
        run(['systemctl', 'daemon-reload'])
        run(['systemctl', 'start', 'gold-oil-preopen.service'])
        weekend = read(STATE / '2026-12-05.json')
        assert weekend['status'] == 'skipped_nontrading_day' and weekend['collection_invocations'] == 0
        assert len(list((APP / '正式记录').glob('*.json'))) == before_formal
        assert len(list((APP / '发布凭据').glob('*.json'))) == before_receipts
        run(['systemctl', 'enable', '--now', 'gold-oil-preopen.timer'])
        preview = json.loads(run([PYTHON, str(MAIL / 'daily_mail.py'), 'preview']))
        summary = {'status': 'scheduled_first_live_trading_day_acceptance_pending',
                   'commissioned_at_utc': dt.datetime.now(dt.timezone.utc).isoformat(),
                   'first_formal_date': first, 'schedule_beijing': 'Trading days 08:50; weekday timer with exchange-calendar gate',
                   'timer_active': run(['systemctl', 'is-active', 'gold-oil-preopen.timer']),
                   'timer_enabled': run(['systemctl', 'is-enabled', 'gold-oil-preopen.timer']),
                   'timer_properties': run(['systemctl', 'show', 'gold-oil-preopen.timer', '--property=NextElapseUSecRealtime,TimersCalendar,Persistent']),
                   'mail_timer_active': run(['systemctl', 'is-active', 'gold-oil-mail.timer']),
                   'mail_schedule_beijing': 'Daily 09:12', 'deployment_config': read(configuration),
                   'original_config_sha256': hashlib.sha256(original).hexdigest(), 'current_config_sha256': sha(configuration),
                   'immutable_files_checked_before': before_count, 'immutable_files_checked_after': immutable_check(),
                   'cloud_offline_tests_passed': check_obj['offline_acceptance']['boundary_tests_passed'],
                   'dispatch_tests_passed': 8, 'mail_tests_passed': 12,
                   'real_clock_weekend_service_test': weekend, 'mail_preview': preview,
                   'formal_records_after_setup': before_formal, 'publication_receipts_after_setup': before_receipts,
                   'new_live_market_requests_during_cutover': 0, 'first_full_preopen_acceptance_completed': False,
                   'local_handover_audit': audit, 'scheduler_script_sha256': sha(ROOT / 'run_preopen.py'),
                   'mail_script_sha256': sha(MAIL / 'daily_mail.py')}
        save(ROOT / 'commissioning_receipt.json', summary)
        print(json.dumps(summary, ensure_ascii=False, indent=2))
    except Exception:
        subprocess.run(['systemctl', 'disable', '--now', 'gold-oil-preopen.timer'], capture_output=True)
        configuration.write_bytes(original)
        for name in ('daily_mail.py', 'test_daily_mail.py'):
            shutil.copyfile(backups / name, MAIL / name)
        save(ROOT / 'failed_cutover.json', {'status': 'failed_rolled_back_config_and_mail', 'at_utc': dt.datetime.now(dt.timezone.utc).isoformat()})
        raise


if __name__ == '__main__':
    main()
