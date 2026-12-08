"""Safety regression tests. Network is always mocked; publication is temporary/synthetic."""
import copy
import datetime as dt
import email.message
import email.utils
import io
import json
import shutil
import tempfile
import unittest
import urllib.error
from pathlib import Path
from unittest.mock import patch
import contextlib

import paper

RELEASE_ROOT = paper.ROOT
FAILURE = RELEASE_ROOT / 'regression_fixtures/20261204_preopen_failure'


def synthetic_environment(root, date='2026-12-03'):
    """No real quotes: generate deterministic inputs and fit-free fixture models."""
    protocol = paper.read(RELEASE_ROOT / 'protocol.json')
    pointer = paper.read(RELEASE_ROOT / 'active_version.json')
    models = paper.read(RELEASE_ROOT / pointer['bundle'] / 'models.json')
    bundle = root / '冻结版本/SYNTHETIC_TEST_ONLY'
    bundle.mkdir(parents=True)
    paper.save(bundle / 'models.json', models)
    paper.save(bundle / 'protocol.json', protocol)
    (bundle / 'paper.py').write_text('# SYNTHETIC TEST FIXTURE ONLY\n')
    manifest = {'frozen_at_utc': '2026-12-01T00:00:00+00:00', 'files': {
        n: paper.sha(bundle / n) for n in ['models.json', 'protocol.json', 'paper.py']}}
    paper.save(bundle / 'manifest.json', manifest)
    start = dt.datetime.fromisoformat(date + 'T08:55:00').replace(tzinfo=paper.SH)
    completed = start + dt.timedelta(seconds=2)
    # Stay within the bounded request's 100 calendar days, including holidays.
    days = [d for d in paper.calendar(protocol) if d < date][-60:]
    rawdir = root / 'synthetic_input'; rawdir.mkdir()
    items = []
    for spec in paper.collection_specs(start):
        if spec['provider'] == 'yahoo':
            future = spec['symbol'].endswith('=F')
            tz = paper.NY if future else paper.SH
            prices = [100.0 + i * 0.1 for i in range(len(days))]
            quote = {'open': prices, 'close': prices, 'high': [x+1 for x in prices],
                     'low': [x-1 for x in prices], 'volume': [1000]*len(days)}
            obj = {'meta': {'symbol': spec['symbol'], 'exchangeTimezoneName': str(tz),
                           'instrumentType': 'FUTURE' if future else 'EQUITY', 'dataGranularity': '1d'},
                   'timestamp': [int(dt.datetime.fromisoformat(d).replace(tzinfo=tz).timestamp()) for d in days],
                   'indicators': {'quote': [quote], 'adjclose': [{'adjclose': prices}]}}
            payload = {'chart': {'result': [obj], 'error': None}}
        else:
            payload = {'code': 0, 'data': {spec['symbol']: {'day': [[d, 100+i*0.1, 100+i*0.1, 101+i*0.1, 99+i*0.1, 1000] for i, d in enumerate(days)]}}}
        raw = rawdir / (spec['id'] + '.raw'); paper.save(raw, payload)
        requested = start + dt.timedelta(milliseconds=100)
        received = start + dt.timedelta(seconds=1)
        items.append({**spec, 'ok': True, 'http_status': 200, 'final_url': spec['url'], 'raw_file': raw.name, 'sha256': paper.sha(raw),
                      'http_date': email.utils.format_datetime(received.astimezone(paper.UTC), usegmt=True),
                      'started_at_utc': requested.isoformat(), 'received_at_utc': received.isoformat(), 'elapsed_seconds': 0.9})
    paper.save(rawdir / 'sources.json', items)
    record = {'mode': 'preopen', 'target_date': date, 'started_at_utc': start.isoformat(),
              'source_request_revision': paper.commodity_history.REVISION,
              'completed_at_utc': completed.isoformat(), 'source_run_directory': 'synthetic_input',
              'sources_sha256': paper.sha(rawdir / 'sources.json'), 'bundle': str(bundle.relative_to(root)),
              'bundle_manifest_sha256': paper.sha(bundle / 'manifest.json'), 'protocol_sha256': paper.sha(bundle / 'protocol.json'),
              'preopen_gate_reasons': [], 'predictions': [], 'skipped_pairs': [], 'actual_orders': 0}
    for pair in protocol['pairs']:
        values, detail = paper.features_for(pair, date, items, rawdir, protocol)
        for h in protocol['horizons']:
            pred = {'pair': pair, 'role': protocol['pairs'][pair]['role'], 'horizon': h,
                    'target_date': date, 'planned_exit_date': paper.calendar(protocol)[paper.calendar(protocol).index(date)+h],
                    'features': values, 'input_evidence': detail, 'models': {}}
            for name in ['controls', 'augmented']:
                value = paper.forecast(models[f'{pair}/h{h}/{name}'], values)
                above = value['gross_return_prediction'] > protocol['entry_hurdle_strict']
                value.update(above_fixed_hurdle=above, paper_entry_candidate=(h == 2 and above))
                pred['models'][name] = value
            record['predictions'].append(pred)
    candidate = root / 'candidate.json'; paper.save(candidate, record)
    return record, protocol, candidate, (bundle, manifest, protocol, models), start, completed


class DailyParsing(unittest.TestCase):
    def setUp(self):
        self.payload = paper.read(FAILURE / 'yahoo_GC_F.raw')
        self.observed = dt.datetime.fromisoformat('2026-12-04T00:51:19.955596+00:00')

    def parse(self, payload=None, evidence=None):
        return paper.yahoo_frame(payload or self.payload, commodity=True, observed=self.observed, evidence=evidence)

    def test_real_appended_quote_is_excluded_without_filling_null_close(self):
        evidence = {}
        rows = self.parse(evidence=evidence)
        self.assertIsNone(rows['2026-12-03']['close'])
        self.assertEqual(len(evidence['excluded_appended_quotes']), 1)
        self.assertEqual(evidence['excluded_appended_quotes'][0]['excluded_quote_close'], 3760.10009765625)

    def test_missing_close_remains_blocking(self):
        rows = self.parse()
        p = paper.read(RELEASE_ROOT / 'protocol.json')
        with self.assertRaisesRegex(ValueError, 'invalid commodity close'):
            paper.commodity_features(rows, '2026-12-03', '2026-12-04', self.observed, p)

    def test_stock_duplicates_still_rejected(self):
        with self.assertRaisesRegex(ValueError, 'Duplicate Yahoo'):
            paper.yahoo_frame(self.payload)

    def test_two_valid_conflicting_daily_rows_rejected(self):
        obj = self.payload['chart']['result'][0]
        obj['indicators']['quote'][0]['close'][-2] = 3800.
        with self.assertRaisesRegex(ValueError, 'Duplicate Yahoo'):
            self.parse()

    def test_unmatched_ohlcv_tail_rejected(self):
        self.payload['chart']['result'][0]['indicators']['quote'][0]['volume'][-1] += 1
        with self.assertRaisesRegex(ValueError, 'Duplicate Yahoo'):
            self.parse()

    def test_non_current_duplicate_date_rejected(self):
        self.observed += dt.timedelta(days=1)
        with self.assertRaisesRegex(ValueError, 'Duplicate Yahoo'):
            self.parse()

    def test_nonmatching_market_timestamp_rejected(self):
        self.payload['chart']['result'][0]['meta']['regularMarketTime'] -= 1
        with self.assertRaisesRegex(ValueError, 'Duplicate Yahoo'):
            self.parse()

    def test_future_appended_quote_rejected(self):
        self.observed = dt.datetime.fromisoformat('2026-12-04T00:00:00+00:00')
        with self.assertRaisesRegex(ValueError, 'Duplicate Yahoo'):
            self.parse()

    def test_duplicate_canonical_midnights_rejected(self):
        self.payload['chart']['result'][0]['timestamp'][-1] = self.payload['chart']['result'][0]['timestamp'][-2]
        with self.assertRaisesRegex(ValueError, 'strictly increasing'):
            self.parse()

    def test_misaligned_price_array_rejected(self):
        self.payload['chart']['result'][0]['indicators']['quote'][0]['close'].pop()
        with self.assertRaisesRegex(ValueError, 'array length'):
            self.parse()

    def test_unexpected_timezone_rejected(self):
        self.payload['chart']['result'][0]['meta']['exchangeTimezoneName'] = 'UTC'
        with self.assertRaisesRegex(ValueError, 'contract absent'):
            self.parse()

    def test_non_midnight_singleton_not_promoted(self):
        obj = self.payload['chart']['result'][0]
        obj['timestamp'][-1] = int(dt.datetime(2026, 12, 4, 0, 30, tzinfo=paper.UTC).timestamp())
        # Remove the canonical null row, leaving only a non-midnight quote.
        obj['timestamp'].pop(-2)
        for values in obj['indicators']['quote'][0].values(): values.pop(-2)
        for group in obj['indicators'].get('adjclose', []): group['adjclose'].pop(-2)
        with self.assertRaisesRegex(ValueError, 'Noncanonical'):
            self.parse()


class PublicationSafety(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix='SYNTHETIC_publication_safety_')
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.record, self.p, self.candidate, self.active, self.start, self.end = synthetic_environment(self.root)

    def publish(self):
        with patch.object(paper, 'ROOT', self.root), patch.object(paper, 'active', return_value=self.active), patch.object(paper, 'now', return_value=self.end):
            return paper.publish(self.candidate, self.record['target_date'], self.p, self.end)

    def rewrite(self):
        self.candidate.write_text(json.dumps(self.record))

    def assert_no_publication(self):
        self.assertFalse(list((self.root / '正式记录').glob('*.json')))
        self.assertFalse(list((self.root / '发布凭据').glob('*.json')))

    def test_complete_synthetic_inputs_publish_and_validate(self):
        receipt = self.publish()
        self.assertEqual(receipt['record_sha256'], paper.sha(self.root / '正式记录/2026-12-03.json'))
        with patch.object(paper, 'ROOT', self.root):
            records = paper.formal_records()
        self.assertEqual(len(records), 1)
        self.assertEqual(len(records[0][0]['predictions']), 9)

    def test_empty_predictions_never_publish(self):
        self.record['predictions'] = []; self.rewrite()
        with self.assertRaisesRegex(ValueError, 'Incomplete predictions'): self.publish()
        self.assert_no_publication()

    def test_partial_predictions_never_publish(self):
        self.record['predictions'].pop(); self.rewrite()
        with self.assertRaisesRegex(ValueError, 'Incomplete predictions'): self.publish()
        self.assert_no_publication()

    def test_duplicate_prediction_never_publishes(self):
        self.record['predictions'][-1] = copy.deepcopy(self.record['predictions'][0]); self.rewrite()
        with self.assertRaisesRegex(ValueError, 'duplicated'): self.publish()
        self.assert_no_publication()

    def test_missing_model_never_publishes(self):
        del self.record['predictions'][0]['models']['augmented']; self.rewrite()
        with self.assertRaisesRegex(ValueError, 'both controls'): self.publish()
        self.assert_no_publication()

    def test_nan_output_never_publishes(self):
        self.record['predictions'][0]['models']['controls']['gross_return_prediction'] = float('nan'); self.rewrite()
        with self.assertRaisesRegex(ValueError, 'non-finite'): self.publish()
        self.assert_no_publication()

    def test_impossible_probability_never_publishes(self):
        self.record['predictions'][0]['models']['controls']['positive_return_probability'] = 1.1; self.rewrite()
        with self.assertRaisesRegex(ValueError, 'outside'): self.publish()

    def test_finite_tampered_prediction_recomputed(self):
        self.record['predictions'][0]['models']['controls']['positive_return_probability'] = 0.123456789; self.rewrite()
        with self.assertRaisesRegex(ValueError, 'frozen model'): self.publish()
        self.assert_no_publication()

    def test_omitted_source_blocks_publication(self):
        s = paper.read(self.root / 'synthetic_input/sources.json'); s.pop()
        p = self.root / 'synthetic_input/sources.json'; p.write_text(json.dumps(s))
        self.record['sources_sha256'] = paper.sha(p); self.rewrite()
        with self.assertRaisesRegex(ValueError, 'source list'): self.publish()
        self.assert_no_publication()

    def test_raw_hash_tamper_blocks_publication(self):
        (self.root / 'synthetic_input/yahoo_GC_F.raw').write_text('{}')
        with self.assertRaisesRegex(ValueError, 'hash mismatch'): self.publish()
        self.assert_no_publication()

    def test_rehearsal_cannot_publish(self):
        self.record['mode'] = 'rehearsal'; self.rewrite()
        with self.assertRaisesRegex(ValueError, 'Rehearsal'): self.publish()
        self.assert_no_publication()

    def test_receipt_only_orphan_not_overwritten(self):
        orphan = self.root / '发布凭据/2026-12-03.json'; paper.save(orphan, {'synthetic': True})
        before = orphan.read_bytes()
        with self.assertRaises(FileExistsError): self.publish()
        self.assertEqual(before, orphan.read_bytes())
        with patch.object(paper, 'ROOT', self.root), self.assertRaisesRegex(ValueError, 'Partial publication'):
            paper.formal_records()

    def test_publication_crossing_deadline_does_not_keep_formal_file(self):
        deadline = dt.datetime.fromisoformat('2026-12-03T09:10:00').replace(tzinfo=paper.SH)
        with patch.object(paper, 'ROOT', self.root), patch.object(paper, 'active', return_value=self.active), \
             patch.object(paper, 'now', side_effect=[self.end, deadline]), self.assertRaisesRegex(ValueError, 'publication_completed_after_deadline'):
            paper.publish(self.candidate, self.record['target_date'], self.p, self.end)
        self.assert_no_publication()

    def test_complete_synthetic_run_and_revalidation(self):
        def collect(out):
            original = self.root / 'synthetic_input'
            for source in paper.read(original / 'sources.json'):
                shutil.copyfile(original / source['raw_file'], out / source['raw_file'])
            shutil.copyfile(original / 'sources.json', out / 'sources.json')
            return paper.read(out / 'sources.json')
        with patch.object(paper, 'ROOT', self.root), patch.object(paper, 'active', return_value=self.active), \
             patch.object(paper, 'now', side_effect=[self.start]+[self.end]*30), patch.object(paper, 'collect', side_effect=collect), \
             patch.object(paper.urllib.request, 'urlopen', side_effect=AssertionError('Network forbidden')), contextlib.redirect_stdout(io.StringIO()):
            code = paper.run('preopen')
        self.assertEqual(code, 0)
        with patch.object(paper, 'ROOT', self.root):
            self.assertEqual(len(paper.formal_records()[0][0]['predictions']), 9)

    def test_legacy_empty_record_never_scores(self):
        old = paper.read(FAILURE / 'original_formal_record.json')
        paper.save(self.root / '正式记录/2026-12-04.json', old)
        paper.save(self.root / '发布凭据/2026-12-04.json', {
            **paper.read(FAILURE / 'original_receipt.json'), 'record_sha256': paper.sha(self.root / '正式记录/2026-12-04.json')})
        # Completeness is checked before accepting any old frozen bundle.
        old_bundle = self.root / old['bundle']; old_bundle.mkdir(parents=True)
        shutil.copyfile(RELEASE_ROOT / 'protocol.json', old_bundle / 'protocol.json')
        with patch.object(paper, 'ROOT', self.root), self.assertRaisesRegex(ValueError, 'Incomplete predictions'):
            paper.formal_records()

    def test_incomplete_existing_day_is_not_recollected(self):
        paper.save(self.root / '正式记录/2026-12-03.json', {'synthetic': True})
        with patch.object(paper, 'ROOT', self.root), patch.object(paper, 'active', return_value=self.active), \
             patch.object(paper, 'now', return_value=self.start), patch.object(paper, 'collect') as collect, contextlib.redirect_stdout(io.StringIO()):
            code = paper.run('preopen')
        self.assertEqual(code, 2); collect.assert_not_called()


class ActualFailureReplay(unittest.TestCase):
    def test_dec4_original_bytes_fail_closed_without_new_formal_files(self):
        with tempfile.TemporaryDirectory(prefix='SYNTHETIC_dec4_regression_') as tmp:
            root = Path(tmp)
            _, p, _, active, _, _ = synthetic_environment(root, '2026-12-04')
            original = paper.read(FAILURE / 'record.json')
            start = dt.datetime.fromisoformat(original['started_at_utc'])
            end = dt.datetime.fromisoformat(original['completed_at_utc'])
            def collect(out):
                for source in paper.read(FAILURE / 'sources.json'):
                    shutil.copyfile(FAILURE / source['raw_file'], out / source['raw_file'])
                shutil.copyfile(FAILURE / 'sources.json', out / 'sources.json')
                return paper.read(out / 'sources.json')
            with patch.object(paper, 'ROOT', root), patch.object(paper, 'active', return_value=active), \
                 patch.object(paper, 'now', side_effect=[start] + [end]*20), patch.object(paper, 'collect', side_effect=collect), \
                 patch.object(paper.urllib.request, 'urlopen', side_effect=AssertionError('Network forbidden')), contextlib.redirect_stdout(io.StringIO()):
                code = paper.run('preopen')
            record = paper.read(next((root / '盘前运行').glob('*/record.json')))
            self.assertEqual(code, 2)
            self.assertEqual(record['predictions'], [])
            self.assertEqual(len(record['skipped_pairs']), 3)
            self.assertFalse(record['complete_inputs_and_predictions'])
            self.assertTrue(all('invalid commodity close' in p['reason'] for p in record['skipped_pairs']))
            self.assertTrue(all(len(d['commodity_daily_parse']['excluded_appended_quotes']) == 1 for d in record['input_diagnostics'].values()))
            self.assertFalse(list((root / '正式记录').glob('*.json')))
            self.assertFalse(list((root / '发布凭据').glob('*.json')))


class ErrorEvidence(unittest.TestCase):
    def test_403_preserves_body_and_operational_headers_without_credentials(self):
        headers = email.message.Message()
        for k, v in {'Date': 'Thu, 03 Dec 2026 14:12:06 GMT', 'Server': 'ATS', 'Content-Type': 'text/html',
                     'Set-Cookie': 'private=secret', 'Authorization': 'secret'}.items(): headers[k] = v
        spec = paper.source_specs()[0]
        error = urllib.error.HTTPError(spec['url'], 403, 'Forbidden', headers, io.BytesIO(b'failure body'))
        with tempfile.TemporaryDirectory(prefix='SYNTHETIC_http_error_') as tmp, \
             patch.object(paper.urllib.request, 'urlopen', side_effect=error) as call:
            item = paper.fetch(spec, Path(tmp))
            self.assertEqual(item['http_status'], 403)
            self.assertFalse(item['ok'])
            self.assertEqual(item['final_url'], spec['url'])
            self.assertEqual(item['http_date'], headers['Date'])
            self.assertEqual((Path(tmp) / item['raw_file']).read_bytes(), b'failure body')
            self.assertEqual(item['response_headers']['Server'], 'ATS')
            self.assertNotIn('Set-Cookie', item['response_headers'])
            self.assertNotIn('Authorization', item['response_headers'])
            self.assertEqual(call.call_count, 1)


if __name__ == '__main__':
    unittest.main(verbosity=2)
