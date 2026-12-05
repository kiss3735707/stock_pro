"""Read-only daily email reports; never collect prices or run the prediction model."""
import argparse
import contextlib
import datetime as dt
from email.message import EmailMessage
from email.utils import format_datetime, make_msgid
import fcntl
import hashlib
import html
import json
import math
import os
from pathlib import Path
import re
import smtplib
import ssl
import stat
import sys
from zoneinfo import ZoneInfo

SH = ZoneInfo('Asia/Shanghai')
APP = Path('/opt/gold_oil_paper/releases/v1_2_20261205/gold_oil_paper_v1_2')
CONFIG = Path('/etc/gold-oil-mail/config.json')
STATE = Path('/var/lib/gold-oil-mail')
JOB_STATE = Path('/var/lib/gold-oil-schedule')
PAIRS = {'gold_chifeng': '黄金→赤峰黄金', 'brent_petrochina': '布伦特→中国石油',
         'wti_petrochina': 'WTI→中国石油（敏感性对照）'}
STATUS = {'formal_signals_complete': '程序报告正式预测完整，另核对发布凭据',
          'existing_formal_record_verified_no_rerun': '已有正式记录，本次未重跑',
          'network_rehearsal_incomplete': '演练不完整',
          'network_rehearsal_passed_excluded_from_formal_sample': '演练完整，不纳入正式样本',
          'offline_acceptance_passed': '离线检查通过', 'formal_not_published': '未正式发布',
          'failed_or_blocked': '运行失败或被拦截'}


def read(path):
    if path.stat().st_size > 4 * 1024 * 1024:
        raise ValueError('Oversized JSON')
    return json.loads(path.read_text(encoding='utf-8'))


def write(path, value):
    temp = path.with_name(path.name + '.tmp')
    fd = os.open(temp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, 'w', encoding='utf-8') as f:
        json.dump(value, f, ensure_ascii=False, indent=2, allow_nan=False)
        f.write('\n')
        f.flush()
        os.fsync(f.fileno())
    os.replace(temp, path)


def clean(value):
    text = str(value or '')[:1200]
    text = re.sub(r'https?://[^\s<>\"\']+', '[地址已省略]', text)
    text = re.sub(r'(?i)(token|password|secret|authorization|uuid|OwO)\s*[:=]\s*[^\s,;]+', r'\1=[已隐藏]', text)
    return text.replace('\x00', '')


def number(value, probability=False):
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        return '缺失'
    if probability and not 0 <= value <= 1:
        return '无效'
    return f'{value:.2%}'


def local_time(value):
    at = dt.datetime.fromisoformat(value)
    if at.tzinfo is None:
        raise ValueError('Timezone required')
    return at.astimezone(SH)


def inside(app, relative):
    path = (app / relative).resolve()
    if not path.is_relative_to(app.resolve()):
        raise ValueError('Record outside application')
    return path


def verify_formal(app, day):
    """Use frozen publisher validation, never infer publication from a log status."""
    formal = app / '正式记录' / (day + '.json')
    receipt = app / '发布凭据' / (day + '.json')
    if not formal.exists() and not receipt.exists():
        return None, None
    try:
        manifest = read(app / 'package_manifest.json')
        for name, expected in manifest['files'].items():
            if hashlib.sha256(inside(app, name).read_bytes()).hexdigest() != expected:
                raise ValueError('Protected file mismatch')
        # A separate daily process imports the immutable project only for validation.
        sys.path.insert(0, str(app))
        import paper
        if Path(paper.ROOT).resolve() != app.resolve():
            raise ValueError('Unexpected validator root')
        paper.active()
        for record, protocol in paper.formal_records():
            if record['target_date'] == day:
                paper.completeness(record, protocol)
                paper.validate_sources(record, protocol, inside(app, record['source_run_directory']))
                return record, None
        raise ValueError('Formal record absent after validation')
    except Exception as exc:
        return None, type(exc).__name__


def prediction_rows(record):
    rows = []
    for p in record.get('predictions', []):
        if p.get('pair') not in PAIRS or p.get('horizon') not in (1, 2, 3):
            continue
        controls = p.get('models', {}).get('controls', {})
        augmented = p.get('models', {}).get('augmented', {})
        rows.append([PAIRS[p['pair']], str(p['horizon']) + ('（主窗口）' if p['horizon'] == 2 else ''),
                     number(controls.get('gross_return_prediction')),
                     number(augmented.get('gross_return_prediction')),
                     number(controls.get('positive_return_probability'), True),
                     number(augmented.get('positive_return_probability'), True)])
    return rows


def build_report(app=APP, now=None, formal_validator=verify_formal, job_state=JOB_STATE):
    now = now or dt.datetime.now(dt.timezone.utc)
    day = now.astimezone(SH).date().isoformat()
    warnings, runs = [], []
    job = None
    try:
        path = job_state / (day + '.json')
        if path.exists():
            job = read(path)
            if job.get('date') != day:
                raise ValueError('Scheduler date mismatch')
    except Exception as exc:
        job = None
        warnings.append('云端调度记录不可用：' + type(exc).__name__)
    configuration = {}
    try:
        config = read(app / 'deployment_config.json')
        configuration = {k: config.get(k) for k in ('cloud_preopen_enabled', 'first_formal_date', 'actual_orders_enabled')}
    except Exception as exc:
        warnings.append('部署配置读取失败：' + type(exc).__name__)
    trading_day = None
    try:
        protocol = read(app / 'protocol.json')
        spec = protocol['calendar']
        # Calendar structure is obtained from the existing frozen protocol below.
        start, end = spec['start'], spec['end']
        if start <= day <= end:
            trading_day = now.astimezone(SH).weekday() < 5 and not any(a <= day <= b for a, b in spec['holiday_ranges_inclusive'])
    except Exception:
        warnings.append('交易日历状态未知，以原程序的资格检查为准')
    for path in sorted((app / 'cloud_logs').glob('*.json')):
        try:
            obj = read(path)
            at = local_time(obj['started_at_utc'])
            if at.date().isoformat() != day:
                continue
            if obj.get('actual_beijing_date') != day:
                raise ValueError('Run date mismatch')
            if obj.get('mode') not in {'check', 'rehearsal', 'preopen'}:
                continue
            runs.append((at, obj))
        except Exception as exc:
            warnings.append('运行日志无法可靠读取：' + path.name + '（' + type(exc).__name__ + '）')
    runs.sort(key=lambda x: x[0])
    formal, formal_error = formal_validator(app, day)
    if formal_error:
        warnings.append('正式发布校验未通过：' + formal_error)
    latest = next((x[1] for x in reversed(runs) if x[1]['mode'] != 'check'), None)
    selected = formal
    forecast_kind = '经原程序校验的正式预测' if formal else '无当天预测'
    if selected is None and latest:
        try:
            record = read(inside(app, latest['record']))
            if record['target_date'] != day or local_time(record['started_at_utc']).date().isoformat() != day:
                raise ValueError('Prediction date mismatch')
            if record['mode'] != latest['mode']:
                raise ValueError('Run mode mismatch')
            selected = record
            forecast_kind = '演练预测，不纳入正式样本' if record['mode'] == 'rehearsal' else '未通过正式发布校验的诊断输出'
        except Exception as exc:
            warnings.append('当天运行记录不可用：' + type(exc).__name__)
    rows = prediction_rows(selected or {})
    if formal:
        headline = '正式预测已校验'
    elif formal_error:
        headline = '正式发布校验异常'
    elif trading_day is False:
        headline = '休市日，无正式预测'
    elif not latest and job and job.get('collection_invocations', 0):
        headline = '任务异常，未发现完整模型运行记录'
    elif not latest:
        headline = '未发现当天模型运行记录'
    else:
        headline = '无有效正式预测'
    lines = [f'黄金原油研究日报｜{day}', f'状态：{headline}',
             '生成时间：' + now.astimezone(SH).isoformat(timespec='seconds'),
             '正式运行开关：' + ('开启' if configuration.get('cloud_preopen_enabled') is True else '关闭' if configuration.get('cloud_preopen_enabled') is False else '未知'),
             f'当天已完成的程序日志：{len(runs)} 次。', '']
    if job:
        lines.append('云端调度状态：' + clean(job.get('status')) + '；模型调用次数：' + str(job.get('collection_invocations', 0)))
        if job.get('error_type'):
            lines.append('调度失败类型：' + clean(job['error_type']))
    if not latest:
        lines.append('未发现当天模型运行记录；本邮件模块不启动行情采集或模型，不沿用历史预测。')
    for at, obj in runs:
        good = sum(x.get('ok') is True for x in obj.get('sources', []))
        total = len(obj.get('sources', []))
        mode = {'check': '离线检查', 'rehearsal': '演练', 'preopen': '正式盘前'}[obj['mode']]
        lines.append(f'{at:%H:%M:%S}｜{mode}｜{STATUS.get(obj.get("status"), clean(obj.get("status")))}｜成功响应 {good}/{total}｜预测 {len(obj.get("predictions", []))} 条')
    lines += ['', '预测来源：' + forecast_kind]
    if not rows:
        lines.append('当天无可展示的1—3日预测。')
    if latest:
        for s in latest.get('sources', []):
            lines.append(f'接口 {clean(s.get("id"))}：HTTP {s.get("http_status", "无响应")}；成功={s.get("ok") is True}；{clean(s.get("error"))}')
        for item in latest.get('skipped_pairs', []):
            lines.append('跳过 ' + PAIRS.get(item.get('pair'), clean(item.get('pair'))) + '：' + clean(item.get('reason')))
        for key in ('error', 'acceptance_error'):
            if latest.get(key):
                lines.append('程序原因：' + clean(latest[key]))
    if selected:
        for reason in selected.get('preopen_gate_reasons', []):
            lines.append('资格检查：' + clean(reason))
    lines += [''] + ['核查提醒：' + clean(w) for w in warnings]
    lines += ['预测为开盘至未来相应交易日收盘的模型毛收益估计，尚未扣除交易成本；上涨概率是模型输出。',
              '黄金对应赤峰黄金；布伦特与WTI对应同一只中国石油，不是两笔独立机会。',
              '演练和未校验输出不计入正式样本；邮件不代表已成交或已实现收益。']
    headers = ['配对', '交易日窗口', '基准预测收益', '加入商品后收益', '基准上涨概率', '加入商品后上涨概率']
    text = '\n'.join(lines)
    if rows:
        text += '\n\n' + ' | '.join(headers) + '\n' + '\n'.join(' | '.join(row) for row in rows)
    table = ''
    if rows:
        table = '<table border="1" cellpadding="7" cellspacing="0"><tr>' + ''.join('<th>' + html.escape(h) + '</th>' for h in headers) + '</tr>'
        table += ''.join('<tr>' + ''.join('<td>' + html.escape(cell) + '</td>' for cell in row) + '</tr>' for row in rows) + '</table>'
    markup = '<!doctype html><html lang="zh-CN"><meta charset="utf-8"><body style="font-family:Arial,sans-serif;line-height:1.6">' + ''.join('<p>' + html.escape(line) + '</p>' for line in lines if line) + table + '</body></html>'
    return {'date': day, 'subject': f'[黄金原油日报] {day}｜{headline}', 'headline': headline,
            'formal_verified': formal is not None, 'prediction_rows': len(rows), 'run_count': len(runs),
            'text': text + '\n', 'html': markup, 'configuration': configuration}


def private_file(path):
    mode = path.stat().st_mode
    if not stat.S_ISREG(mode) or stat.S_IMODE(mode) & 0o077:
        raise ValueError('Configuration and credential files must be private (0600)')


def load_config(path):
    private_file(path)
    c = read(path)
    if c.get('enabled') is not True:
        raise ValueError('Email not enabled or missing account configuration')
    for key in ('host', 'username', 'from_address', 'to_address', 'password_file'):
        if not isinstance(c.get(key), str) or not c[key] or c[key].startswith('FILL_') or '\n' in c[key] or '\r' in c[key]:
            raise ValueError('Incomplete mail configuration')
    for key in ('from_address', 'to_address'):
        if not re.fullmatch(r'[^\s<>@,;]+@[^\s<>@,;]+\.[^\s<>@,;]+', c[key]):
            raise ValueError('Exactly one mailbox address is required')
    if (c.get('security'), c.get('port')) not in {('ssl', 465), ('starttls', 587)}:
        raise ValueError('Require TLS submission on 465 or 587')
    password_file = Path(c['password_file'])
    private_file(password_file)
    password = password_file.read_text().strip()
    if not password or password.startswith('FILL_'):
        raise ValueError('SMTP authorization credential missing')
    return c, password


def deliver(report, config, password, state=STATE, test=False, smtp_ssl=smtplib.SMTP_SSL, smtp_plain=smtplib.SMTP):
    state.mkdir(parents=True, exist_ok=True, mode=0o700)
    with (state / 'delivery.lock').open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        key = ('test_' + dt.datetime.now(dt.timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')) if test else ('daily_' + report['date'])
        receipt_path = state / (key + '.json')
        if receipt_path.exists():
            receipt = read(receipt_path)
            return {'status': 'already_attempted_no_automatic_resend', 'previous_status': receipt['status']}
        msg = EmailMessage()
        msg['From'], msg['To'] = config['from_address'], config['to_address']
        msg['Subject'] = ('[配置测试] ' if test else '') + report['subject']
        msg['Date'] = format_datetime(dt.datetime.now(dt.timezone.utc))
        msg['Message-ID'] = make_msgid(domain=config['from_address'].split('@')[1])
        msg.set_content(report['text'])
        msg.add_alternative(report['html'], subtype='html')
        receipt = {'date': report['date'], 'status': 'prepared', 'test': test, 'message_id': msg['Message-ID'],
                   'started_at_utc': dt.datetime.now(dt.timezone.utc).isoformat(), 'formal_verified': report['formal_verified'],
                   'prediction_rows': report['prediction_rows']}
        write(receipt_path, receipt)
        context = ssl.create_default_context()
        smtp = None
        submitted = False
        try:
            if config['security'] == 'ssl':
                smtp = smtp_ssl(config['host'], config['port'], timeout=15, context=context)
            else:
                smtp = smtp_plain(config['host'], config['port'], timeout=15)
                smtp.ehlo()
                smtp.starttls(context=context)
                smtp.ehlo()
            smtp.login(config['username'], password)
            receipt['status'] = 'submission_started_delivery_unconfirmed'
            write(receipt_path, receipt)
            submitted = True
            refused = smtp.send_message(msg)
            if refused:
                raise smtplib.SMTPRecipientsRefused(refused)
            receipt['status'] = 'smtp_server_accepted_inbox_delivery_unverified'
        except Exception as exc:
            receipt['status'] = 'submission_outcome_unknown_no_automatic_resend' if submitted else 'not_submitted'
            receipt['error_type'] = type(exc).__name__
            receipt['smtp_code'] = getattr(exc, 'smtp_code', None)
        finally:
            if smtp:
                with contextlib.suppress(Exception):
                    smtp.close()
            receipt['completed_at_utc'] = dt.datetime.now(dt.timezone.utc).isoformat()
            write(receipt_path, receipt)
        return receipt


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('mode', choices=['preview', 'send', 'test'])
    p.add_argument('--app', type=Path, default=APP)
    p.add_argument('--output', type=Path, default=STATE / 'preview')
    p.add_argument('--config', type=Path, default=CONFIG)
    args = p.parse_args()
    try:
        report = build_report(args.app)
        if args.mode == 'preview':
            args.output.mkdir(parents=True, exist_ok=True, mode=0o700)
            (args.output / 'report.txt').write_text(report['text'])
            (args.output / 'report.html').write_text(report['html'])
            write(args.output / ('report_' + dt.datetime.now(dt.timezone.utc).strftime('%Y%m%dT%H%M%S%fZ') + '.json'), report)
            print(json.dumps({k: report[k] for k in ('date', 'headline', 'prediction_rows', 'formal_verified', 'run_count')}, ensure_ascii=False))
            return 0
        config, password = load_config(args.config)
        result = deliver(report, config, password, test=args.mode == 'test')
        print(json.dumps(result, ensure_ascii=False))
        accepted = result['status'] == 'smtp_server_accepted_inbox_delivery_unverified'
        already = result.get('previous_status') == 'smtp_server_accepted_inbox_delivery_unverified'
        return 0 if accepted or already else 2
    except Exception as exc:
        # Never include SMTP responses, config values or raw exception text in logs.
        print(json.dumps({'status': 'notification_not_sent', 'error_type': type(exc).__name__}))
        return 2


if __name__ == '__main__':
    raise SystemExit(main())
