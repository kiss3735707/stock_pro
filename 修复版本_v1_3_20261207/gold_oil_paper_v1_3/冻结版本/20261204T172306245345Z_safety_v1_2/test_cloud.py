"""Synthetic deployment controls: never collect live prices or publish signals."""
import contextlib
import datetime as dt
import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import cloud_run
import paper

class CloudControls(unittest.TestCase):
    def run_in_copy(self, config, partial=False):
        with tempfile.TemporaryDirectory(prefix='cloud_controls_') as tmp:
            root = Path(tmp)
            (root / 'deployment_config.json').write_text(json.dumps(config))
            if partial:
                (root / '正式记录').mkdir()
                (root / '正式记录/2026-12-04.json').write_text('{"synthetic":true}')
            at = dt.datetime(2026, 12, 4, 9, 0, tzinfo=paper.SH)
            with patch.object(cloud_run, 'ROOT', root), patch.object(paper, 'ROOT', root), \
                 patch.object(cloud_run.cloud_check, 'check', return_value={'status': 'passed'}), \
                 patch.object(paper, 'now', return_value=at), patch.object(paper, 'run') as run, \
                 contextlib.redirect_stdout(io.StringIO()):
                code = cloud_run.launch('preopen')
                run.assert_not_called()
            log = json.loads(next((root / 'cloud_logs').glob('*.json')).read_text())
            self.assertEqual(code, 2)
            self.assertEqual(log['status'], 'failed_or_blocked')
            return log

    def config(self):
        return {'deployment_id': 'synthetic', 'cloud_preopen_enabled': True,
                'local_schedule_disabled_verified': True, 'first_formal_date': '2026-12-04'}

    def test_default_cloud_formal_disabled(self):
        c = self.config(); c['cloud_preopen_enabled'] = False
        self.assertIn('not been enabled', self.run_in_copy(c)['error'])

    def test_local_scheduler_handover_required(self):
        c = self.config(); c['local_schedule_disabled_verified'] = False
        self.assertIn('handover', self.run_in_copy(c)['error'])

    def test_cutover_date_required(self):
        c = self.config(); c['first_formal_date'] = None
        self.assertIn('cutover', self.run_in_copy(c)['error'])

    def test_before_cutover_date_rejected(self):
        c = self.config(); c['first_formal_date'] = '2026-12-07'
        self.assertIn('cutover', self.run_in_copy(c)['error'])

    def test_partial_publication_not_retried(self):
        self.assertIn('Partial publication', self.run_in_copy(self.config(), partial=True)['error'])

    def test_empty_publication_is_not_success(self):
        protocol = paper.read(paper.ROOT / 'protocol.json')
        record = {'target_date': '2026-12-04', 'predictions': [], 'skipped_pairs': [{'pair': 'a'}]}
        with patch.object(paper, 'formal_records', return_value=[(record, protocol)]), self.assertRaisesRegex(ValueError, 'Incomplete predictions'):
            cloud_run.validate_today('2026-12-04')

    def test_complete_publication_requires_unique_rows(self):
        from test_safety import synthetic_environment
        with tempfile.TemporaryDirectory(prefix='SYNTHETIC_cloud_rows_') as tmp:
            record, protocol, *_ = synthetic_environment(Path(tmp), '2026-12-04')
            with patch.object(paper, 'formal_records', return_value=[(record, protocol)]):
                self.assertTrue(cloud_run.validate_today('2026-12-04')['all_expected_pair_horizons_present'])
                record['predictions'].append(record['predictions'][0])
                with self.assertRaisesRegex(ValueError, 'Incomplete predictions'):
                    cloud_run.validate_today('2026-12-04')

if __name__ == '__main__':
    unittest.main(verbosity=2)
