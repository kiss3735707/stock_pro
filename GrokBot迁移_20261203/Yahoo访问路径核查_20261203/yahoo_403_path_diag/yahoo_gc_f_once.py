"""One-shot Yahoo GC=F path diagnostic. No retries, no redirect follow, no formal records."""
from __future__ import annotations

import datetime as dt
import hashlib
import json
import os
import re
import sys
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from urllib.parse import urlsplit


SYMBOL = "GC=F"
URL = (
    "https://query1.finance.yahoo.com/v8/finance/chart/"
    + urllib.parse.quote(SYMBOL, safe="")
    + "?range=3mo&interval=1d&events=div%2Csplits"
)
HEADERS = {"User-Agent": "Mozilla/5.0"}
TIMEOUT = 20
REDIRECTS = {301, 302, 303, 307, 308}
SENSITIVE_HEADER = re.compile(
    r"(cookie|set-cookie|authorization|proxy-authenticate|www-authenticate|"
    r"api-key|x-api-key|token|secret|password|credential)",
    re.I,
)
KEEP_ALWAYS = {
    "date",
    "server",
    "via",
    "content-type",
    "location",
    "content-length",
    "content-language",
    "cache-control",
    "age",
    "cf-ray",
    "cf-ipcountry",
    "x-served-by",
    "x-cache",
    "x-request-id",
    "retry-after",
    "www-authenticate",  # name kept; value redacted by SENSITIVE_HEADER... wait, this would redact. Keep name only via redaction.
}


def now_utc() -> dt.datetime:
    return dt.datetime.now(dt.timezone.utc)


def iso(t: dt.datetime) -> str:
    return t.isoformat()


def beijing(t: dt.datetime) -> str:
    return t.astimezone(dt.timezone(dt.timedelta(hours=8))).strftime(
        "%Y-%m-%d %H:%M:%S.%f %z"
    )


def redact_url(value: str | None) -> str | None:
    if not value:
        return value
    try:
        p = urlsplit(value)
    except Exception:
        return "(set, redacted-unparsed)"
    host = p.hostname or ""
    if re.fullmatch(r"\d{1,3}(?:\.\d{1,3}){3}", host):
        parts = host.split(".")
        host_disp = f"{parts[0]}.***.***.{parts[-1]}"
    elif "." in host:
        labels = host.split(".")
        host_disp = "*." + ".".join(labels[-2:])
    elif host:
        host_disp = "(host-set)"
    else:
        host_disp = "(no-host)"
    port = f":{p.port}" if p.port else ""
    # drop userinfo and query/fragment (may contain tokens)
    path = p.path or ""
    if len(path) > 80:
        path = path[:80] + "..."
    scheme = p.scheme or "https"
    qflag = "?[query-redacted]" if p.query else ""
    return f"{scheme}://{host_disp}{port}{path}{qflag}"


def redact_headers(headers) -> dict:
    out = {}
    items = headers.items() if hasattr(headers, "items") else []
    for key, raw in items:
        lk = key.lower()
        if SENSITIVE_HEADER.search(key):
            out[key] = "(present, value withheld)"
            continue
        if lk == "location":
            out[key] = redact_url(raw)
            continue
        if lk in KEEP_ALWAYS or lk.startswith("x-") or lk.startswith("cf-"):
            # still avoid obviously long tokens
            if len(str(raw)) > 300:
                out[key] = str(raw)[:300] + "...(truncated)"
            else:
                out[key] = raw
            continue
        # other headers: keep name, short non-sensitive values
        if len(str(raw)) <= 120 and not re.search(r"(eyJ|bearer |token=)", str(raw), re.I):
            out[key] = raw
        else:
            out[key] = "(present, value withheld)"
    return out


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def classify(status, body: bytes) -> str:
    if status in REDIRECTS:
        return "http_redirect_not_followed"
    text = body.decode("utf-8", "replace")
    if status == 200:
        try:
            obj = json.loads(text)
            if isinstance(obj, dict) and "chart" in obj:
                return "json_chart_ok"
        except Exception:
            pass
        return "http_200_not_chart_json"
    if "no longer be accessible from mainland China" in text or "无法访问" in text or "不再" in text:
        return "yahoo_mainland_china_block_html"
    if body:
        return f"http_{status}_body_saved"
    return f"http_{status}_empty"


def main() -> int:
    out_root = Path(__file__).resolve().parent
    run_dir = out_root / now_utc().strftime("%Y%m%dT%H%M%S%fZ")
    run_dir.mkdir(parents=False, exist_ok=False)

    opener = urllib.request.build_opener(NoRedirect)
    request = urllib.request.Request(URL, headers=HEADERS)

    item = {
        "name": "yahoo_GC_F_original_url_once",
        "url_as_sent": URL,
        "headers_sent": dict(HEADERS),
        "timeout_seconds": TIMEOUT,
        "follow_redirects": False,
        "retries": 0,
        "started_at_utc": None,
        "started_at_beijing": None,
        "received_at_utc": None,
        "received_at_beijing": None,
        "elapsed_seconds": None,
        "status": None,
        "final_url": None,
        "response_headers_redacted": None,
        "error": None,
        "classification": None,
        "raw_file": None,
        "raw_sha256": None,
        "raw_bytes": None,
    }

    raw = None
    started = now_utc()
    item["started_at_utc"] = iso(started)
    item["started_at_beijing"] = beijing(started)
    try:
        with opener.open(request, timeout=TIMEOUT) as response:
            item["status"] = int(response.status)
            item["final_url"] = response.geturl()
            item["response_headers_redacted"] = redact_headers(response.headers)
            raw = response.read(2 * 1024 * 1024 + 1)
    except urllib.error.HTTPError as exc:
        item["status"] = int(exc.code)
        item["final_url"] = getattr(exc, "url", None) or URL
        item["response_headers_redacted"] = redact_headers(exc.headers) if exc.headers else {}
        item["error"] = str(exc)
        try:
            raw = exc.read(2 * 1024 * 1024 + 1)
        except Exception as read_exc:
            item["body_read_error"] = f"{type(read_exc).__name__}: {read_exc}"
    except Exception as exc:
        item["error"] = f"{type(exc).__name__}: {exc}"
    received = now_utc()
    item["received_at_utc"] = iso(received)
    item["received_at_beijing"] = beijing(received)
    item["elapsed_seconds"] = (received - started).total_seconds()

    if raw is not None:
        if len(raw) > 2 * 1024 * 1024:
            item["validation_error"] = "Oversized response; truncated in memory, not written as official body"
            raw = raw[: 2 * 1024 * 1024]
        suffix = ".error.raw" if item["status"] != 200 else ".raw"
        raw_name = "yahoo_GC_F" + suffix
        (run_dir / raw_name).write_bytes(raw)
        item["raw_file"] = raw_name
        item["raw_bytes"] = len(raw)
        item["raw_sha256"] = hashlib.sha256(raw).hexdigest()
        item["classification"] = classify(item["status"], raw)
    elif item["classification"] is None:
        item["classification"] = "no_body"

    headers_file = "response_headers_redacted.json"
    (run_dir / headers_file).write_text(
        json.dumps(item.get("response_headers_redacted") or {}, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    item["headers_file"] = headers_file

    report = {
        "scope": "yahoo path diagnostic only; no rehearsal, no frozen changes, no formal signals, no proxy/region bypass, no redirect follow, no extra hops",
        "python_executable": sys.executable,
        "python_version": sys.version,
        "probe_count": 1,
        "formal_records_created": 0,
        "probe": item,
    }
    (run_dir / "diagnostic.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print(json.dumps({"report": str(run_dir / "diagnostic.json"), "probe": item}, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
