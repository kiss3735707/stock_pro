"""Send one explicitly labelled repair replay report; export nonsecret evidence."""
import datetime as dt
import hashlib
import html
import json
from pathlib import Path
import subprocess
import sys
import tarfile

APP = Path('/opt/gold_oil_paper/releases/v1_3_20261207/gold_oil_paper_v1_3')
OUT = Path('/opt/gold_oil_schedule/diagnostics/20261207/v1_3_deployment_retry1')
sys.path.insert(0, '/opt/gold_oil_mail')
import daily_mail as mail
sys.path.insert(0, str(APP))
import paper


def save(path, obj):
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=2, allow_nan=False) + '\n')


def main():
    deployed = mail.read(OUT / 'deployment_receipt.json')
    replay = deployed['new_offline_replay']
    record_path = Path(replay['record'])
    assert record_path.resolve().is_relative_to(APP / '修复后离线回放')
    record = mail.read(record_path)
    assert record['mode'] == 'repair_replay' and record['eligible_for_formal_scoring'] is False
    assert record['target_date'] == '2026-12-07'
    paper.completeness(record, paper.active()[2])
    report_path = Path(replay['report'])
    text = report_path.read_text()
    report = {'date': '2026-12-07', 'subject': '[修复回放，非正式信号] 2026-12-07｜V1.3已部署，原盘前数据补算9条',
              'text': text, 'html': '<html><meta charset="utf-8"><body><pre style="white-space:pre-wrap">' + html.escape(text) + '</pre></body></html>',
              'formal_verified': False, 'prediction_rows': 9}
    state = Path('/var/lib/gold-oil-mail/repair_replay_v1_3_20261207')
    state.mkdir(mode=0o700, exist_ok=True)
    (state / 'report.txt').write_text(text)
    config, password = mail.load_config(mail.CONFIG)
    receipt = mail.deliver(report, config, password, state=state)
    save(OUT / 'repair_replay_email_receipt.json', receipt)
    # Failure evidence and original day markers remain; clear only systemd's
    # last-failure display after successful deployment, without starting it.
    result = subprocess.run(['systemctl', 'reset-failed', 'gold-oil-preopen.service'], capture_output=True, text=True)
    assert result.returncode == 0
    props = subprocess.run(['systemctl', 'show', 'gold-oil-preopen.service', '--property=ActiveState,Result,ExecStart'], capture_output=True, text=True, check=True)
    timers = subprocess.run(['systemctl', 'list-timers', 'gold-oil-preopen.timer', 'gold-oil-mail.timer', '--no-pager'], capture_output=True, text=True, check=True)
    (OUT / 'final_service_state.txt').write_text(props.stdout + '\n' + timers.stdout)
    assert not (APP / '正式记录/2026-12-07.json').exists()
    assert not (APP / '发布凭据/2026-12-07.json').exists()
    members = {}
    for p in OUT.rglob('*'):
        if p.is_file():
            members['deployment/' + str(p.relative_to(OUT))] = p
    prior = OUT.parent / 'v1_3_deployment'
    for p in prior.rglob('*'):
        if p.is_file():
            members['initial_cutover_rolled_back/' + str(p.relative_to(prior))] = p
    for p in record_path.parent.iterdir():
        if p.is_file(): members['repair_replay/' + p.name] = p
    for p in [Path('/opt/gold_oil_schedule/run_preopen.py'), Path('/opt/gold_oil_proxy/bin/run_with_yahoo_proxy.py'),
              Path('/opt/gold_oil_mail/daily_mail.py'), Path('/opt/gold_oil_mail/test_daily_mail.py'),
              Path('/etc/systemd/system/gold-oil-preopen.service'), Path('/etc/systemd/system/gold-oil-mail.service')]:
        members['active_entrypoints/' + p.name] = p
    for name in ('active_version.json', 'package_manifest.json', 'deployment_config.json'):
        members['active_release/' + name] = APP / name
    members['repair_replay_email/report.txt'] = state / 'report.txt'
    archive = OUT.parent / 'v1_3_deployment_and_replay_evidence.tar.gz'
    assert not archive.exists(), 'Do not overwrite exported evidence'
    checks = {name: paper.sha(p) for name, p in members.items()}
    save(OUT.parent / 'v1_3_export_SHA256SUMS.json', checks)
    with tarfile.open(archive, 'w:gz') as tf:
        for name, p in members.items(): tf.add(p, arcname=name)
        tf.add(OUT.parent / 'v1_3_export_SHA256SUMS.json', arcname='SHA256SUMS.json')
    summary = {'evidence_path': str(archive), 'bytes': archive.stat().st_size,
               'sha256': paper.sha(archive), 'mail_receipt': receipt,
               'deployment': deployed, 'primary_horizon_replay': [p for p in record['predictions'] if p['horizon'] == 2],
               'no_new_formal_signals': True, 'live_collection_requests': 0}
    save(OUT.parent / 'v1_3_final_summary.json', summary)
    print(json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
