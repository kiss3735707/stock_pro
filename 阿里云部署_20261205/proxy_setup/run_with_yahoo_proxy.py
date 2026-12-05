#!/usr/bin/env python3
"""External transport launcher; existing model, calendar and publication gates apply."""
import os
from pathlib import Path
import socket
import sys

APP = Path('/opt/gold_oil_paper/releases/v1_2_20261205/gold_oil_paper_v1_2')
if len(sys.argv) != 2 or sys.argv[1] not in {'check', 'rehearsal', 'preopen'}:
    raise SystemExit('Usage: run_with_yahoo_proxy.py {check|rehearsal|preopen}')
if sys.argv[1] != 'check':
    with socket.create_connection(('127.0.0.1', 17890), timeout=2):
        pass
env = {k: v for k, v in os.environ.items() if k.lower() not in {'http_proxy', 'https_proxy', 'all_proxy', 'no_proxy'}}
env.update(http_proxy='http://127.0.0.1:17890', https_proxy='http://127.0.0.1:17890',
           no_proxy='web.ifzq.gtimg.cn,ifzq.gtimg.cn,localhost,127.0.0.1')
os.chdir(APP)
os.execve(str(APP / '.venv/bin/python'), [str(APP / '.venv/bin/python'), str(APP / 'cloud_run.py'), sys.argv[1]], env)
