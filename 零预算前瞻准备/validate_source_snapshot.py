"""Validate retained bytes and compare raw OHLC; do not generate signals."""
import datetime as dt
import hashlib
import json
import math
import sys
from collections import Counter
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path
from zoneinfo import ZoneInfo

FIELDS = ["open", "high", "low", "close"]


def cents(value):
    return Decimal(str(value)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def yahoo_bars(path):
    obj = json.loads(path.read_bytes())["chart"]["result"][0]
    tz = ZoneInfo(obj["meta"]["exchangeTimezoneName"])
    q = obj["indicators"]["quote"][0]
    rows = [{"date": dt.datetime.fromtimestamp(t, tz).date().isoformat(),
             **{f: q[f][i] for f in FIELDS}} for i, t in enumerate(obj["timestamp"])]
    return rows, obj["meta"]


def tencent_bars(path, symbol):
    rows = json.loads(path.read_bytes())["data"][symbol]["day"]
    return [{"date": r[0], "open": float(r[1]), "close": float(r[2]),
             "high": float(r[3]), "low": float(r[4])} for r in rows]


def inspect(rows):
    invalid = []
    for r in rows:
        values = [r[f] for f in FIELDS]
        if not all(isinstance(x, (float, int)) and math.isfinite(x) and x > 0 for x in values):
            invalid.append({"date": r["date"], "issue": "missing_or_invalid_ohlc"})
        elif not r["low"] <= min(r["open"], r["close"]) <= max(r["open"], r["close"]) <= r["high"]:
            invalid.append({"date": r["date"], "issue": "inconsistent_ohlc_order"})
    dates = [r["date"] for r in rows]
    return {"rows": len(rows), "first_date": min(dates), "last_date": max(dates),
            "duplicate_dates": [d for d, n in Counter(dates).items() if n > 1],
            "dates_sorted": dates == sorted(dates), "invalid_ohlc": invalid,
            "at_least_26_ohlc_rows": len(rows) >= 26,
            "full_training_history_verified": False}


def run(out):
    manifest = json.loads((out / "manifest.json").read_text())
    inputs = {}
    summaries = {}
    sha_passes = 0
    for record in manifest["results"]:
        if not record["ok"]:
            summaries[record["id"]] = {"request_failed": True, "error": record.get("error")}
            continue
        path = out / record["raw_file"]
        assert hashlib.sha256(path.read_bytes()).hexdigest() == record["sha256"], path.name
        sha_passes += 1
        if record["id"].startswith("yahoo_"):
            rows, meta = yahoo_bars(path)
        else:
            rows = tencent_bars(path, record["parsed"]["provider_symbol"])
            meta = None
        summaries[record["id"]] = inspect(rows)
        inputs[record["id"]] = {r["date"]: r for r in rows}
        if record["id"] in ["yahoo_GC_F", "yahoo_BZ_F", "yahoo_CL_F"]:
            end = (meta.get("currentTradingPeriod") or {}).get("regular", {}).get("end")
            received = dt.datetime.fromisoformat(record["response_completed_at_utc"])
            session_end = dt.datetime.fromtimestamp(end, dt.timezone.utc) if end else None
            summaries[record["id"]].update({
                "metadata_session_end_utc": session_end.isoformat() if session_end else None,
                "current_session_ends_after_receipt": session_end > received if session_end else None,
                "latest_bar_formally_accepted": False,
                "latest_bar_status": "excluded_from_features_pending_session_and_field_validation",
                "exact_contract_history_verified": False})
    comparisons = {}
    for symbol in ["600988", "601857", "000300"]:
        y = inputs.get("yahoo_" + symbol + ".SS", {})
        t = inputs.get("tencent_sh" + symbol, {})
        common = sorted(set(y) & set(t))
        diffs = []
        missing = []
        for d in common:
            for field in FIELDS:
                a, b = y[d][field], t[d][field]
                if a is None or b is None:
                    missing.append({"date": d, "field": field})
                elif cents(a) != cents(b):
                    diffs.append({"date": d, "field": field, "yahoo": a, "tencent": b})
        comparisons[symbol] = {"shared_dates": len(common), "compared_ohlc_cells": len(common) * 4,
                               "different_to_cent": diffs, "missing_comparisons": missing,
                               "yahoo_only_dates": sorted(set(y) - set(t)), "tencent_only_dates": sorted(set(t) - set(y)),
                               "interpretation": "agreement is not proof of independent source, official accuracy or execution"}
    result = {"manifest_file": "manifest.json", "manifest_sha256": hashlib.sha256((out / "manifest.json").read_bytes()).hexdigest(),
              "raw_response_hashes_verified": sha_passes, "sources": summaries, "raw_ohlc_comparisons": comparisons,
              "formal_forecasts": 0, "historical_availability_certified": False,
              "status": "sample_validated_with_explicit_gaps_not_enrolled"}
    (out / "sample_validation.json").write_text(json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False), encoding="utf-8")
    report = ["# 零预算免费行情样本验收", "", "日期：2026-12-01（北京时间）。本次结果只对应所附原始响应。", "",
              f"已核对{sha_passes}份响应的SHA-256。联网和格式测试通过，不等于完整数据验收或正式试验已启动。", "",
              "| 来源 | 日线条数 | 区间 | OHLC异常 | 重复日期 |", "|---|---:|---|---:|---:|"]
    for name, s in summaries.items():
        if not s.get("request_failed"):
            report.append(f"| {name} | {s['rows']} | {s['first_date']}至{s['last_date']} | {len(s['invalid_ohlc'])} | {len(s['duplicate_dates'])} |")
    report.extend(["", "## A股未复权OHLC对照", "", "价格按分比较，仅用于过滤浮点尾差；不覆盖原始数据。成交量单位未统一，不混比。", ""])
    for symbol, c in comparisons.items():
        report.append(f"- {symbol}：重叠{c['shared_dates']}日，比较{c['compared_ohlc_cells']}项OHLC，按分不一致{len(c['different_to_cent'])}项，缺失比较{len(c['missing_comparisons'])}项。")
    report.extend(["", "## 来源选择与尚未通过的条件", "",
                   "- Yahoo沪深300样本仅返回1条，不能支持前5日市场收益；不因HTTP成功就判为可用。腾讯返回70条，可作为市场因子候选，但正式模型训练与历史接口口径仍需单独冻结。",
                   "- 三个商品最新日线标签均为2026-12-01；它们不因已有close字段就成为完整收盘日线。最新条未纳入特征，具体合约、日线字段及会话结束口径尚未认证。",
                   "- 所有响应实际接收于12月1日晚间，不能用于补发当日09:10前的预测。旧历史接收时间仍未知。",
                   "- 当前保存的是来源候选及样本；尚未启用正式信号生成，没有自动采集或真实下单。佣金仍为模拟假设。",
                   "- 下一步是冻结可复跑模型及训练输入、确定商品字段与未完成日线排除规则，再于实际盘前生成并存档基准/增强信号。不能承诺次日一定已有合格预测。"])
    (out / "样本验收结果.md").write_text("\n".join(report) + "\n", encoding="utf-8")
    print(json.dumps({"hashes_verified": sha_passes, "bar_counts": {k: v.get('rows') for k, v in summaries.items()},
                      "comparisons": {k: {"days": v['shared_dates'], "differences": len(v['different_to_cent'])} for k, v in comparisons.items()},
                      "report": str(out / "样本验收结果.md")}, ensure_ascii=False))


if __name__ == "__main__":
    run(Path(sys.argv[1]).resolve())
