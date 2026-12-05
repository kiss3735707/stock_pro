"""Install a local-only Yahoo proxy. Never print node configuration or core logs."""
import hashlib
import json
import os
from pathlib import Path
import pwd
import shutil
import subprocess

STAGE = Path('/root/gold_oil_proxy_staging_20261205')
CONFIG = Path('/etc/gold-oil-proxy')
HOME = Path('/var/lib/gold-oil-proxy')
BIN = Path('/opt/gold_oil_proxy/bin')
USER = 'gold-oil-proxy'


def run(args):
    p = subprocess.run(args, capture_output=True, text=True, timeout=30)
    if p.returncode:
        raise RuntimeError('Installation command failed: ' + args[0])
    return p.stdout.strip()


assert os.getuid() == 0
assert not CONFIG.exists(), 'Existing configuration requires review'
binary = STAGE / 'mihomo'
assert hashlib.sha256(binary.read_bytes()).hexdigest() == '817f50b3ac6a8b1c4360c5cf2961906057f3a883d970ebbcb0028a01632b620f'
try:
    pwd.getpwnam(USER)
except KeyError:
    run(['useradd', '--system', '--home-dir', str(HOME), '--shell', '/usr/sbin/nologin', USER])
account = pwd.getpwnam(USER)
CONFIG.mkdir(mode=0o750)
os.chown(CONFIG, 0, account.pw_gid)
HOME.mkdir(mode=0o700)
os.chown(HOME, account.pw_uid, account.pw_gid)
BIN.mkdir(parents=True, mode=0o755)
shutil.copyfile(binary, BIN / 'mihomo')
(BIN / 'mihomo').chmod(0o755)
shutil.copyfile(STAGE / 'config.yaml', CONFIG / 'config.yaml')
(CONFIG / 'config.yaml').chmod(0o640)
os.chown(CONFIG / 'config.yaml', 0, account.pw_gid)
run(['runuser', '-u', USER, '--', str(BIN / 'mihomo'), '-t', '-d', str(HOME), '-f', str(CONFIG / 'config.yaml')])
logs = Path('/var/log/gold-oil-proxy')
logs.mkdir(mode=0o700)
(logs / 'core.log').touch(mode=0o600)
unit = '''[Unit]
Description=Local Yahoo transport proxy for gold oil paper research
Wants=network-online.target
After=network-online.target

[Service]
Type=simple
User=gold-oil-proxy
Group=gold-oil-proxy
ExecStart=/opt/gold_oil_proxy/bin/mihomo -d /var/lib/gold-oil-proxy -f /etc/gold-oil-proxy/config.yaml
Restart=on-failure
RestartSec=5
UMask=0077
NoNewPrivileges=true
CapabilityBoundingSet=
AmbientCapabilities=
PrivateTmp=true
PrivateDevices=true
ProtectHome=true
ProtectSystem=strict
ReadWritePaths=/var/lib/gold-oil-proxy
ProtectKernelTunables=true
ProtectKernelModules=true
ProtectControlGroups=true
RestrictSUIDSGID=true
RestrictAddressFamilies=AF_UNIX AF_INET AF_INET6
MemoryMax=192M
CPUQuota=50%
StandardOutput=append:/var/log/gold-oil-proxy/core.log
StandardError=append:/var/log/gold-oil-proxy/core.log

[Install]
WantedBy=multi-user.target
'''
unit_path = Path('/etc/systemd/system/gold-oil-proxy.service')
assert not unit_path.exists()
unit_path.write_text(unit)
unit_path.chmod(0o644)
shutil.copyfile(STAGE / 'run_with_yahoo_proxy.py', BIN / 'run_with_yahoo_proxy.py')
(BIN / 'run_with_yahoo_proxy.py').chmod(0o755)
run(['systemctl', 'daemon-reload'])
run(['systemctl', 'enable', '--now', 'gold-oil-proxy.service'])
result = {'service': 'gold-oil-proxy.service', 'active': run(['systemctl', 'is-active', 'gold-oil-proxy.service']),
          'enabled': run(['systemctl', 'is-enabled', 'gold-oil-proxy.service']),
          'config_sha256': hashlib.sha256((CONFIG / 'config.yaml').read_bytes()).hexdigest(),
          'subscription_refresh_enabled': False, 'project_schedule_created': False}
print(json.dumps(result, indent=2))
(STAGE / 'config.yaml').unlink()
