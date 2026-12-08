"""Real response regression and time-bound/publication guard tests; no network."""
import copy
import datetime as dt
import email.utils
import json
from pathlib import Path
import shutil
import tempfile
import unittest
from unittest.mock import patch

import commodity_history as history
import paper

ROOT = Path(__file__).resolve().parent
PROBES = ROOT / "regression_fixtures/20261208_bounded_probe"
FAILURE = ROOT / "regression_fixtures/20261208_preopen_failure"


class BoundedHistory(unittest.TestCase):
    def setUp(self):
        self.at = dt.datetime(2026, 12, 8, 8, 50, tzinfo=paper.SH)
        self.probe = next(row for row in paper.read(PROBES / "probe_results.json")
                          if row["symbol"] == "GC=F" and row["variant"] == "bounded")
        self.payload = paper.read(PROBES / "GC_F_bounded.raw")
        spec = history.spec_for(paper.source_specs()[0], dt.datetime.fromisoformat(self.probe["started_at_utc"]))
        self.source = {**spec, **{k: v for k, v in self.probe.items() if k not in ("tail", "variant", "request_cutoff_utc")},
                       "final_url": spec["url"], "ok": True}

    def test_preopen_winter_cutoff_is_previous_ny_date_18(self):
        _, cutoff = history.bounds(self.at)
        self.assertEqual(cutoff.isoformat(), "2026-12-07T18:00:00-05:00")
        self.assertLess(cutoff, self.at)

    def test_preopen_summer_cutoff_observes_dst(self):
        _, cutoff = history.bounds(dt.datetime(2026, 6, 26, 8, 50, tzinfo=paper.SH))
        self.assertEqual(cutoff.isoformat(), "2026-06-25T18:00:00-04:00")

    def test_cutoff_before_guard_uses_previous_calendar_day(self):
        _, cutoff = history.bounds(dt.datetime(2026, 12, 8, 10, tzinfo=paper.UTC))
        self.assertEqual(cutoff.isoformat(), "2026-12-07T18:00:00-05:00")

    def test_cutoff_at_guard_never_future(self):
        at = dt.datetime(2026, 12, 7, 18, tzinfo=paper.NY)
        self.assertEqual(history.bounds(at)[1], at)

    def test_naive_clock_rejected(self):
        with self.assertRaisesRegex(ValueError, "Timezone"):
            history.bounds(dt.datetime(2026, 12, 8))

    def test_dst_lookback_is_one_hundred_local_calendar_days(self):
        first, cutoff = history.bounds(self.at)
        self.assertEqual((cutoff.date() - first.date()).days, 100)
        self.assertEqual(first.hour, 18)
        self.assertEqual(first.utcoffset(), dt.timedelta(hours=-4))

    def test_only_three_commodity_endpoints_change(self):
        old, new = paper.source_specs(), paper.collection_specs(self.at)
        self.assertEqual(len(new), 8)
        for a, b in zip(old, new):
            if a["symbol"].endswith("=F"):
                self.assertNotIn("range=", b["url"])
                self.assertIn("period2=1796684400", b["url"])
            else:
                self.assertEqual(a, b)

    def test_real_three_commodity_histories_match_range_on_completed_dates(self):
        for symbol in ("GC_F", "BZ_F", "CL_F"):
            bounded = paper.read(PROBES / (symbol + "_bounded.raw"))
            ranged = paper.read(PROBES / (symbol + "_range3mo.raw"))
            row = next(r for r in paper.read(PROBES / "probe_results.json")
                       if r["symbol"] == symbol.replace("_", "=") and r["variant"] == "bounded")
            spec = history.spec_for({"provider": "yahoo", "symbol": row["symbol"],
                                     "id": "yahoo_" + symbol, "url": ""}, dt.datetime.fromisoformat(row["started_at_utc"]))
            source = {**spec, **{k: row[k] for k in ("started_at_utc", "received_at_utc")}, "final_url": spec["url"]}
            history.validate_payload(source, bounded)
            observed = dt.datetime.fromisoformat(row["received_at_utc"])
            a = paper.yahoo_frame(bounded, commodity=True, observed=observed)
            b = paper.yahoo_frame(ranged, commodity=True, observed=observed)
            self.assertEqual(max(a), "2026-12-07")
            for date in set(a) & set(b):
                self.assertEqual(a[date], b[date], (symbol, date))
            self.assertTrue(all(paper.finite_positive(r["close"]) for r in a.values()))

    def test_real_dec8_preopen_nulls_still_block_all_pairs(self):
        sources = paper.read(FAILURE / "sources.json")
        protocol = paper.read(ROOT / "protocol.json")
        for source in sources:
            self.assertEqual(paper.sha(FAILURE / source["raw_file"]), source["sha256"])
        for pair in protocol["pairs"]:
            with self.assertRaisesRegex(ValueError, "invalid commodity close inside eligible history:2026-12-07"):
                paper.features_for(pair, "2026-12-08", sources, FAILURE, protocol)

    def test_current_quote_beyond_bound_rejected(self):
        obj = self.payload["chart"]["result"][0]
        obj["timestamp"][-1] = int(history.validate_source(self.source).timestamp()) + 1
        with self.assertRaisesRegex(ValueError, "outside requested"):
            history.validate_payload(self.source, self.payload)

    def test_future_cutoff_metadata_rejected(self):
        self.source["history_cutoff_utc"] = "2026-12-08T23:00:00+00:00"
        with self.assertRaisesRegex(ValueError, "metadata mismatch"):
            history.validate_payload(self.source, self.payload)

    def test_altered_request_end_rejected(self):
        self.source["url"] += "&period2=9999999999"
        with self.assertRaisesRegex(ValueError, "source URL"):
            history.validate_source(self.source)

    def test_redirect_to_range_or_other_host_rejected(self):
        self.source["final_url"] = paper.source_specs()[0]["url"]
        with self.assertRaisesRegex(ValueError, "redirect"):
            history.validate_source(self.source)

    def test_unknown_request_revision_rejected(self):
        self.source["request_revision"] = "unknown"
        with self.assertRaisesRegex(ValueError, "revision"):
            history.validate_source(self.source)

    def test_missing_cutoff_metadata_rejected(self):
        del self.source["history_cutoff_utc"]
        with self.assertRaisesRegex(ValueError, "metadata mismatch"):
            history.validate_source(self.source)

    def test_null_close_is_not_repaired_by_bounded_request(self):
        self.payload["chart"]["result"][0]["indicators"]["quote"][0]["close"][-1] = None
        history.validate_payload(self.source, self.payload)
        observed = dt.datetime.fromisoformat(self.source["received_at_utc"])
        rows = paper.yahoo_frame(self.payload, commodity=True, observed=observed)
        with self.assertRaisesRegex(ValueError, "invalid commodity close"):
            paper.commodity_features(rows, "2026-12-07", "2026-12-08", observed, paper.read(ROOT / "protocol.json"))

    def test_omitted_latest_required_day_is_not_stale_fallback(self):
        obj = self.payload["chart"]["result"][0]
        obj["timestamp"].pop()
        for q in obj["indicators"].values():
            for arrays in q:
                for values in arrays.values():
                    values.pop()
        observed = dt.datetime.fromisoformat(self.source["received_at_utc"])
        rows = paper.yahoo_frame(self.payload, commodity=True, observed=observed)
        with self.assertRaisesRegex(ValueError, "no_new_observed"):
            paper.commodity_features(rows, "2026-12-07", "2026-12-08", observed, paper.read(ROOT / "protocol.json"))

    def test_production_collect_uses_bounded_specs_once(self):
        captured = []
        with tempfile.TemporaryDirectory() as tmp, patch.object(paper, "now", return_value=self.at), \
                patch.object(paper, "fetch", side_effect=lambda spec, out: captured.append(spec) or spec):
            paper.collect(Path(tmp))
        self.assertEqual(len(captured), 8)
        self.assertEqual(sum(s.get("request_revision") == history.REVISION for s in captured), 3)

    def test_saved_bounded_source_validation_uses_original_run_clock(self):
        from test_safety import synthetic_environment
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            record, protocol, *_ = synthetic_environment(root)
            with patch.object(paper, "ROOT", root), patch.object(paper, "now", return_value=self.at + dt.timedelta(days=100)):
                self.assertEqual(len(paper.validate_sources(record, protocol, root / "synthetic_input")), 8)

    def test_bounded_sources_cannot_claim_legacy_revision(self):
        from test_safety import synthetic_environment
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            record, protocol, *_ = synthetic_environment(root)
            record.pop("source_request_revision")
            with patch.object(paper, "ROOT", root), self.assertRaisesRegex(ValueError, "source request metadata|source URL"):
                paper.validate_sources(record, protocol, root / "synthetic_input")


if __name__ == "__main__":
    unittest.main(verbosity=2)
