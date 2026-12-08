"""Send one explicitly labelled Dec 8 evening rehearsal report, without reruns."""
from pathlib import Path
import datetime as dt
import hashlib
import html
import json
import sys

sys.path.insert(0, '/opt/gold_oil_mail')
import daily_mail as mail

assert dt.datetime.now(mail.SH).date().isoformat() == '2026-12-08'
app = Path('/opt/gold_oil_paper/releases/v1_4_20261208/gold_oil_paper_v1_4')
sys.path.insert(0, str(app))
import paper

marker = Path('/var/lib/gold-oil-mail/daily_2026-12-08.json')
original_hash = hashlib.sha256(marker.read_bytes()).hexdigest()
report = mail.build_report(app)
assert report['date'] == '2026-12-08' and report['prediction_rows'] == 9
assert report['formal_verified'] is False
runs = []
for path in (app / 'cloud_logs').glob('*.json'):
    obj = mail.read(path)
    if obj.get('mode') == 'rehearsal' and obj.get('actual_beijing_date') == '2026-12-08':
        runs.append(obj)
latest = max(runs, key=lambda obj: obj['started_at_utc'])
assert latest['status'] == 'network_rehearsal_passed_excluded_from_formal_sample'
record_path = app / latest['record']
record = paper.read(record_path)
assert record['mode'] == 'rehearsal' and record['target_date'] == '2026-12-08'
protocol = paper.active()[2]
paper.completeness(record, protocol)
paper.validate_sources(record, protocol, record_path.parent)

report['subject'] = '[修复演练，非盘前信号] 2026-12-08｜V1.4部署及9条晚间演练结果'
intro = '\n'.join([
    '补充说明：本邮件是2026年12月8日19:26修复后的晚间联网演练结果。',
    '今天08:50正式盘前任务失败，正式预测为0条。',
    '下方9条使用晚间新采集的数据计算，不是早晨预测补算，不计入正式前瞻样本，',
    '也不能用今天开盘价追溯认定可交易收益。仅供查看修复后的运行情况。',
    '下一次计划：12月9日08:50盘前运行、09:12日报，北京时间。', '', '',
])
report['text'] = intro + report['text']
report['html'] = ("<div style='padding:12px;border:2px solid #a33'>"
                  '<strong>晚间演练，非盘前正式信号</strong><p>'
                  + html.escape(intro).replace('\n', '<br>') + '</p></div>' + report['html'])
state = Path('/var/lib/gold-oil-mail/repair_rehearsal_v1_4_20261208')
state.mkdir(mode=0o700, parents=True, exist_ok=True)
config, password = mail.load_config(mail.CONFIG)
assert config['to_address'] == '635690160@qq.com'
assert config['from_address'] == 'zhaohd13@163.com'
if not (state / 'report.json').exists():
    mail.write(state / 'report.json', report)
    (state / 'report.txt').write_text(report['text'])
else:
    previous = mail.read(state / 'report.json')
    assert previous['subject'] == report['subject']
    report = previous
receipt = mail.deliver(report, config, password, state=state)
assert hashlib.sha256(marker.read_bytes()).hexdigest() == original_hash
print(json.dumps({'receipt': receipt, 'subject': report['subject'],
                  'recipient': config['to_address'], 'sender': config['from_address'],
                  'formal_verified': False, 'prediction_rows': report['prediction_rows'],
                  'morning_receipt_unchanged': True, 'state_directory': str(state)}, ensure_ascii=False))
