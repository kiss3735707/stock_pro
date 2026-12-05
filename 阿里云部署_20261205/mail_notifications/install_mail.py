"""Stage the notification service and preview; enable only after SMTP test acceptance."""
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess

STAGE = Path('/root/gold_oil_mail_staging_20261205')
ROOT = Path('/opt/gold_oil_mail')
CONFIG = Path('/etc/gold-oil-mail')
STATE = Path('/var/lib/gold-oil-mail')
APP = Path('/opt/gold_oil_paper/releases/v1_2_20261205/gold_oil_paper_v1_2')
PYTHON = str(APP / '.venv/bin/python')


def run(args):
    result = subprocess.run(args, capture_output=True, text=True, timeout=60)
    if result.returncode:
        raise RuntimeError('Notification setup step failed: ' + args[0])
    return result.stdout.strip()


assert os.getuid() == 0
assert not CONFIG.exists() and not ROOT.exists(), 'Existing notification deployment needs review'
ROOT.mkdir(mode=0o755)
STATE.mkdir(mode=0o700)
CONFIG.mkdir(mode=0o700)
for name in ('daily_mail.py', 'test_daily_mail.py'):
    shutil.copyfile(STAGE / name, ROOT / name)
    (ROOT / name).chmod(0o644)
for name in ('config.json', 'smtp_password'):
    fd = os.open(CONFIG / name, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    with os.fdopen(fd, 'wb') as f:
        f.write((STAGE / name).read_bytes())
    (STAGE / name).unlink()
run([PYTHON, '-m', 'unittest', 'discover', '-s', str(ROOT), '-p', 'test_daily_mail.py'])
service = '''[Unit]
Description=Daily gold oil research email report (read only)
Wants=network-online.target
After=network-online.target

[Service]
Type=oneshot
ExecStart=/opt/gold_oil_paper/releases/v1_2_20261205/gold_oil_paper_v1_2/.venv/bin/python /opt/gold_oil_mail/daily_mail.py send
TimeoutStartSec=120
UMask=0077
NoNewPrivileges=true
CapabilityBoundingSet=
PrivateTmp=true
PrivateDevices=true
ProtectHome=true
ProtectSystem=strict
ReadOnlyPaths=/opt/gold_oil_paper
ReadWritePaths=/var/lib/gold-oil-mail
ProtectKernelTunables=true
ProtectKernelModules=true
ProtectControlGroups=true
RestrictSUIDSGID=true
RestrictAddressFamilies=AF_UNIX AF_INET AF_INET6
MemoryMax=256M
'''
timer = '''[Unit]
Description=Gold oil email report at 09:12 Beijing time every day

[Timer]
OnCalendar=*-*-* 09:12:00 Asia/Shanghai
AccuracySec=15s
RandomizedDelaySec=0
Persistent=true
Unit=gold-oil-mail.service

[Install]
WantedBy=timers.target
'''
for name, text in [('gold-oil-mail.service', service), ('gold-oil-mail.timer', timer)]:
    path = Path('/etc/systemd/system') / name
    assert not path.exists()
    path.write_text(text)
    path.chmod(0o644)
run(['systemctl', 'daemon-reload'])
preview = run([PYTHON, str(ROOT / 'daily_mail.py'), 'preview'])
receipt = {'status': 'installed_preview_ready_timer_not_enabled', 'preview': json.loads(preview),
           'script_sha256': hashlib.sha256((ROOT / 'daily_mail.py').read_bytes()).hexdigest(),
           'email_schedule': 'daily 09:12 Asia/Shanghai', 'model_schedule_created': False,
           'formal_preopen_enabled': False, 'test_message_sent': False}
(STATE / 'installation_receipt.json').write_text(json.dumps(receipt, ensure_ascii=False, indent=2) + '\n')
print(json.dumps(receipt, ensure_ascii=False, indent=2))
