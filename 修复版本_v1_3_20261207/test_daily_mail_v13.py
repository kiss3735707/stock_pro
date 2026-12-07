import datetime as dt
import json
from pathlib import Path
import smtplib
import tempfile
import unittest

import daily_mail as m


class DailyReportTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        for directory in ('cloud_logs', '演练记录', '正式记录', '发布凭据'):
            (self.root / directory).mkdir()
        self.save('deployment_config.json', {'cloud_preopen_enabled': False, 'actual_orders_enabled': False})
        self.save('protocol.json', {'calendar': {'start': '2026-01-01', 'end': '2026-12-31', 'holiday_ranges_inclusive': []}})
        self.now = dt.datetime.fromisoformat('2026-12-07T01:12:00+00:00')

    def tearDown(self):
        self.temp.cleanup()

    def save(self, name, value):
        p = self.root / name
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(value))

    def run_record(self, stamp, predictions, date='2026-12-07', status='network_rehearsal_incomplete'):
        at = date + 'T' + stamp + '+08:00'
        relative = '演练记录/' + date + '_' + stamp.replace(':', '') + '/record.json'
        record = {'target_date': date, 'started_at_utc': at, 'mode': 'rehearsal', 'predictions': predictions}
        self.save(relative, record)
        obj = {'started_at_utc': at, 'actual_beijing_date': date, 'mode': 'rehearsal', 'status': status,
               'record': relative, 'predictions': predictions, 'sources': [{'ok': True, 'http_status': 200, 'id': 'yahoo_GC_F'}]}
        self.save('cloud_logs/' + date + '_' + stamp.replace(':', '') + '.json', obj)
        return obj

    @staticmethod
    def predictions():
        return [{'pair': pair, 'horizon': h, 'models': {
            'controls': {'gross_return_prediction': .01, 'positive_return_probability': .55},
            'augmented': {'gross_return_prediction': .02, 'positive_return_probability': .6}}}
                for pair in m.PAIRS for h in (1, 2, 3)]

    def report(self, **kwargs):
        return m.build_report(self.root, self.now, formal_validator=kwargs.get('validator', lambda app, day: (None, None)), job_state=self.root / 'isolated_schedule')

    def test_prior_day_predictions_are_never_reused(self):
        self.run_record('08:51:00', self.predictions(), date='2026-12-04')
        result = self.report()
        self.assertEqual(result['run_count'], 0)
        self.assertEqual(result['prediction_rows'], 0)
        self.assertIn('未发现当天模型运行记录', result['headline'])

    def test_latest_failure_does_not_fall_back_to_earlier_predictions(self):
        self.run_record('08:51:00', self.predictions())
        self.run_record('08:56:00', [])
        result = self.report()
        self.assertEqual(result['run_count'], 2)
        self.assertEqual(result['prediction_rows'], 0)

    def test_nine_rehearsal_predictions_stay_nonformal(self):
        self.run_record('08:51:00', self.predictions())
        result = self.report()
        self.assertEqual(result['prediction_rows'], 9)
        self.assertFalse(result['formal_verified'])
        self.assertIn('演练预测，不纳入正式样本', result['text'])
        self.assertIn('2.00%', result['text'])
        self.assertIn('60.00%', result['text'])

    def test_formal_claim_requires_actual_publisher_validation(self):
        self.run_record('08:51:00', self.predictions(), status='formal_signals_complete')
        result = self.report(validator=lambda app, day: (None, 'ValueError'))
        self.assertFalse(result['formal_verified'])
        self.assertEqual(result['headline'], '正式发布校验异常')

    def test_bad_record_date_is_not_presented(self):
        obj = self.run_record('08:51:00', self.predictions())
        record = m.read(self.root / obj['record'])
        record['target_date'] = '2026-12-04'
        self.save(obj['record'], record)
        self.assertEqual(self.report()['prediction_rows'], 0)

    def test_bad_json_still_produces_daily_failure_report(self):
        (self.root / 'cloud_logs/broken.json').write_text('{')
        result = self.report()
        self.assertIn('日志无法可靠读取', result['text'])
        self.assertEqual(result['prediction_rows'], 0)

    def test_error_urls_hidden_and_html_escaped(self):
        obj = self.run_record('08:51:00', [])
        obj['error'] = '<script>alert(1)</script> https://example.test/?token=never_include_this'
        self.save('cloud_logs/2026-12-07_085100.json', obj)
        result = self.report()
        self.assertNotIn('never_include_this', result['text'])
        self.assertNotIn('<script>', result['html'])

    def test_weekend_network_success_is_not_formal_success(self):
        self.now = dt.datetime.fromisoformat('2026-12-05T01:12:00+00:00')
        self.run_record('08:51:00', [], date='2026-12-05')
        result = self.report()
        self.assertEqual(result['headline'], '休市日，无正式预测')
        self.assertFalse(result['formal_verified'])

    def test_scheduler_timeout_is_reported_even_without_completed_model_log(self):
        state = self.root / 'schedule'
        state.mkdir()
        (state / '2026-12-07.json').write_text(json.dumps({'date': '2026-12-07',
            'status': 'dispatch_failed_or_interrupted', 'collection_invocations': 1, 'error_type': 'TimeoutExpired'}))
        result = m.build_report(self.root, self.now, formal_validator=lambda app, day: (None, None), job_state=state)
        self.assertIn('任务异常', result['headline'])
        self.assertIn('TimeoutExpired', result['text'])
        self.assertEqual(result['prediction_rows'], 0)


class DeliveryTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.state = Path(self.temp.name)
        self.config = {'from_address': 'sender@example.test', 'to_address': 'recipient@example.test',
                       'security': 'ssl', 'port': 465, 'host': 'smtp.example.test', 'username': 'sender@example.test'}
        self.report = {'date': '2026-12-07', 'subject': '测试', 'text': '当天无正式预测',
                       'html': '<p>当天无正式预测</p>', 'formal_verified': False, 'prediction_rows': 0}

    def tearDown(self):
        self.temp.cleanup()

    def test_send_failure_after_submission_stays_unknown_and_is_not_retried(self):
        calls = []
        class SMTP:
            def __init__(self, *args, **kwargs): calls.append('connect')
            def login(self, *args): pass
            def send_message(self, message): raise TimeoutError('secret diagnostic never logged')
            def close(self): pass
        result = m.deliver(self.report, self.config, 'dummy_password', self.state, smtp_ssl=SMTP)
        self.assertEqual(result['status'], 'submission_outcome_unknown_no_automatic_resend')
        self.assertNotIn('secret diagnostic', json.dumps(result))
        duplicate = m.deliver(self.report, self.config, 'dummy_password', self.state, smtp_ssl=SMTP)
        self.assertEqual(duplicate['status'], 'already_attempted_no_automatic_resend')
        self.assertEqual(len(calls), 1)

    def test_smtp_acceptance_is_recorded_without_inbox_delivery_claim(self):
        class SMTP:
            def __init__(self, *args, **kwargs): pass
            def login(self, *args): pass
            def send_message(self, message): return {}
            def close(self): pass
        result = m.deliver(self.report, self.config, 'dummy_password', self.state, smtp_ssl=SMTP)
        self.assertEqual(result['status'], 'smtp_server_accepted_inbox_delivery_unverified')

    def test_authentication_failure_is_not_logged_with_password(self):
        class SMTP:
            def __init__(self, *args, **kwargs): pass
            def login(self, *args): raise smtplib.SMTPAuthenticationError(535, b'dummy_password')
            def close(self): pass
        result = m.deliver(self.report, self.config, 'dummy_password', self.state, smtp_ssl=SMTP)
        self.assertEqual(result['status'], 'not_submitted')
        self.assertNotIn('dummy_password', json.dumps(result))
        self.assertEqual(result['smtp_code'], 535)


if __name__ == '__main__':
    unittest.main()
