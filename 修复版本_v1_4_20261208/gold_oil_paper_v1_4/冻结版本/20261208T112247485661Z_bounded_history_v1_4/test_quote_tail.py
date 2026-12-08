"""Recorded Dec 7 response regression; no network and no formal publication."""
import copy
import datetime as dt
import hashlib
import json
from pathlib import Path
import unittest

import paper

FIXTURE = Path(__file__).resolve().parent / 'regression_fixtures/20261207_preopen_failure'


class UniqueDateQuoteTail(unittest.TestCase):
    def setUp(self):
        self.sources = paper.read(FIXTURE / 'sources.json')
        self.source = next(s for s in self.sources if s['id'] == 'yahoo_GC_F')
        self.payload = paper.read(FIXTURE / self.source['raw_file'])
        self.obj = self.payload['chart']['result'][0]
        self.observed = dt.datetime.fromisoformat(self.source['received_at_utc'])

    def parse(self):
        return paper.yahoo_frame(self.payload, commodity=True, observed=self.observed)

    def test_real_tail_excluded_and_previous_daily_preserved(self):
        evidence = {}
        rows = paper.yahoo_frame(self.payload, commodity=True, observed=self.observed, evidence=evidence)
        self.assertNotIn('2026-12-06', rows)
        self.assertEqual(rows['2026-12-04']['close'], 3783.300048828125)
        self.assertEqual(evidence['excluded_appended_quotes'][0]['kind'], 'unique_date_current_quote')
        self.assertFalse(evidence['final_settlement_certified'])

    def test_all_eight_raw_hashes_and_nine_feature_forecasts(self):
        protocol = paper.read(paper.ROOT / 'protocol.json')
        pointer = paper.read(paper.ROOT / 'active_version.json')
        models = paper.read(paper.ROOT / pointer['bundle'] / 'models.json')
        for source in self.sources:
            self.assertEqual(paper.sha(FIXTURE / source['raw_file']), source['sha256'])
        count = 0
        for pair in protocol['pairs']:
            values, detail = paper.features_for(pair, '2026-12-07', self.sources, FIXTURE, protocol)
            self.assertEqual(detail['commodity']['last_bar_label'], '2026-12-04')
            self.assertEqual(len(detail['stock_history_dates']), 26)
            self.assertEqual(len(detail['commodity']['daily_bar_selection']['excluded_appended_quotes']), 1)
            for h in protocol['horizons']:
                for name in ('controls', 'augmented'):
                    estimate = paper.forecast(models[f'{pair}/h{h}/{name}'], values)
                    self.assertTrue(paper.math.isfinite(estimate['gross_return_prediction']))
                    self.assertTrue(0 <= estimate['positive_return_probability'] <= 1)
                count += 1
        self.assertEqual(count, 9)

    def test_excluded_quote_price_does_not_change_features(self):
        baseline = self.parse()
        q = self.obj['indicators']['quote'][0]
        for key in ('open', 'high', 'low', 'close'):
            q[key][-1] *= 2
        self.assertEqual(self.parse(), baseline)

    def test_current_quote_never_fills_missing_historical_close(self):
        self.obj['indicators']['quote'][0]['close'][-2] = None
        rows = self.parse()
        with self.assertRaisesRegex(ValueError, 'invalid commodity close'):
            paper.commodity_features(rows, '2026-12-04', '2026-12-07', self.observed,
                                     paper.read(paper.ROOT / 'protocol.json'))

    def test_mismatched_regular_market_time_rejected(self):
        self.obj['meta']['regularMarketTime'] -= 1
        with self.assertRaisesRegex(ValueError, 'Noncanonical'): self.parse()

    def test_future_quote_rejected(self):
        self.observed = dt.datetime.fromtimestamp(self.obj['timestamp'][-1] - 1, paper.UTC)
        with self.assertRaisesRegex(ValueError, 'Noncanonical'): self.parse()

    def test_non_current_date_quote_rejected(self):
        self.observed += dt.timedelta(days=1)
        with self.assertRaisesRegex(ValueError, 'Noncanonical'): self.parse()

    def test_historical_noncanonical_time_rejected(self):
        self.obj['timestamp'][1] += 60
        with self.assertRaisesRegex(ValueError, 'Noncanonical'): self.parse()

    def test_duplicate_quote_date_is_not_singleton_exclusion(self):
        self.obj['timestamp'][-1] = self.obj['timestamp'][-2] + 60
        self.obj['meta']['regularMarketTime'] = self.obj['timestamp'][-1]
        with self.assertRaisesRegex(ValueError, 'Duplicate Yahoo'): self.parse()

    def test_invalid_quote_ohlc_rejected(self):
        self.obj['indicators']['quote'][0]['high'][-1] = 1
        with self.assertRaisesRegex(ValueError, 'Noncanonical'): self.parse()

    def test_missing_quote_close_rejected(self):
        self.obj['indicators']['quote'][0]['close'][-1] = None
        with self.assertRaisesRegex(ValueError, 'Noncanonical'): self.parse()

    def test_negative_volume_rejected(self):
        self.obj['indicators']['quote'][0]['volume'][-1] = -1
        with self.assertRaisesRegex(ValueError, 'Noncanonical'): self.parse()

    def test_price_array_mismatch_still_rejected(self):
        self.obj['indicators']['quote'][0]['close'].pop()
        with self.assertRaisesRegex(ValueError, 'array length'): self.parse()

    def test_metadata_contract_still_required(self):
        self.obj['meta']['instrumentType'] = 'EQUITY'
        with self.assertRaisesRegex(ValueError, 'contract absent'): self.parse()


if __name__ == '__main__':
    unittest.main()
