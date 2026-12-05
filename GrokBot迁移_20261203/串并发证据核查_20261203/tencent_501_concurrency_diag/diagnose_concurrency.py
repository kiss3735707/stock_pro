"""Independent 12-request Tencent concurrency diagnostic.

Does not modify project trees, does not publish signals, does not retry.
Exactly 12 requests: two rounds of (serial or concurrent) groups of 3 original-host URLs.
"""
from __future__ import annotations

import datetime as dt
import hashlib
import json
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from zoneinfo import ZoneInfo

SH = ZoneInfo("Asia/Shanghai")
UTC = dt.timezone.utc

SYMBOLS = ["sh600988", "sh601857", "sh000300"]
HOST = "https://web.ifzq.gtimg.cn/appstock/app/fqkline/get?"
HEADERS = {"User-Agent": "Mozilla/5.0"}
TIMEOUT = 20
MAX_BODY = 2 * 1024 * 1024 + 1
INTER_GROUP_WAIT_SECONDS = 10.0

EXPECTED_URLS = {
    "sh600988": "https://web.ifzq.gtimg.cn/appstock/app/fqkline/get?param=sh600988%2Cday%2C%2C%2C70%2C",
    "sh601857": "https://web.ifzq.gtimg.cn/appstock/app/fqkline/get?param=sh601857%2Cday%2C%2C%2C70%2C",
    "sh000300": "https://web.ifzq.gtimg.cn/appstock/app/fqkline/get?param=sh000300%2Cday%2C%2C%2C70%2C",
}


def url_for(symbol: str) -> str:
    return HOST + urllib.parse.urlencode({"param": f"{symbol},day,,,70,"})


def now_utc() -> dt.datetime:
    return dt.datetime.now(UTC)


def stamp_pair(moment: dt.datetime) -> dict:
    return {
        "utc_iso": moment.isoformat(),
        "beijing": moment.astimezone(SH).isoformat(),
        "beijing_clock": moment.astimezone(SH).strftime("%Y-%m-%d %H:%M:%S.%f")[:-3] + " CST",
    }


def headers_dict(headers) -> dict | None:
    if headers is None:
        return None
    return dict(headers.items())


def classify(status, raw: bytes | None, symbol: str) -> str:
    if raw is None:
        return "no_body"
    text = raw.decode("utf-8", errors="replace")
    # Store/classify local HTML only; never fetch waf.tencent.com.
    if (status == 501) or ("waf.tencent.com/501page" in text) or (
        "waf.tencent.com" in text and "<html" in text.lower()
    ):
        return "waf_html_501"
    try:
        payload = json.loads(raw)
        day = payload.get("data", {}).get(symbol, {}).get("day")
        if payload.get("code") == 0 and isinstance(day, list) and day:
            return "json_daily_ok"
        return "other_json"
    except Exception:
        return "other"


def one_request(out: Path, *, round_no: int, group_index: int, mode: str, symbol: str, seq: int) -> dict:
    url = url_for(symbol)
    if url != EXPECTED_URLS[symbol]:
        raise RuntimeError(f"URL mismatch for {symbol}: {url}")
    name = f"r{round_no}_g{group_index}_{mode}_{symbol}"
    started = now_utc()
    item = {
        "seq": seq,
        "round": round_no,
        "group_index": group_index,
        "mode": mode,
        "name": name,
        "symbol": symbol,
        "url_as_sent": url,
        "headers_sent": dict(HEADERS),
        "timeout_seconds": TIMEOUT,
        "started_at_utc": started.isoformat(),
        "started_at_beijing": started.astimezone(SH).isoformat(),
        "thread_name": threading.current_thread().name,
    }
    raw = None
    try:
        request = urllib.request.Request(url, headers=HEADERS)
        with urllib.request.urlopen(request, timeout=TIMEOUT) as response:
            item["status"] = response.status
            item["final_url"] = response.url
            item["response_headers"] = headers_dict(response.headers)
            raw = response.read(MAX_BODY)
    except urllib.error.HTTPError as exc:
        item["status"] = exc.code
        item["final_url"] = exc.url
        item["response_headers"] = headers_dict(exc.headers)
        item["error"] = f"HTTPError: {exc}"
        raw = exc.read(MAX_BODY)
    except Exception as exc:
        item["status"] = None
        item["final_url"] = None
        item["response_headers"] = None
        item["error"] = f"{type(exc).__name__}: {exc}"
    received = now_utc()
    item["received_at_utc"] = received.isoformat()
    item["received_at_beijing"] = received.astimezone(SH).isoformat()
    item["elapsed_seconds"] = (received - started).total_seconds()
    if raw is not None:
        if len(raw) > 2 * 1024 * 1024:
            item["body_truncated_note"] = "read stopped at 2MiB+1 bound, same as V1.1 collector"
        raw_name = name + (".error.raw" if item.get("status") not in (200,) else ".raw")
        path = out / raw_name
        path.write_bytes(raw)
        item["raw_file"] = raw_name
        item["raw_bytes"] = len(raw)
        item["raw_sha256"] = hashlib.sha256(raw).hexdigest()
    else:
        item["raw_file"] = None
        item["raw_bytes"] = 0
        item["raw_sha256"] = None
    item["classification"] = classify(item.get("status"), raw, symbol)
    return item


def wait_after_last_receive(last_receive: dt.datetime, wait_s: float) -> dict:
    """Sleep so that wall time is wait_s after last_receive, if that instant is still in the future."""
    planned_until = last_receive + dt.timedelta(seconds=wait_s)
    sleep_started = now_utc()
    remaining = (planned_until - sleep_started).total_seconds()
    slept = 0.0
    if remaining > 0:
        time.sleep(remaining)
        slept = remaining
    sleep_ended = now_utc()
    return {
        "planned_wait_seconds": wait_s,
        "last_receive_utc": last_receive.isoformat(),
        "planned_until_utc": planned_until.isoformat(),
        "sleep_started_utc": sleep_started.isoformat(),
        "sleep_ended_utc": sleep_ended.isoformat(),
        "intended_remaining_at_sleep_start": remaining,
        "sleep_called_seconds": slept,
        "measured_gap_from_last_receive_seconds": (sleep_ended - last_receive).total_seconds(),
        "overran_before_sleep": remaining <= 0,
    }


def run_serial(out, round_no, group_index, seq_start) -> list[dict]:
    items = []
    for i, symbol in enumerate(SYMBOLS):
        items.append(
            one_request(
                out,
                round_no=round_no,
                group_index=group_index,
                mode="serial",
                symbol=symbol,
                seq=seq_start + i,
            )
        )
    return items


def run_concurrent(out, round_no, group_index, seq_start) -> list[dict]:
    # Submit all three before waiting so they overlap in flight.
    with ThreadPoolExecutor(max_workers=3, thread_name_prefix=f"g{group_index}") as pool:
        futs = [
            pool.submit(
                one_request,
                out,
                round_no=round_no,
                group_index=group_index,
                mode="concurrent",
                symbol=symbol,
                seq=seq_start + i,
            )
            for i, symbol in enumerate(SYMBOLS)
        ]
        # Preserve symbol order, not completion order.
        return [f.result() for f in futs]


def count_by(items, key_fn, status_fn=lambda it: it.get("status")):
    out = {}
    for it in items:
        key = key_fn(it)
        bucket = out.setdefault(str(key), {"200": 0, "501": 0, "other": 0})
        st = status_fn(it)
        if st == 200:
            bucket["200"] += 1
        elif st == 501:
            bucket["501"] += 1
        else:
            bucket["other"] += 1
    return out


def main() -> int:
    root = Path(__file__).resolve().parent
    out = root
    for symbol, url in EXPECTED_URLS.items():
        assert url_for(symbol) == url, symbol

    python_exe = sys.executable
    python_ver = sys.version.replace("\n", " ")
    t0 = now_utc()
    groups_meta = []
    probes: list[dict] = []
    seq = 1

    plan = [
        {"round": 1, "group_index": 1, "mode": "serial"},
        {"round": 1, "group_index": 2, "mode": "concurrent"},
        {"round": 2, "group_index": 3, "mode": "concurrent"},
        {"round": 2, "group_index": 4, "mode": "serial"},
    ]

    for i, step in enumerate(plan):
        group_started = now_utc()
        if step["mode"] == "serial":
            items = run_serial(out, step["round"], step["group_index"], seq)
        else:
            items = run_concurrent(out, step["round"], step["group_index"], seq)
        seq += len(items)
        assert len(items) == 3
        last_receive = max(dt.datetime.fromisoformat(it["received_at_utc"]) for it in items)
        first_start = min(dt.datetime.fromisoformat(it["started_at_utc"]) for it in items)
        group_finished = now_utc()
        meta = {
            **step,
            "group_started_utc": group_started.isoformat(),
            "group_started_beijing": group_started.astimezone(SH).isoformat(),
            "first_request_started_utc": first_start.isoformat(),
            "last_request_received_utc": last_receive.isoformat(),
            "last_request_received_beijing": last_receive.astimezone(SH).isoformat(),
            "group_wall_seconds": (last_receive - first_start).total_seconds(),
            "start_spread_seconds": (
                max(dt.datetime.fromisoformat(it["started_at_utc"]) for it in items) - first_start
            ).total_seconds(),
            "symbols": [it["symbol"] for it in items],
            "statuses": [it.get("status") for it in items],
        }
        if i < len(plan) - 1:
            gap = wait_after_last_receive(last_receive, INTER_GROUP_WAIT_SECONDS)
            meta["inter_group_wait"] = gap
        else:
            meta["inter_group_wait"] = None
        groups_meta.append(meta)
        probes.extend(items)

    t1 = now_utc()
    assert len(probes) == 12, f"expected 12 probes, got {len(probes)}"
    assert seq == 13  # next seq would be 13; we did 1..12

    def status_counts(subset):
        c = {"200": 0, "501": 0, "other": 0, "total": len(subset)}
        for it in subset:
            st = it.get("status")
            if st == 200:
                c["200"] += 1
            elif st == 501:
                c["501"] += 1
            else:
                c["other"] += 1
        return c

    summary = {
        "overall": status_counts(probes),
        "by_mode": {
            "serial": status_counts([p for p in probes if p["mode"] == "serial"]),
            "concurrent": status_counts([p for p in probes if p["mode"] == "concurrent"]),
        },
        "by_symbol": {s: status_counts([p for p in probes if p["symbol"] == s]) for s in SYMBOLS},
        "by_round": {
            "1": status_counts([p for p in probes if p["round"] == 1]),
            "2": status_counts([p for p in probes if p["round"] == 2]),
        },
        "by_group": [
            {
                "round": g["round"],
                "group_index": g["group_index"],
                "mode": g["mode"],
                "statuses": g["statuses"],
                "all_200": all(s == 200 for s in g["statuses"]),
                "any_501": any(s == 501 for s in g["statuses"]),
            }
            for g in groups_meta
        ],
        "serial_all_200_while_concurrent_had_501": (
            any(g["mode"] == "serial" and all(s == 200 for s in g["statuses"]) for g in groups_meta)
            and any(g["mode"] == "concurrent" and any(s == 501 for s in g["statuses"]) for g in groups_meta)
        ),
        "concurrent_all_200_while_serial_had_501": (
            any(g["mode"] == "concurrent" and all(s == 200 for s in g["statuses"]) for g in groups_meta)
            and any(g["mode"] == "serial" and any(s == 501 for s in g["statuses"]) for g in groups_meta)
        ),
        "note": (
            "This diagnostic only screens timing/concurrency clues. "
            "It does not prove long-term reliability, does not certify preopen availability, "
            "and a later success must not be treated as overwriting an earlier failure. "
            "All 12 results are retained."
        ),
    }

    report = {
        "scope": (
            "independent concurrency diagnostic only; no frozen changes, no formal signals, "
            "no preopen, no new collector version, no proxy/credential changes, no retries, "
            "no alternate host ifzq.gtimg.cn, no request to waf.tencent.com"
        ),
        "formal_records_created": 0,
        "python_executable": python_exe,
        "python_version": python_ver,
        "request_contract": {
            "host": "web.ifzq.gtimg.cn",
            "urls": EXPECTED_URLS,
            "headers": HEADERS,
            "timeout_seconds": TIMEOUT,
            "symbol_order": SYMBOLS,
            "construction": 'urllib.parse.urlencode({"param": f"{symbol},day,,,70,"}) as in V1.1 paper.py',
        },
        "started_at_utc": t0.isoformat(),
        "started_at_beijing": t0.astimezone(SH).isoformat(),
        "completed_at_utc": t1.isoformat(),
        "completed_at_beijing": t1.astimezone(SH).isoformat(),
        "elapsed_seconds": (t1 - t0).total_seconds(),
        "request_count": len(probes),
        "groups": groups_meta,
        "probes": probes,
        "summary": summary,
    }
    path = out / "diagnostic.json"
    path.write_text(json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False) + "\n", encoding="utf-8")
    print(json.dumps({
        "diagnostic": str(path),
        "started_at_beijing": report["started_at_beijing"],
        "completed_at_beijing": report["completed_at_beijing"],
        "request_count": 12,
        "summary": summary,
        "per_request": [
            {
                "seq": p["seq"],
                "round": p["round"],
                "mode": p["mode"],
                "symbol": p["symbol"],
                "status": p.get("status"),
                "classification": p["classification"],
            }
            for p in probes
        ],
    }, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
