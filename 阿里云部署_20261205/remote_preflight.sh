#!/bin/sh
# Read-only inspection. Do not output environment variables or credentials.
set -eu
date -u '+utc=%Y-%m-%dT%H:%M:%SZ'
id
uname -sm
cat /etc/os-release
getconf _NPROCESSORS_ONLN
free -m
df -h / /tmp
if command -v timedatectl >/dev/null 2>&1; then
  timedatectl show -p Timezone -p NTPSynchronized -p NTP
fi
for candidate in python3.12 python3 python; do
  if command -v "$candidate" >/dev/null 2>&1; then
    "$candidate" --version
  fi
done
for candidate in dnf yum apt-get curl tar; do
  command -v "$candidate" || true
done
if [ -d /opt/gold_oil_paper ]; then
  ls -ld /opt/gold_oil_paper
fi
