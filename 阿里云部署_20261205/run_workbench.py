"""Run Workbench without a shell and retain deployment evidence locally."""
import datetime as dt
import json
from pathlib import Path
import subprocess
import sys

root = Path(__file__).resolve().parent / 'workbench_logs'
root.mkdir(exist_ok=True)
stamp = dt.datetime.now(dt.timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')
args = ['/usr/local/bin/workbench'] + sys.argv[1:]
started = dt.datetime.now(dt.timezone.utc).isoformat()
result = subprocess.run(args, capture_output=True, text=True)
report = {'started_at_utc': started, 'completed_at_utc': dt.datetime.now(dt.timezone.utc).isoformat(),
          'args': args, 'returncode': result.returncode, 'stdout': result.stdout, 'stderr': result.stderr}
path = root / (stamp + '.json')
path.write_text(json.dumps(report, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
print('Local evidence:', path)
print(result.stdout)
if result.stderr:
    print(result.stderr, file=sys.stderr)
raise SystemExit(result.returncode)
