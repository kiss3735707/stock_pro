"""Enable only the email timer after an accepted test; export safe evidence."""
import datetime as dt
import hashlib
import json
from pathlib import Path
import stat
import subprocess
import tarfile

APP = Path('/opt/gold_oil_paper/releases/v1_2_20261205/gold_oil_paper_v1_2')
STATE = Path('/var/lib/gold-oil-mail')
OUT = Path('/opt/gold_oil_mail')


def read(p):
    return json.loads(p.read_text())


def sha(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()


def run(args):
    result = subprocess.run(args, capture_output=True, text=True, timeout=30)
    assert result.returncode == 0, args[0] + ' failed; details withheld'
    return result.stdout.strip()


package = read(APP / 'package_manifest.json')
for relative, expected in package['files'].items():
    assert sha(APP / relative) == expected, relative
config = read(APP / 'deployment_config.json')
assert config['cloud_preopen_enabled'] is False
assert config['first_formal_date'] is None
assert config['actual_orders_enabled'] is False
tests = [read(p) for p in sorted(STATE.glob('test_*.json'))]
assert tests and tests[-1]['status'] == 'smtp_server_accepted_inbox_delivery_unverified'
for name in ('config.json', 'smtp_password'):
    assert stat.S_IMODE((Path('/etc/gold-oil-mail') / name).stat().st_mode) == 0o600
run(['systemd-analyze', 'verify', '/etc/systemd/system/gold-oil-mail.service', '/etc/systemd/system/gold-oil-mail.timer'])
run(['systemctl', 'enable', '--now', 'gold-oil-mail.timer'])
summary = {'commissioned_at_utc': dt.datetime.now(dt.timezone.utc).isoformat(),
           'timer_active': run(['systemctl', 'is-active', 'gold-oil-mail.timer']),
           'timer_enabled': run(['systemctl', 'is-enabled', 'gold-oil-mail.timer']),
           'timer_properties': run(['systemctl', 'show', 'gold-oil-mail.timer', '--property=NextElapseUSecRealtime,LastTriggerUSec,TimersCalendar']),
           'test_mail': tests[-1], 'daily_schedule': 'Every day 09:12 Asia/Shanghai',
           'sender': 'zhaohd13@163.com', 'recipient': '635690160@qq.com',
           'smtp_transport': 'smtp.163.com:465 TLS', 'tests_passed': 11,
           'systemd_readonly_preview_passed': True, 'protected_files_checked': len(package['files']),
           'cloud_preopen_enabled': config['cloud_preopen_enabled'],
           'first_formal_date': config['first_formal_date'], 'actual_orders_enabled': config['actual_orders_enabled'],
           'formal_records': len(list((APP / '正式记录').glob('*.json'))),
           'publication_receipts': len(list((APP / '发布凭据').glob('*.json'))),
           'script_sha256': sha(OUT / 'daily_mail.py'), 'email_only_timer': True,
           'note': 'Timer reads reports and sends mail; it does not run collection or predictions. SMTP accepted does not prove inbox delivery.'}
receipt = STATE / 'commissioning_receipt.json'
receipt.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + '\n')
archive_path = OUT / 'mail_evidence_20261205.tar.gz'
assert not archive_path.exists()
with tarfile.open(archive_path, 'w:gz') as archive:
    for name in ('commissioning_receipt.json', 'installation_receipt.json'):
        archive.add(STATE / name, arcname=name)
    for p in sorted(STATE.glob('test_*.json')):
        archive.add(p, arcname='test_receipts/' + p.name)
    archive.add(STATE / 'preview', arcname='preview')
    for name in ('gold-oil-mail.service', 'gold-oil-mail.timer'):
        archive.add(Path('/etc/systemd/system') / name, arcname=name)
result = {'commissioning': summary, 'archive': str(archive_path), 'archive_sha256': sha(archive_path),
          'archive_bytes': archive_path.stat().st_size}
(OUT / 'mail_evidence_receipt.json').write_text(json.dumps(result, ensure_ascii=False, indent=2) + '\n')
print(json.dumps(result, ensure_ascii=False, indent=2))
