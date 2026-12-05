"""Frozen research models, one-shot collection and timestamped paper signals.

No credentials, trading APIs, background processes or clock override options.
Commands: freeze, run --mode rehearsal|preopen, evaluate --snapshot PATH.
"""
import argparse
import ast
import datetime as dt
import email.utils
import hashlib
import json
import math
import os
import shutil
import sys
import urllib.error
import urllib.parse
import urllib.request
from bisect import bisect_left
from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path
from zoneinfo import ZoneInfo

import numpy as np

ROOT = Path(__file__).resolve().parent
PROJECT = ROOT.parent
SH = ZoneInfo("Asia/Shanghai")
NY = ZoneInfo("America/New_York")
UTC = dt.timezone.utc
FUNCTIONS = {"standardize", "design", "sigmoid", "fit_models", "predict"}


def now():
    return dt.datetime.now(UTC)


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def read(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def save(path, obj):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("x", encoding="utf-8") as handle:
        json.dump(obj, handle, ensure_ascii=False, indent=2, allow_nan=False)
        handle.write("\n")
        handle.flush()
        os.fsync(handle.fileno())


def text_file(path, text):
    with Path(path).open("x", encoding="utf-8") as handle:
        handle.write(text)


def calendar(protocol):
    spec = protocol["calendar"]
    day, end = dt.date.fromisoformat(spec["start"]), dt.date.fromisoformat(spec["end"])
    result = []
    while day <= end:
        date = day.isoformat()
        if day.weekday() < 5 and not any(a <= date <= b for a, b in spec["holiday_ranges_inclusive"]):
            result.append(date)
        day += dt.timedelta(days=1)
    return result


def model_functions(source):
    tree = ast.parse(Path(source).read_text(encoding="utf-8"))
    selected = [node for node in tree.body if isinstance(node, ast.FunctionDef) and node.name in FUNCTIONS]
    if {node.name for node in selected} != FUNCTIONS:
        raise ValueError("Original model function set does not match")
    namespace = {"np": np}
    exec(compile(ast.Module(body=selected, type_ignores=[]), str(source), "exec"), namespace)
    return namespace


def train_rows(dataset, names, horizon, cutoff=None, first_pos=None):
    result = []
    for row in dataset["rows"]:
        y, exit_date = row.get(f"y_{horizon}"), row.get(f"exit_date_{horizon}")
        if not row.get("valid_features") or y is None or not exit_date:
            continue
        if cutoff is not None and exit_date > cutoff:
            continue
        if first_pos is not None and not row["pos"] + horizon < first_pos:
            continue
        if not all(row.get(k) is not None and math.isfinite(row[k]) for k in names + [f"y_{horizon}"]):
            raise ValueError("Non-finite training value in a marked valid row")
        result.append(row)
    return result


def freeze():
    protocol = read(ROOT / "protocol.json")
    stamp = now().strftime("%Y%m%dT%H%M%S%fZ")
    bundle = ROOT / "冻结版本" / stamp
    bundle.mkdir(parents=True, exist_ok=False)
    sources = {
        "protocol.json": ROOT / "protocol.json",
        "研究规则.md": ROOT / "研究规则.md",
        "paper.py": Path(__file__),
        "training_dataset.json": PROJECT / "预测研究数据/forecast_dataset.json",
        "original_model_definition.py": PROJECT / "原始数据/run_forecast_study.py",
        "original_forecast_results.json": PROJECT / "预测研究数据/forecast_results.json",
        "original_build_dataset.py": PROJECT / "原始数据/build_forecast_dataset.py",
    }
    for name in ["GC_F.json", "BZ_F.json", "CL_F.json", "600988.SS.json", "601857.SS.json",
                 "sh000300_2021_22.json", "sh000300_2023_24.json", "sh000300_2025_26.json"]:
        sources["upstream_sources/" + name] = PROJECT / "原始数据" / name
    for name, path in sources.items():
        dest = bundle / name
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(path, dest)
    data = read(bundle / "training_dataset.json")
    for name, expected in data["methodology"]["source_sha256"].items():
        copied = bundle / "upstream_sources" / name
        if copied.is_file() and sha(copied) != expected:
            raise ValueError("Training upstream source drift: " + name)
    assert data["methodology"]["base_features"] == protocol["base_features"]
    assert data["methodology"]["added_features"] == protocol["added_features"]
    funcs = model_functions(bundle / "original_model_definition.py")
    old = read(bundle / "original_forecast_results.json")
    cal_old = data["methodology"]["calendar"]
    fit_check = []
    models = {}
    rows_used = {}
    for pair, ds in data["datasets"].items():
        if pair not in protocol["pairs"]:
            continue
        for horizon in protocol["horizons"]:
            folds = [r for r in old["studies"][pair]["folds"] if r["horizon"] == horizon]
            fold = folds[-1]
            first = cal_old.index(fold["prediction_block_start"])
            historical = train_rows(ds, protocol["base_features"] + protocol["added_features"], horizon, first_pos=first)
            current = train_rows(ds, protocol["base_features"] + protocol["added_features"], horizon, cutoff=protocol["training_label_cutoff"])
            if len(current) < protocol["minimum_training_rows"]:
                raise ValueError("Insufficient frozen training rows")
            rows_used[f"{pair}/h{horizon}"] = [{"date": r["date"], "exit_date": r[f"exit_date_{horizon}"]} for r in current]
            for model_name in ["controls", "augmented"]:
                features = protocol["base_features"] + (protocol["added_features"] if model_name == "augmented" else [])
                def fit(rows):
                    return funcs["fit_models"](np.array([[r[k] for k in features] for r in rows]), np.array([r[f"y_{horizon}"] for r in rows]))
                refit = fit(historical)
                expected = np.array(fold[model_name + "_standardized_return_coefficients"])
                error = float(np.max(np.abs(refit["ridge"] - expected)))
                if error > 1e-10:
                    raise ValueError("Original fold coefficient reproduction failed")
                fit_check.append({"pair": pair, "horizon": horizon, "model": model_name,
                                  "historical_fold": fold["prediction_block_start"], "train_n": len(historical), "max_coefficient_error": error})
                fitted = fit(current)
                coefficients = {k: v.tolist() if isinstance(v, np.ndarray) else v for k, v in fitted.items()}
                key = f"{pair}/h{horizon}/{model_name}"
                models[key] = {"features": features, "n": len(current), "train_first_entry": current[0]["date"],
                               "train_last_entry": current[-1]["date"], "train_last_label_exit": max(r[f"exit_date_{horizon}"] for r in current), **coefficients}
    save(bundle / "models.json", models)
    save(bundle / "training_rows.json", rows_used)
    save(bundle / "original_reproduction.json", {"checks": fit_check, "max_coefficient_error": max(r["max_coefficient_error"] for r in fit_check)})
    manifest = {"version": protocol["version"], "frozen_at_utc": now().isoformat(),
                "model_count": len(models), "numpy_version": np.__version__, "python_version": sys.version.split()[0],
                "first_candidate_date": protocol["earliest_candidate_date"], "training_label_cutoff": protocol["training_label_cutoff"],
                "files": {str(p.relative_to(bundle)): sha(p) for p in sorted(bundle.rglob("*")) if p.is_file()},
                "historical_publication_times_certified": False}
    save(bundle / "manifest.json", manifest)
    pointer = {"bundle": str(bundle.relative_to(ROOT)), "manifest_sha256": sha(bundle / "manifest.json")}
    # A new version is explicit; never replace an already active version silently.
    save(ROOT / "active_version.json", pointer)
    print(json.dumps({"bundle": str(bundle), "models": len(models), "reproduction_checks": len(fit_check),
                      "max_reproduction_error": max(r["max_coefficient_error"] for r in fit_check)}, ensure_ascii=False))


def active():
    pointer = read(ROOT / "active_version.json")
    bundle = (ROOT / pointer["bundle"]).resolve()
    if not bundle.is_relative_to(ROOT.resolve()):
        raise ValueError("Bundle path escapes research directory")
    if sha(bundle / "manifest.json") != pointer["manifest_sha256"]:
        raise ValueError("Frozen manifest hash mismatch")
    manifest = read(bundle / "manifest.json")
    for rel, expected in manifest["files"].items():
        if sha(bundle / rel) != expected:
            raise ValueError("Frozen input hash mismatch: " + rel)
    if sha(Path(__file__)) != manifest["files"]["paper.py"]:
        raise ValueError("Runtime script changed after freeze; create a new explicit version")
    return bundle, manifest, read(bundle / "protocol.json"), read(bundle / "models.json")


def deadline(date, protocol):
    return dt.datetime.fromisoformat(date + "T" + protocol["input_deadline_exclusive"]).replace(tzinfo=SH)


def eligibility(at, date, protocol, frozen_at):
    reasons = []
    local = at.astimezone(SH)
    cal = calendar(protocol)
    if date != local.date().isoformat():
        reasons.append("target_is_not_actual_local_date")
    if date not in cal:
        reasons.append("outside_verified_trading_calendar_or_closed")
    if date < protocol["earliest_candidate_date"]:
        reasons.append("before_first_candidate_date")
    if local.time() < dt.time.fromisoformat(protocol["input_window_start"]) or local >= deadline(date, protocol):
        reasons.append("outside_preopen_window")
    if dt.datetime.fromisoformat(frozen_at) >= at:
        reasons.append("model_not_frozen_before_signal")
    if date in cal and protocol["earliest_candidate_date"] in cal:
        age = cal.index(date) - cal.index(protocol["earliest_candidate_date"])
        if age >= protocol["max_model_age_sessions"]:
            reasons.append("model_version_expired")
        if cal.index(date) + max(protocol["horizons"]) >= len(cal):
            reasons.append("exit_dates_beyond_verified_calendar")
    return reasons


def source_specs():
    specs = []
    for symbol in ["GC=F", "BZ=F", "CL=F", "600988.SS", "601857.SS"]:
        specs.append({"id": "yahoo_" + symbol.replace("=", "_"), "provider": "yahoo", "symbol": symbol,
                      "url": "https://query1.finance.yahoo.com/v8/finance/chart/" + urllib.parse.quote(symbol, safe="") + "?range=3mo&interval=1d&events=div%2Csplits"})
    for symbol in ["sh600988", "sh601857", "sh000300"]:
        specs.append({"id": "tencent_" + symbol, "provider": "tencent", "symbol": symbol,
                      "url": "https://web.ifzq.gtimg.cn/appstock/app/fqkline/get?" + urllib.parse.urlencode({"param": f"{symbol},day,,,70,"})})
    return specs


def fetch(spec, out):
    start = now()
    item = {**spec, "started_at_utc": start.isoformat(), "ok": False}
    try:
        req = urllib.request.Request(spec["url"], headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(req, timeout=20) as response:
            body = response.read(2 * 1024 * 1024 + 1)
            received = now()
            item.update({"http_status": response.status, "http_date": response.headers.get("Date"), "final_url": response.url})
        if len(body) > 2 * 1024 * 1024:
            raise ValueError("Response size exceeds bound")
        name = spec["id"] + ".raw"
        (out / name).write_bytes(body)
        item.update({"raw_file": name, "bytes": len(body), "sha256": sha(out / name)})
        parsed = json.loads(body)
        if spec["provider"] == "yahoo":
            obj = parsed["chart"]["result"][0]
            if obj["meta"].get("symbol") != spec["symbol"]:
                raise ValueError("Unexpected Yahoo symbol")
        elif parsed.get("code") != 0 or not parsed.get("data", {}).get(spec["symbol"], {}).get("day"):
            raise ValueError("Missing unadjusted Tencent day bars")
        item["ok"] = True
    except urllib.error.HTTPError as exc:
        received = now()
        body = exc.read(1024 * 1024)
        name = spec["id"] + ".error.raw"
        (out / name).write_bytes(body)
        item.update({"http_status": exc.code, "raw_file": name, "sha256": sha(out / name), "error": f"HTTP {exc.code}"})
    except Exception as exc:
        received = now()
        item["error"] = f"{type(exc).__name__}: {exc}"
    item["received_at_utc"] = received.isoformat()
    item["elapsed_seconds"] = (received - start).total_seconds()
    return item


def collect(out):
    with ThreadPoolExecutor(max_workers=3) as pool:
        items = list(pool.map(lambda spec: fetch(spec, out), source_specs()))
    save(out / "sources.json", items)
    return items


def check_source(item, out, protocol):
    if not item["ok"]:
        raise ValueError(item.get("error", "request_failed"))
    if sha(out / item["raw_file"]) != item["sha256"]:
        raise ValueError("Raw response hash mismatch")
    if not item.get("http_date"):
        raise ValueError("HTTP server clock absent")
    server = email.utils.parsedate_to_datetime(item["http_date"])
    received = dt.datetime.fromisoformat(item["received_at_utc"])
    if abs((received - server).total_seconds()) > protocol["max_server_clock_skew_seconds"]:
        raise ValueError("HTTP clock skew exceeds fixed bound")
    if item["elapsed_seconds"] > protocol["max_request_elapsed_seconds"]:
        raise ValueError("Request elapsed time exceeds fixed bound")
    payload = json.loads((out / item["raw_file"]).read_bytes())
    if item["provider"] == "yahoo":
        market_time = payload["chart"]["result"][0]["meta"].get("regularMarketTime")
        if market_time is not None and dt.datetime.fromtimestamp(market_time, UTC) > received:
            raise ValueError("Vendor quote time is after client receipt")
    return payload


def yahoo_frame(payload):
    obj = payload["chart"]["result"][0]
    tz = ZoneInfo(obj["meta"]["exchangeTimezoneName"])
    quote = obj["indicators"]["quote"][0]
    adj = obj["indicators"].get("adjclose", [{}])[0].get("adjclose")
    result = {}
    for i, timestamp in enumerate(obj["timestamp"]):
        date = dt.datetime.fromtimestamp(timestamp, tz).date().isoformat()
        if date in result:
            raise ValueError("Duplicate Yahoo daily label")
        result[date] = {k: quote[k][i] for k in ["open", "close", "high", "low", "volume"]}
        result[date]["adjclose"] = adj[i] if adj is not None else None
    return result


def tencent_frame(payload, symbol):
    result = {}
    for row in payload["data"][symbol]["day"]:
        if row[0] in result:
            raise ValueError("Duplicate Tencent daily label")
        result[row[0]] = {k: float(value) for k, value in zip(["open", "close", "high", "low", "volume"], row[1:6])}
    return result


def finite_positive(value):
    return isinstance(value, (float, int)) and math.isfinite(value) and value > 0


def valid_bar(row, require_adj=False):
    if not row or not all(finite_positive(row.get(k)) for k in ["open", "close", "high", "low", "volume"]):
        return False
    if not row["low"] <= min(row["open"], row["close"]) <= max(row["open"], row["close"]) <= row["high"]:
        return False
    return not require_adj or finite_positive(row.get("adjclose"))


def cent(value):
    return Decimal(str(value)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def commodity_features(rows, previous_stock_date, target_date, observed, protocol):
    dates = []
    excluded = []
    for date in sorted(rows):
        row = rows[date]
        guard = dt.datetime.combine(dt.date.fromisoformat(date), dt.time(protocol["commodity_close_guard_new_york_hour"]), NY)
        if date >= target_date or date > observed.astimezone(NY).date().isoformat() or guard > observed:
            excluded.append(date)
        elif not finite_positive(row.get("close")):
            raise ValueError("Missing or invalid commodity close inside eligible history")
        else:
            dates.append(date)
    first = bisect_left(dates, previous_stock_date)
    if not dates or first >= len(dates):
        raise ValueError("no_new_observed_commodity_bar")
    if first < 1 or len(dates) < 6:
        raise ValueError("commodity_denominator_history_missing")
    newest = dates[-1]
    needed = sorted(set(dates[first - 1:] + [dates[-6]]))
    feature = {"commodity_new": rows[newest]["close"] / rows[dates[first - 1]]["close"] - 1,
               "commodity_lag5": rows[newest]["close"] / rows[dates[-6]]["close"] - 1}
    return feature, {"new_bar_count": len(dates) - first, "last_bar_label": newest,
                     "new_return_denominator_date": dates[first - 1], "lag5_denominator_date": dates[-6],
                     "all_required_price_dates": needed, "excluded_dates": excluded,
                     "price_semantics": protocol["input_field_contract"], "final_settlement_certified": False}


def features_for(pair, date, items, out, protocol):
    spec = protocol["pairs"][pair]
    stock_id = "yahoo_" + spec["stock"]
    stock_tencent = "sh" + spec["stock"].split(".")[0]
    commodity_id = "yahoo_" + spec["commodity"].replace("=", "_")
    by_id = {r["id"]: r for r in items}
    required = [stock_id, "tencent_" + stock_tencent, "tencent_sh000300", commodity_id]
    payload = {key: check_source(by_id[key], out, protocol) for key in required}
    stock = yahoo_frame(payload[stock_id])
    check = tencent_frame(payload["tencent_" + stock_tencent], stock_tencent)
    market = tencent_frame(payload["tencent_sh000300"], "sh000300")
    commodity = yahoo_frame(payload[commodity_id])
    cal = calendar(protocol)
    if date not in cal or cal.index(date) < 26:
        raise ValueError("Target outside verified calendar/history")
    history = cal[cal.index(date) - 26:cal.index(date)]
    previous = history[-1]
    closes = []
    market_closes = []
    for day in history:
        if not valid_bar(stock.get(day), require_adj=True) or not valid_bar(check.get(day)) or not valid_bar(market.get(day)):
            raise ValueError("missing_or_invalid_stock_market_history:" + day)
        if any(cent(stock[day][key]) != cent(check[day][key]) for key in ["open", "high", "low", "close"]):
            raise ValueError("cross_vendor_stock_ohlc_mismatch:" + day)
        closes.append(stock[day]["adjclose"])
        market_closes.append(market[day]["close"])
    values = {"stock_lag1": closes[-1] / closes[-2] - 1,
              "stock_lag5": closes[-1] / closes[-6] - 1,
              "stock_vol20": float(np.std(np.array(closes[-20:]) / np.array(closes[-21:-1]) - 1, ddof=0)),
              "market_lag1": market_closes[-1] / market_closes[-2] - 1,
              "market_lag5": market_closes[-1] / market_closes[-6] - 1}
    extra, detail = commodity_features(commodity, previous, date, dt.datetime.fromisoformat(by_id[commodity_id]["received_at_utc"]), protocol)
    values.update(extra)
    if not all(math.isfinite(x) for x in values.values()):
        raise ValueError("Non-finite live feature")
    return values, {"previous_stock_session": previous, "stock_history_dates": history,
                    "commodity": detail, "source_ids": required, "stock_reference_close_raw": stock[previous]["close"]}


def forecast(model, values):
    x = np.array([values[k] for k in model["features"]])
    z = np.r_[1., (x - np.array(model["mean"])) / np.array(model["scale"])]
    ret = float(z @ np.array(model["ridge"]))
    prob = float(1 / (1 + np.exp(-np.clip(z @ np.array(model["logistic"]), -40, 40))))
    return {"gross_return_prediction": ret, "positive_return_probability": prob}


def publish(candidate, date, protocol, at_check):
    if at_check >= deadline(date, protocol):
        raise ValueError("record_ready_after_deadline")
    dest = ROOT / "正式记录" / (date + ".json")
    dest.parent.mkdir(exist_ok=True)
    os.link(candidate, dest)  # Exclusive publication: fails if this date exists.
    completed = now()
    if completed >= deadline(date, protocol):
        dest.unlink()
        raise ValueError("publication_completed_after_deadline")
    receipt = {"record_sha256": sha(dest), "published_at_utc": completed.isoformat(),
               "deadline_beijing": deadline(date, protocol).isoformat(), "local_clock_evidence_only": True,
               "record": str(dest.relative_to(ROOT))}
    save(ROOT / "发布凭据" / (date + ".json"), receipt)
    return receipt


def run(mode):
    started = now()
    bundle, manifest, protocol, models = active()
    date = started.astimezone(SH).date().isoformat()
    out = ROOT / ("演练记录" if mode == "rehearsal" else "盘前运行") / started.strftime("%Y%m%dT%H%M%S%fZ")
    out.mkdir(parents=True, exist_ok=False)
    reasons = eligibility(started, date, protocol, manifest["frozen_at_utc"])
    record = {"mode": mode, "target_date": date, "started_at_utc": started.isoformat(),
              "source_run_directory": str(out.relative_to(ROOT)),
              "bundle": str(bundle.relative_to(ROOT)), "bundle_manifest_sha256": sha(bundle / "manifest.json"),
              "protocol_sha256": sha(bundle / "protocol.json"), "preopen_gate_reasons": reasons,
              "predictions": [], "skipped_pairs": [], "actual_orders": 0,
              "execution_status": "signal_only_no_execution_or_realized_profit_claim"}
    if mode == "preopen" and reasons:
        record.update({"status": "blocked_before_collection", "completed_at_utc": now().isoformat()})
        save(out / "record.json", record)
        print(json.dumps({"status": record["status"], "reasons": reasons, "record": str(out / "record.json")}, ensure_ascii=False))
        return
    items = collect(out)
    record["sources_sha256"] = sha(out / "sources.json")
    cal = calendar(protocol)
    for pair in protocol["pairs"]:
        try:
            values, detail = features_for(pair, date, items, out, protocol)
            for horizon in protocol["horizons"]:
                exit_pos = cal.index(date) + horizon
                result = {"pair": pair, "role": protocol["pairs"][pair]["role"], "horizon": horizon,
                          "target_date": date, "planned_exit_date": cal[exit_pos] if exit_pos < len(cal) else None,
                          "features": values, "input_evidence": detail, "models": {}}
                for name in ["controls", "augmented"]:
                    fitted = models[f"{pair}/h{horizon}/{name}"]
                    estimate = forecast(fitted, values)
                    estimate["above_fixed_hurdle"] = estimate["gross_return_prediction"] > protocol["entry_hurdle_strict"]
                    estimate["paper_entry_candidate"] = horizon == 2 and estimate["above_fixed_hurdle"]
                    result["models"][name] = estimate
                constant = models[f"{pair}/h{horizon}/controls"]
                result["constant"] = {"gross_return_prediction": constant["train_mean"], "positive_return_probability": constant["train_positive_rate"]}
                record["predictions"].append(result)
        except Exception as exc:
            record["skipped_pairs"].append({"pair": pair, "reason": f"{type(exc).__name__}: {exc}", "both_models_skipped": True})
    completed = now()
    record["completed_at_utc"] = completed.isoformat()
    record["status"] = "rehearsal_excluded_from_formal_sample" if mode == "rehearsal" else "candidate_ready_for_publication"
    save(out / "record.json", record)
    receipt = None
    if mode == "preopen":
        try:
            final_reasons = eligibility(now(), date, protocol, manifest["frozen_at_utc"])
            if final_reasons:
                raise ValueError(",".join(final_reasons))
            if any(dt.datetime.fromisoformat(x["received_at_utc"]) >= deadline(date, protocol) for x in items):
                raise ValueError("input_received_after_deadline")
            receipt = publish(out / "record.json", date, protocol, now())
            save(out / "publication_result.json", {"status": "formally_published", "receipt": receipt})
        except Exception as exc:
            save(out / "publication_result.json", {"status": "not_published", "reason": f"{type(exc).__name__}: {exc}"})
    report = ["# 盘前流程运行记录", "", f"实际开始时间：{started.astimezone(SH).isoformat()}",
              f"模式：{mode}；目标日期：{date}。", f"成功响应：{sum(i['ok'] for i in items)}/{len(items)}。",
              f"预测配对/窗口记录：{len(record['predictions'])}；跳过配对：{len(record['skipped_pairs'])}。",
              f"正式发布：{'是' if receipt else '否'}；真实订单：0。", "",
              "演练记录永久排除于正式评价。输出是模型毛收益估计，不是买入建议或已实现收益。", "",
              "盘前资格拦截原因：" + (", ".join(reasons) if reasons else "开始检查未发现"), ""]
    report.extend("- " + r["pair"] + ": " + r["reason"] for r in record["skipped_pairs"])
    text_file(out / "运行说明.md", "\n".join(report) + "\n")
    print(json.dumps({"mode": mode, "sources_passed": sum(i["ok"] for i in items), "prediction_pair_horizon_rows": len(record["predictions"]),
                      "skipped_pairs": record["skipped_pairs"], "formal_publication": receipt is not None,
                      "record": str(out / "record.json"), "report": str(out / "运行说明.md")}, ensure_ascii=False))


def formal_records():
    result = []
    for path in sorted((ROOT / "正式记录").glob("*.json")):
        receipt = read(ROOT / "发布凭据" / path.name)
        if receipt["record_sha256"] != sha(path):
            raise ValueError("Published record hash mismatch")
        record = read(path)
        if record["mode"] != "preopen":
            raise ValueError("Rehearsal record found in formal directory")
        bundle = ROOT / record["bundle"]
        if sha(bundle / "manifest.json") != record["bundle_manifest_sha256"]:
            raise ValueError("Formal record bundle drift")
        protocol = read(bundle / "protocol.json")
        manifest = read(bundle / "manifest.json")
        for rel, expected in manifest["files"].items():
            if sha(bundle / rel) != expected:
                raise ValueError("Formal frozen input hash mismatch: " + rel)
        if sha(bundle / "protocol.json") != record["protocol_sha256"]:
            raise ValueError("Formal protocol hash mismatch")
        if eligibility(dt.datetime.fromisoformat(record["started_at_utc"]), record["target_date"], protocol, manifest["frozen_at_utc"]):
            raise ValueError("Formal run did not start in an eligible window")
        if dt.datetime.fromisoformat(record["completed_at_utc"]) >= deadline(record["target_date"], protocol):
            raise ValueError("Formal predictions completed after deadline")
        source_dir = (ROOT / record["source_run_directory"]).resolve()
        if not source_dir.is_relative_to(ROOT.resolve()) or sha(source_dir / "sources.json") != record["sources_sha256"]:
            raise ValueError("Formal source manifest hash mismatch")
        for source in read(source_dir / "sources.json"):
            if dt.datetime.fromisoformat(source["received_at_utc"]) >= deadline(record["target_date"], protocol):
                raise ValueError("Formal input received after deadline")
            if source.get("raw_file") and sha(source_dir / source["raw_file"]) != source["sha256"]:
                raise ValueError("Formal raw source hash mismatch")
        if dt.datetime.fromisoformat(receipt["published_at_utc"]) >= deadline(record["target_date"], protocol):
            raise ValueError("Late record found in formal directory")
        if record["preopen_gate_reasons"]:
            raise ValueError("Ineligible formal record")
        result.append((record, protocol))
    return result


def evaluate(snapshot=None):
    records = formal_records()
    out = ROOT / "评价记录" / now().strftime("%Y%m%dT%H%M%S%fZ")
    out.mkdir(parents=True, exist_ok=False)
    results = []
    if records and snapshot is None:
        raise ValueError("Provide an actual retained run directory with --snapshot; no unseen prices are assumed")
    source_rows = read(Path(snapshot) / "sources.json") if records else []
    source_map = {r["id"]: r for r in source_rows}
    local = now().astimezone(SH)
    for record, protocol in records:
        cal = calendar(protocol)
        for pred in record["predictions"]:
            stock = protocol["pairs"][pred["pair"]]["stock"]
            source = source_map.get("yahoo_" + stock)
            prices = yahoo_frame(check_source(source, Path(snapshot), protocol)) if source else {}
            entry_date = record["target_date"]
            for h in [0, pred["horizon"]]:
                # T0 is recorded once per pair, alongside the primary h2 record.
                if h == 0 and pred["horizon"] != 2:
                    continue
                end = cal[cal.index(entry_date) + h]
                item = {"pair": pred["pair"], "entry_date": entry_date, "horizon": h, "exit_date": end}
                if end > local.date().isoformat() or (end == local.date().isoformat() and local.time() < dt.time(15, 30)):
                    item["status"] = "not_matured"
                elif source is not None and dt.datetime.fromisoformat(source["received_at_utc"]) < dt.datetime.fromisoformat(end + "T15:30:00").replace(tzinfo=SH):
                    item["status"] = "outcome_source_received_before_close_buffer"
                elif not valid_bar(prices.get(entry_date), True) or not valid_bar(prices.get(end), True):
                    item["status"] = "missing_or_suspended_price"
                else:
                    entry, exit_row = prices[entry_date], prices[end]
                    adjusted_entry = entry["open"] * entry["adjclose"] / entry["close"]
                    actual = exit_row["adjclose"] / adjusted_entry - 1
                    item.update({"status": "observed_price_outcome_not_fill", "adjusted_return": actual,
                                 "raw_price_return": exit_row["close"] / entry["open"] - 1,
                                 "outcome_source_sha256": source["sha256"], "actual_execution_verified": False})
                    if h:
                        item["squared_errors"] = {name: (actual - p["gross_return_prediction"]) ** 2 for name, p in pred["models"].items()}
                        item["brier"] = {name: (float(actual > 0) - p["positive_return_probability"]) ** 2 for name, p in pred["models"].items()}
                results.append(item)
    metrics = {}
    for pair in sorted({r["pair"] for r in results}):
        for h in [1, 2, 3]:
            rows = [r for r in results if r["pair"] == pair and r["horizon"] == h and r["status"] == "observed_price_outcome_not_fill"]
            if not rows:
                continue
            base_mse = float(np.mean([r["squared_errors"]["controls"] for r in rows]))
            aug_mse = float(np.mean([r["squared_errors"]["augmented"] for r in rows]))
            metrics[f"{pair}/h{h}"] = {"paired_observations": len(rows), "controls_mse": base_mse, "augmented_mse": aug_mse,
                                      "relative_mse_improvement": 1 - aug_mse / base_mse if base_mse > 0 else None,
                                      "brier_improvement": float(np.mean([r["brier"]["controls"] - r["brier"]["augmented"] for r in rows])),
                                      "confidence_interval": None, "status": "descriptive_only_no_stability_or_profit_claim"}
    save(out / "evaluation.json", {"generated_at_utc": now().isoformat(), "formal_days": len(records),
                                    "rehearsals_included": 0, "outcomes": results, "paired_metrics": metrics, "realized_strategy_profit_computed": False})
    text_file(out / "评价状态.md", "# 前瞻评价状态\n\n" + f"正式记录交易日：{len(records)}。演练纳入：0。\n\n" +
              ("尚无正式前瞻样本，不计算胜率、超额收益或盈利结论。\n" if not records else "仅登记到期价格结果；不代表已实现成交或现金收益。\n"))
    print(json.dumps({"formal_days": len(records), "outcome_rows": len(results), "rehearsals_included": 0,
                      "report": str(out / "评价状态.md")}, ensure_ascii=False))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("freeze")
    rp = sub.add_parser("run")
    rp.add_argument("--mode", choices=["rehearsal", "preopen"], required=True)
    ep = sub.add_parser("evaluate")
    ep.add_argument("--snapshot", type=Path)
    args = parser.parse_args()
    if args.command == "freeze":
        freeze()
    elif args.command == "run":
        run(args.mode)
    else:
        evaluate(args.snapshot)


if __name__ == "__main__":
    main()
