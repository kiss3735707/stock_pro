"""Boundary tests use synthetic inputs in temporary directories only."""
import copy
import datetime as dt
import hashlib
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import paper


class TimeAndLeakageTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.p = paper.read(paper.ROOT / "protocol.json")
        cls.frozen = "2026-12-02T13:00:00+00:00"

    def at(self, local):
        return dt.datetime.fromisoformat(local).replace(tzinfo=paper.SH)

    def eligible(self, local, target="2026-12-03"):
        return paper.eligibility(self.at(local), target, self.p, self.frozen)

    def test_preopen_before_boundary(self):
        self.assertEqual(self.eligible("2026-12-03T09:09:59"), [])

    def test_deadline_exclusive(self):
        self.assertIn("outside_preopen_window", self.eligible("2026-12-03T09:10:00"))

    def test_after_market_cannot_backfill(self):
        self.assertIn("outside_preopen_window", self.eligible("2026-12-03T16:00:00"))

    def test_early_request_is_not_formal(self):
        self.assertIn("outside_preopen_window", self.eligible("2026-12-03T08:49:59"))

    def test_future_target_rejected(self):
        self.assertIn("target_is_not_actual_local_date", self.eligible("2026-12-03T09:00:00", "2026-12-04"))

    def test_non_session_and_unknown_year_rejected(self):
        for date in ["2026-12-05", "2027-01-04"]:
            self.assertIn("outside_verified_trading_calendar_or_closed", self.eligible(date + "T09:00:00", date))

    def test_model_cannot_exist_in_future(self):
        reasons = paper.eligibility(self.at("2026-12-03T09:00:00"), "2026-12-03", self.p, "2026-12-03T02:00:00+00:00")
        self.assertIn("model_not_frozen_before_signal", reasons)

    def test_exit_calendar_boundary_fails_closed(self):
        self.assertIn("exit_dates_beyond_verified_calendar", self.eligible("2026-12-31T09:00:00", "2026-12-31"))

    def test_model_expiry_does_not_depend_on_successful_signal_count(self):
        p = copy.deepcopy(self.p)
        p["max_model_age_sessions"] = 1
        r = paper.eligibility(self.at("2026-12-04T09:00:00"), "2026-12-04", p, self.frozen)
        self.assertIn("model_version_expired", r)

    def test_holiday_calendar_no_makeup_weekend(self):
        cal = paper.calendar(self.p)
        for date in ["2026-02-16", "2026-02-28", "2026-09-25", "2026-10-07", "2026-10-10"]:
            self.assertNotIn(date, cal)
        self.assertIn("2026-02-24", cal)
        self.assertIn("2026-10-08", cal)

    def commodity_rows(self):
        dates = ["2026-11-23", "2026-11-24", "2026-11-25", "2026-11-26", "2026-11-27", "2026-11-30", "2026-12-01", "2026-12-02", "2026-12-03"]
        return {date: {"close": 100.0 + i} for i, date in enumerate(dates)}

    def test_future_and_target_day_commodity_prices_excluded(self):
        rows = self.commodity_rows()
        a, detail = paper.commodity_features(rows, "2026-12-02", "2026-12-03", self.at("2026-12-03T09:00:00"), self.p)
        rows["2026-12-03"]["close"] = 99999999.0
        b, _ = paper.commodity_features(rows, "2026-12-02", "2026-12-03", self.at("2026-12-03T09:00:00"), self.p)
        self.assertEqual(a, b)
        self.assertEqual(detail["last_bar_label"], "2026-12-02")

    def test_no_new_bar_is_missing_not_zero(self):
        with self.assertRaisesRegex(ValueError, "no_new_observed_commodity_bar"):
            paper.commodity_features(self.commodity_rows(), "2026-12-03", "2026-12-03", self.at("2026-12-03T09:00:00"), self.p)

    def test_winter_session_guard(self):
        _, detail = paper.commodity_features(self.commodity_rows(), "2026-12-01", "2026-12-03", self.at("2026-12-03T06:59:59"), self.p)
        self.assertEqual(detail["last_bar_label"], "2026-12-01")
        _, later = paper.commodity_features(self.commodity_rows(), "2026-12-02", "2026-12-03", self.at("2026-12-03T07:00:00"), self.p)
        self.assertEqual(later["last_bar_label"], "2026-12-02")

    def test_summer_guard_uses_dst(self):
        p = self.p
        rows = {(dt.date(2026, 6, 15) + dt.timedelta(days=i)).isoformat(): {"close": 100.0+i} for i in range(12)}
        _, before = paper.commodity_features(rows, "2026-06-24", "2026-06-26", self.at("2026-06-26T05:59:59"), p)
        _, after = paper.commodity_features(rows, "2026-06-25", "2026-06-26", self.at("2026-06-26T06:00:00"), p)
        self.assertEqual(before["last_bar_label"], "2026-06-24")
        self.assertEqual(after["last_bar_label"], "2026-06-25")

    def test_bad_eligible_price_not_silently_dropped(self):
        rows = self.commodity_rows()
        rows["2026-12-01"]["close"] = None
        with self.assertRaisesRegex(ValueError, "invalid commodity close"):
            paper.commodity_features(rows, "2026-12-02", "2026-12-03", self.at("2026-12-03T09:00:00"), self.p)

    def test_mature_label_cutoff(self):
        names = ["x"]
        ds = {"rows": [{"date": "2026-11-27", "valid_features": True, "pos": 1, "x": 2.0,
                        "y_2": 0.1, "exit_date_2": "2026-12-01"}]}
        self.assertEqual(paper.train_rows(ds, names, 2, cutoff="2026-11-30"), [])

    def test_hash_mismatch_blocks_input(self):
        with tempfile.TemporaryDirectory(prefix="commodity_paper_test_") as tmp:
            p = Path(tmp)
            (p/"test.raw").write_bytes(b"{}"); digest = paper.sha(p/"test.raw")
            item = {"ok": True, "raw_file": "test.raw", "sha256": digest}
            (p/"test.raw").write_bytes(b"changed")
            with self.assertRaisesRegex(ValueError, "hash mismatch"):
                paper.check_source(item, p, self.p)

    def test_bad_ohlc_and_missing_adjclose_rejected(self):
        bar = {"open": 10., "close": 11., "high": 11., "low": 9., "volume": 100.}
        self.assertTrue(paper.valid_bar(bar))
        self.assertFalse(paper.valid_bar(bar, require_adj=True))
        bar["high"] = 10.5
        self.assertFalse(paper.valid_bar(bar))

    def test_duplicate_published_date_not_overwritten(self):
        with tempfile.TemporaryDirectory(prefix="commodity_paper_test_") as tmp:
            root = Path(tmp)
            (root/"正式记录").mkdir()
            (root/"正式记录/2026-12-03.json").write_text("original")
            source = root/"candidate.json"; source.write_text("candidate")
            with patch.object(paper, "ROOT", root), self.assertRaises(FileExistsError):
                paper.publish(source, "2026-12-03", self.p, self.at("2026-12-03T09:00:00"))
            self.assertEqual((root/"正式记录/2026-12-03.json").read_text(), "original")

    def test_empty_publication_never_records_receipt(self):
        # Complete publication is covered by test_safety's deterministic full-record fixture.
        with tempfile.TemporaryDirectory(prefix="commodity_paper_test_") as tmp:
            root = Path(tmp); candidate = root / "candidate.json"; candidate.write_text('{"mode":"preopen","target_date":"2026-12-03","predictions": []}')
            at = self.at("2026-12-03T09:00:00")
            with patch.object(paper, "ROOT", root), patch.object(paper, "now", return_value=at), \
                 self.assertRaisesRegex(ValueError, "Incomplete predictions"):
                paper.publish(candidate, "2026-12-03", self.p, at)

    def test_publication_crossing_deadline_is_removed(self):
        with tempfile.TemporaryDirectory(prefix="commodity_paper_test_") as tmp:
            root = Path(tmp)
            candidate = root / "candidate.json"; candidate.write_text("synthetic_test_only")
            with patch.object(paper, "ROOT", root), patch.object(paper, "now", return_value=self.at("2026-12-03T09:10:00")):
                with self.assertRaisesRegex(ValueError, "publication_completed_after_deadline"):
                    paper.publish(candidate, "2026-12-03", self.p, self.at("2026-12-03T09:09:59"))
            self.assertFalse((root / "正式记录/2026-12-03.json").exists())
            self.assertTrue(candidate.exists())

    def test_rehearsal_cannot_be_scored_as_formal(self):
        with tempfile.TemporaryDirectory(prefix="commodity_paper_test_") as tmp:
            root = Path(tmp)
            path = root / "正式记录/2026-12-03.json"
            paper.save(path, {"mode": "rehearsal"})
            paper.save(root / "发布凭据/2026-12-03.json", {"record_sha256": paper.sha(path)})
            with patch.object(paper, "ROOT", root), self.assertRaisesRegex(ValueError, "Rehearsal record"):
                paper.formal_records()


if __name__ == "__main__":
    unittest.main(verbosity=2)
