"""Validate, back up and activate a new fixed proxy node; rollback on failed probe."""
import datetime as dt
import hashlib
import json
import os
from pathlib import Path
import pwd
import shutil
import subprocess

STAGE = Path('/root/gold_oil_proxy_subscription2_20261205')
CONF = Path('/etc/gold-oil-proxy/config.yaml')
OUT = Path('/opt/gold_oil_proxy/evidence_20261205_transport002')
PYTHON = '/opt/gold_oil_paper/releases/v1_2_20261205/gold_oil_paper_v1_2/.venv/bin/python'
HELPER = '/opt/gold_oil_proxy/proxy_acceptance_subscription2.py'
EXPECTED_OLD = '31ca37eb99086b85a56a7c1202466a97b25f3c78777fbd8729db234d34505858'
EXPECTED_NEW = '0cabbbd1070e87d85e90f4025226c923358f7e1d9457bfa215ba7519755cd74e'


def digest(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()


def command(args, timeout=35):
    return subprocess.run(args, capture_output=True, text=True, timeout=timeout)


def replace_config(source):
    temp = CONF.with_name('config.yaml.pending-subscription2')
    assert not temp.exists()
    fd = os.open(temp, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    with os.fdopen(fd, 'wb') as f:
        f.write(source.read_bytes())
        f.flush()
        os.fsync(f.fileno())
    os.chown(temp, 0, pwd.getpwnam('gold-oil-proxy').pw_gid)
    temp.chmod(0o640)
    os.replace(temp, CONF)


def main():
    assert digest(CONF) == EXPECTED_OLD, 'Existing config changed; stop'
    new = STAGE / 'config.yaml'
    assert digest(new) == EXPECTED_NEW, 'Uploaded config hash mismatch'
    OUT.mkdir(parents=True, exist_ok=False)
    receipt = {'started_at_utc': dt.datetime.now(dt.timezone.utc).isoformat(),
               'old_config_sha256': EXPECTED_OLD, 'new_config_sha256': EXPECTED_NEW,
               'subscription_refresh_enabled': False, 'automatic_switching': False,
               'rollback_performed': False, 'status': 'started'}
    backup_dir = Path('/etc/gold-oil-proxy/backups/subscription2_20261205')
    backup_dir.mkdir(parents=True, mode=0o700, exist_ok=False)
    backup_dir.chmod(0o700)
    backup = backup_dir / 'previous_config.yaml'
    fd = os.open(backup, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    with os.fdopen(fd, 'wb') as f:
        f.write(CONF.read_bytes())
    assert digest(backup) == EXPECTED_OLD
    receipt['backup_path'] = str(backup)
    candidate = CONF.with_name('subscription2_candidate.yaml')
    fd = os.open(candidate, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    with os.fdopen(fd, 'wb') as f:
        f.write(new.read_bytes())
    os.chown(candidate, 0, pwd.getpwnam('gold-oil-proxy').pw_gid)
    candidate.chmod(0o640)
    changed = False
    try:
        validation = command(['runuser', '-u', 'gold-oil-proxy', '--', '/opt/gold_oil_proxy/bin/mihomo', '-t', '-d', '/var/lib/gold-oil-proxy', '-f', str(candidate)])
        receipt['configuration_validation_passed'] = validation.returncode == 0
        if validation.returncode:
            raise RuntimeError('Core configuration validation failed; output withheld')
        replace_config(candidate)
        changed = True
        restart = command(['systemctl', 'restart', 'gold-oil-proxy.service'])
        if restart.returncode:
            raise RuntimeError('Proxy restart failed')
        probe = command([PYTHON, HELPER, 'diagnose'], timeout=50)
        receipt['diagnostic_exit_code'] = probe.returncode
        if probe.returncode:
            raise RuntimeError('New node Yahoo diagnostic failed')
        receipt['status'] = 'new_subscription_node_active_diagnostic_passed'
    except Exception as exc:
        receipt['error_type'] = type(exc).__name__
        receipt['error'] = str(exc) if isinstance(exc, RuntimeError) else 'Deployment operation failed; details withheld'
        if changed:
            replace_config(backup)
            rollback = command(['systemctl', 'restart', 'gold-oil-proxy.service'])
            receipt['rollback_performed'] = True
            receipt['rollback_restart_exit_code'] = rollback.returncode
            assert digest(CONF) == EXPECTED_OLD
        receipt['status'] = 'new_node_failed_previous_config_retained_or_restored'
    finally:
        candidate.unlink(missing_ok=True)
        new.unlink(missing_ok=True)
        receipt['active_config_sha256'] = digest(CONF)
        state = command(['systemctl', 'is-active', 'gold-oil-proxy.service'])
        receipt['service_active'] = state.stdout.strip()
        receipt['completed_at_utc'] = dt.datetime.now(dt.timezone.utc).isoformat()
        (OUT / 'switch_receipt.json').write_text(json.dumps(receipt, indent=2) + '\n')
    print(json.dumps(receipt, indent=2))
    return 0 if receipt['status'] == 'new_subscription_node_active_diagnostic_passed' else 2


if __name__ == '__main__':
    raise SystemExit(main())
