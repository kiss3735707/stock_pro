import contextlib
import datetime as dt
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock

import run_preopen as m


class DispatchTests(unittest.TestCase):
    def setUp(self):
        self.protocol = {'calendar': {'start': '2026-01-01', 'end': '2026-12-31', 'holiday_ranges_inclusive': [['2026-10-01', '2026-10-07']]},
                         'input_window_start': '08:50:00', 'input_deadline_exclusive': '09:10:00'}
        self.config = {'cloud_preopen_enabled': True, 'local_schedule_disabled_verified': True,
                       'first_formal_date': '2026-12-07', 'actual_orders_enabled': False}

    def gate(self, stamp):
        return m.dispatch_gate(dt.datetime.fromisoformat(stamp), self.protocol, self.config)

    def test_weekend_never_dispatches(self):
        self.assertEqual(self.gate('2026-12-05T08:50:00+08:00'), 'skipped_nontrading_day')

    def test_holiday_never_dispatches(self):
        self.assertEqual(self.gate('2026-10-01T08:50:00+08:00'), 'skipped_nontrading_day')

    def test_beijing_timezone_not_host_date_controls_dispatch(self):
        self.assertEqual(self.gate('2026-12-07T00:50:00+00:00'), 'ready')
        self.assertEqual(self.gate('2026-12-06T23:50:00+00:00'), 'blocked_outside_preopen_window')

    def test_opening_boundary_included_deadline_excluded(self):
        self.assertEqual(self.gate('2026-12-07T08:49:59+08:00'), 'blocked_outside_preopen_window')
        self.assertEqual(self.gate('2026-12-07T08:50:00+08:00'), 'ready')
        self.assertEqual(self.gate('2026-12-07T09:10:00+08:00'), 'blocked_outside_preopen_window')

    def test_unknown_future_calendar_does_not_assume_weekday_is_trading(self):
        self.assertEqual(self.gate('2027-01-04T08:50:00+08:00'), 'blocked_unverified_calendar')

    def test_before_cutover_is_blocked(self):
        self.assertEqual(self.gate('2026-12-04T08:50:00+08:00'), 'blocked_before_cutover')

    def test_disabled_handover_blocks_dispatch(self):
        self.config['local_schedule_disabled_verified'] = False
        self.assertEqual(self.gate('2026-12-07T08:50:00+08:00'), 'blocked_cloud_or_handover_disabled')

    def test_failed_attempt_is_not_retried(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            app, state = root / 'app', root / 'state'
            app.mkdir()
            for name, value in [('protocol.json', self.protocol), ('deployment_config.json', self.config), ('package_manifest.json', {'files': {}})]:
                (app / name).write_text(json.dumps(value))
            runner = Mock(side_effect=TimeoutError('synthetic timeout'))
            at = dt.datetime.fromisoformat('2026-12-07T08:50:00+08:00')
            with contextlib.redirect_stdout(io.StringIO()):
                one = m.attempt(app, state, at, runner)
                two = m.attempt(app, state, at, runner)
            self.assertEqual(one['status'], 'dispatch_failed_or_interrupted')
            self.assertEqual(two['status'], 'already_attempted_no_rerun')
            self.assertEqual(runner.call_count, 1)


if __name__ == '__main__':
    unittest.main()
