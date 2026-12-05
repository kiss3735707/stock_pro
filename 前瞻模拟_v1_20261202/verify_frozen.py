"""Independent least-squares/gradient and retained live-feature checks."""
import datetime as dt
import json
import math
from pathlib import Path

import numpy as np
import pandas as pd

import paper


def run():
    bundle, manifest, protocol, models = paper.active()
    data = paper.read(bundle / "training_dataset.json")
    row_ids = paper.read(bundle / "training_rows.json")
    checks = []
    for key, model in models.items():
        pair, htext, name = key.split("/")
        h = int(htext[1:])
        names = protocol["base_features"] + protocol["added_features"]
        rows = [r for r in data["datasets"][pair]["rows"] if r["valid_features"]
                and r.get(f"y_{h}") is not None and r.get(f"exit_date_{h}")
                and r[f"exit_date_{h}"] <= protocol["training_label_cutoff"]
                and all(r.get(k) is not None and math.isfinite(r[k]) for k in names)]
        assert len(rows) == model["n"]
        assert [{"date": r["date"], "exit_date": r[f"exit_date_{h}"]} for r in rows] == row_ids[f"{pair}/h{h}"]
        x = np.array([[r[k] for k in model["features"]] for r in rows])
        y = np.array([r[f"y_{h}"] for r in rows])
        mean = x.mean(axis=0)
        scale = x.std(axis=0, ddof=0)
        scale = np.where(scale > 1e-12, scale, 1.)
        assert np.max(np.abs(mean - np.array(model["mean"]))) < 1e-13
        assert np.max(np.abs(scale - np.array(model["scale"]))) < 1e-13
        z = np.column_stack([np.ones(len(x)), (x - mean) / scale])
        regularizer = np.column_stack([np.zeros(x.shape[1]), np.eye(x.shape[1])]) * np.sqrt(protocol["ridge_alpha"])
        # Independent augmented least-squares path, not the original normal equation.
        beta = np.linalg.lstsq(np.vstack([z, regularizer]), np.r_[y, np.zeros(x.shape[1])], rcond=None)[0]
        error = float(np.max(np.abs(beta - np.array(model["ridge"]))))
        assert error < 1e-10, key
        logistic = np.array(model["logistic"])
        probability = 1 / (1 + np.exp(-np.clip(z @ logistic, -40, 40)))
        penalty = logistic.copy(); penalty[0] = 0
        gradient = z.T @ (probability - (y > 0).astype(float)) + penalty
        gradient_max = float(np.max(np.abs(gradient)))
        assert gradient_max < 1e-4, key
        checks.append({"key": key, "n": len(rows), "last_label_exit": max(r[f"exit_date_{h}"] for r in rows),
                       "independent_ridge_coefficient_error": error, "independent_logistic_gradient_max": gradient_max})
    rehearsal_paths = sorted((paper.ROOT / "演练记录").glob("*/record.json"))
    assert rehearsal_paths, "Retained live rehearsal required"
    record_path = rehearsal_paths[-1]
    record = paper.read(record_path)
    out = record_path.parent
    assert record["mode"] == "rehearsal" and len(record["predictions"]) == 9
    assert record["sources_sha256"] == paper.sha(out / "sources.json")
    items = {r["id"]: r for r in paper.read(out / "sources.json")}
    assert len(items) == 8 and all(r["ok"] for r in items.values())
    for item in items.values():
        assert paper.sha(out / item["raw_file"]) == item["sha256"]
    live_checks = []
    for pair, spec in protocol["pairs"].items():
        row = next(r for r in record["predictions"] if r["pair"] == pair)
        sy = paper.yahoo_frame(paper.read(out / items["yahoo_" + spec["stock"]]["raw_file"]))
        market = paper.tencent_frame(paper.read(out / items["tencent_sh000300"]["raw_file"]), "sh000300")
        dates = row["input_evidence"]["stock_history_dates"]
        close = pd.Series({d: sy[d]["adjclose"] for d in dates}).sort_index()
        mc = pd.Series({d: market[d]["close"] for d in dates}).sort_index()
        computed = {"stock_lag1": float(close.pct_change(fill_method=None).iloc[-1]),
                    "stock_lag5": float(close.pct_change(5, fill_method=None).iloc[-1]),
                    "stock_vol20": float(close.pct_change(fill_method=None).rolling(20).std(ddof=0).iloc[-1]),
                    "market_lag1": float(mc.pct_change(fill_method=None).iloc[-1]),
                    "market_lag5": float(mc.pct_change(5, fill_method=None).iloc[-1])}
        cid = "yahoo_" + spec["commodity"].replace("=", "_")
        commodity = paper.yahoo_frame(paper.read(out / items[cid]["raw_file"]))
        observed = dt.datetime.fromisoformat(items[cid]["received_at_utc"])
        eligible = sorted(d for d, r in commodity.items() if d < record["target_date"]
                          and dt.datetime.combine(dt.date.fromisoformat(d), dt.time(protocol["commodity_close_guard_new_york_hour"]), paper.NY) <= observed)
        cc = pd.Series({d: commodity[d]["close"] for d in eligible}).sort_index()
        new = cc.pct_change(fill_method=None).loc[row["input_evidence"]["previous_stock_session"]:]
        computed["commodity_new"] = float((1 + new).prod() - 1)
        computed["commodity_lag5"] = float(cc.pct_change(5, fill_method=None).iloc[-1])
        errors = {k: abs(value - row["features"][k]) for k, value in computed.items()}
        assert max(errors.values()) < 1e-12
        for pred in [r for r in record["predictions"] if r["pair"] == pair]:
            assert pred["features"] == row["features"]
            for name, estimate in pred["models"].items():
                fitted = models[f"{pair}/h{pred['horizon']}/{name}"]
                x = np.r_[1., [(computed[k] - fitted["mean"][i]) / fitted["scale"][i] for i, k in enumerate(fitted["features"])]]
                assert abs(float(np.dot(x, fitted["ridge"])) - estimate["gross_return_prediction"]) < 1e-12
        live_checks.append({"pair": pair, "independent_feature_errors": errors, "latest_commodity_label": eligible[-1]})
    report = {"generated_at_utc": paper.now().isoformat(), "bundle": str(bundle.relative_to(paper.ROOT)),
              "bundle_manifest_sha256": paper.sha(bundle / "manifest.json"), "model_checks": checks,
              "max_independent_ridge_error": max(r["independent_ridge_coefficient_error"] for r in checks),
              "max_logistic_gradient": max(r["independent_logistic_gradient_max"] for r in checks),
              "raw_response_hashes_verified": len(items), "rehearsal": str(out.relative_to(paper.ROOT)),
              "live_feature_checks": live_checks, "formal_days": len(paper.formal_records()), "passed": True}
    dest = paper.ROOT / "模型独立复核_20261202.json"
    paper.save(dest, report)
    print(json.dumps({"models_checked": len(checks), "max_independent_ridge_error": report["max_independent_ridge_error"],
                      "max_logistic_gradient": report["max_logistic_gradient"], "live_features_checked": len(live_checks) * 7,
                      "raw_response_hashes_verified": len(items), "formal_days": report["formal_days"], "report": str(dest)}, ensure_ascii=False))


if __name__ == "__main__":
    run()
