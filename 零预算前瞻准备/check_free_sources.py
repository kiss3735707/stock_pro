"""One-shot public-source preflight; never places orders or schedules work.

Raw responses are retained with observed receipt times. Daily bar timestamps
remain date labels; this script does not certify past availability or generate
forecasts. A successful HTTP request is only a connectivity/format check.
"""
import datetime as dt
import hashlib
import json
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parent
SH = ZoneInfo("Asia/Shanghai")
UTC = dt.timezone.utc


def now():
    return dt.datetime.now(UTC)


def write_json(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False), encoding="utf-8")


def inspect_yahoo(body, received):
    payload = json.loads(body)
    chart = payload.get("chart", {})
    if chart.get("error") or not chart.get("result"):
        raise ValueError(str(chart.get("error") or "missing chart result"))
    obj = chart["result"][0]
    meta = obj["meta"]
    tz = ZoneInfo(meta["exchangeTimezoneName"])
    closes = obj["indicators"]["quote"][0]["close"]
    bars = [(t, closes[i]) for i, t in enumerate(obj.get("timestamp", [])) if closes[i] is not None]
    if not bars:
        raise ValueError("No nonmissing daily closes")
    quote_time = meta.get("regularMarketTime")
    quote_dt = dt.datetime.fromtimestamp(quote_time, UTC) if quote_time else None
    return {
        "provider_symbol": meta.get("symbol"),
        "daily_bars_with_close": len(bars),
        "latest_bar_date_label": dt.datetime.fromtimestamp(bars[-1][0], tz).date().isoformat(),
        "bar_timestamp_meaning": "vendor_daily_bar_label_not_publication_time",
        "regular_market_time_utc": quote_dt.isoformat() if quote_dt else None,
        "regular_market_time_is_daily_close_first_publication": False,
        "metadata_quote_time_after_receipt": quote_dt > received if quote_dt else None,
        "quote_age_seconds": (received - quote_dt).total_seconds() if quote_dt else None,
        "historical_bar_first_publication_times_provided": False,
        "historical_contract_mapping_and_revision_ids_verified": False,
        "complete_session_or_final_settlement_certified": False,
        "data_license_and_ongoing_access_verified": False,
    }


def inspect_tencent(body, symbol):
    payload = json.loads(body)
    if payload.get("code") != 0:
        raise ValueError("Tencent nonzero or missing result code")
    bars = payload.get("data", {}).get(symbol, {}).get("day", [])
    if not bars:
        raise ValueError("Unadjusted daily bars missing")
    return {
        "provider_symbol": symbol,
        "unadjusted_daily_bars": len(bars),
        "latest_bar_date_label": bars[-1][0],
        "bar_timestamp_meaning": "vendor_daily_bar_date_not_publication_time",
        "historical_bar_first_publication_times_provided": False,
        "data_license_and_ongoing_access_verified": False,
    }


def fetch(spec, out):
    started = now()
    item = {"id": spec["id"], "source_url": spec["url"], "request_started_at_utc": started.isoformat(), "ok": False}
    try:
        request = urllib.request.Request(spec["url"], headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(request, timeout=18) as response:
            body = response.read(8 * 1024 * 1024 + 1)
            received = now()
            item.update({"http_status": response.status, "final_url": response.url,
                         "response_headers": {k: response.headers.get(k) for k in ["Date", "Last-Modified", "ETag", "Content-Type"]}})
            if len(body) > 8 * 1024 * 1024:
                raise ValueError("Response exceeded 8MiB safety bound")
            raw_name = spec["id"] + ".raw"
            (out / raw_name).write_bytes(body)
            item.update({"raw_file": raw_name, "bytes": len(body), "sha256": hashlib.sha256(body).hexdigest()})
        item["parsed"] = inspect_yahoo(body, received) if spec["provider"] == "yahoo" else inspect_tencent(body, spec["symbol"])
        item["ok"] = True
    except urllib.error.HTTPError as exc:
        received = now()
        body = exc.read(1024 * 1024)
        raw_name = spec["id"] + ".http_error.raw"
        (out / raw_name).write_bytes(body)
        item.update({"http_status": exc.code, "raw_file": raw_name, "bytes": len(body),
                     "sha256": hashlib.sha256(body).hexdigest(), "error": f"HTTPError: {exc.code}"})
    except Exception as exc:
        received = now()
        item["error"] = f"{type(exc).__name__}: {exc}"
    item.update({"response_completed_at_utc": received.isoformat(), "response_completed_at_beijing": received.astimezone(SH).isoformat(),
                 "elapsed_seconds": (received - started).total_seconds(), "past_preopen_availability_certified": False})
    return item


def run():
    stamp = now().strftime("%Y%m%dT%H%M%S%fZ")
    out = ROOT / "采集测试" / stamp
    out.mkdir(parents=True, exist_ok=False)
    specs = []
    for symbol in ["GC=F", "BZ=F", "CL=F", "600988.SS", "601857.SS", "000300.SS"]:
        url = "https://query1.finance.yahoo.com/v8/finance/chart/" + urllib.parse.quote(symbol, safe="") + "?range=3mo&interval=1d&events=div%2Csplits"
        specs.append({"id": "yahoo_" + symbol.replace("=", "_"), "provider": "yahoo", "symbol": symbol, "url": url})
    for symbol in ["sh600988", "sh601857", "sh000300"]:
        specs.append({"id": "tencent_" + symbol, "provider": "tencent", "symbol": symbol,
                      "url": f"https://web.ifzq.gtimg.cn/appstock/app/fqkline/get?param={symbol},day,,,70,"})
    config = (ROOT / "research_config.json").read_bytes()
    (out / "research_config_snapshot.json").write_bytes(config)
    with ThreadPoolExecutor(max_workers=3) as pool:
        results = list(pool.map(lambda spec: fetch(spec, out), specs))
    manifest = {
        "purpose": "one_shot_public_source_connectivity_and_format_preflight",
        "generated_at_utc": now().isoformat(), "timezone": "Asia/Shanghai",
        "config_sha256": hashlib.sha256(config).hexdigest(),
        "attempts": len(results), "connectivity_and_format_passes": sum(r["ok"] for r in results),
        "formal_preopen_signals": 0, "actual_orders": 0, "automatic_monitoring_started": False,
        "historical_quote_availability_certified": False, "results": results,
        "limits": ["A received response certifies only this observation time and these bytes.",
                   "Successful requests do not certify exchange field definitions, licensing, ongoing availability or execution.",
                   "Daily labels and current quote metadata do not identify publication times of all historical closes.",
                   "This run creates no forecasts, trading decisions, simulated fills or backdated preopen records."]
    }
    write_json(out / "manifest.json", manifest)
    rows = ["# 免费行情采集测试", "", "本次只验证联网及返回格式，不是正式信号或业绩。", "",
            f"完成时间（北京时间）：{now().astimezone(SH).isoformat()}", "",
            f"请求{len(results)}个公开端点，成功解析{sum(r['ok'] for r in results)}个。正式预测0条，真实订单0笔。", "",
            "| 来源 | 格式测试 | 最新日线标签 | 本次接收时间（北京时间） | 问题 |", "|---|---|---|---|---|"]
    for r in results:
        p = r.get("parsed", {})
        rows.append(f"| {r['id']} | {'通过' if r['ok'] else '失败'} | {p.get('latest_bar_date_label', '未取得')} | {r['response_completed_at_beijing']} | {r.get('error', '历史版本/合约口径及长期可用性未认证')} |")
    rows.extend(["", "成功解析仅表示本次取到了相应格式，不等于数据完整、及时或可交易。失败保留原错误，不以旧档案代替。",
                 "今日晚间采集不能回填为今日盘前已知。首个前瞻预测日期尚未确定；须先冻结模型和全部输入，实际在截止前存档信号。",
                 "采集程序仅在手动运行时请求一次；没有建立后台运行、定时任务或自动交易。"])
    (out / "来源测试结果.md").write_text("\n".join(rows) + "\n", encoding="utf-8")
    print(json.dumps({"output_dir": str(out), "attempts": len(results), "passes": manifest["connectivity_and_format_passes"],
                      "results": [{"id": r["id"], "ok": r["ok"], "last_date": r.get("parsed", {}).get("latest_bar_date_label"), "error": r.get("error")} for r in results]}, ensure_ascii=False))


if __name__ == "__main__":
    run()
