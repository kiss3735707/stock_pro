"""Bound Yahoo daily requests before the latest elapsed New York 18:00 guard.

This changes request selection, not price fields or model coefficients. Empty,
late, or out-of-bound bars remain errors. No retry, quote filling, or fallback.
"""
import datetime as dt
import urllib.parse
from zoneinfo import ZoneInfo

REVISION = "bounded_commodity_history_v1_4"
NY = ZoneInfo("America/New_York")
UTC = dt.timezone.utc
LOOKBACK_DAYS = 100
GUARD_HOUR = 18


def bounds(at):
    if at.tzinfo is None or at.utcoffset() is None:
        raise ValueError("Timezone-aware request time required")
    day = at.astimezone(NY).date()
    cutoff = dt.datetime.combine(day, dt.time(GUARD_HOUR), NY)
    if cutoff > at:
        cutoff = dt.datetime.combine(day - dt.timedelta(days=1), dt.time(GUARD_HOUR), NY)
    first = dt.datetime.combine(cutoff.date() - dt.timedelta(days=LOOKBACK_DAYS), dt.time(GUARD_HOUR), NY)
    return first, cutoff


def spec_for(spec, at):
    if spec["provider"] != "yahoo" or not spec["symbol"].endswith("=F"):
        return dict(spec)
    first, cutoff = bounds(at)
    url = ("https://query1.finance.yahoo.com/v8/finance/chart/"
           + urllib.parse.quote(spec["symbol"], safe="") + "?"
           + urllib.parse.urlencode({"period1": int(first.timestamp()), "period2": int(cutoff.timestamp()),
                                     "interval": "1d", "events": "div,splits"}))
    return {**spec, "url": url, "request_revision": REVISION,
            "history_cutoff_utc": cutoff.astimezone(UTC).isoformat(),
            "history_lookback_days": LOOKBACK_DAYS}


def url_parts(url):
    parts = urllib.parse.urlsplit(url)
    return parts.scheme, parts.netloc, parts.path, sorted(urllib.parse.parse_qsl(parts.query))


def validate_source(item):
    if item.get("request_revision") != REVISION:
        raise ValueError("Unknown commodity request revision")
    requested = dt.datetime.fromisoformat(item["started_at_utc"])
    received = dt.datetime.fromisoformat(item["received_at_utc"])
    if requested.tzinfo is None or received.tzinfo is None or requested > received:
        raise ValueError("Invalid bounded commodity source timing")
    expected = spec_for({"id": "yahoo_" + item["symbol"].replace("=", "_"),
                         "provider": "yahoo", "symbol": item["symbol"], "url": ""}, requested)
    if item["symbol"] not in {"GC=F", "BZ=F", "CL=F"}:
        raise ValueError("Unknown bounded commodity symbol")
    for name in ("id", "provider", "request_revision", "history_cutoff_utc", "history_lookback_days"):
        if item.get(name) != expected[name]:
            raise ValueError("Bounded commodity request metadata mismatch:" + name)
    if url_parts(item["url"]) != url_parts(expected["url"]):
        raise ValueError("Unexpected bounded commodity source URL")
    if url_parts(item.get("final_url", "")) != url_parts(expected["url"]):
        raise ValueError("Unexpected bounded commodity redirect URL")
    return dt.datetime.fromisoformat(expected["history_cutoff_utc"])


def validate_payload(item, payload):
    cutoff = validate_source(item)
    obj = payload["chart"]["result"][0]
    first, _ = bounds(dt.datetime.fromisoformat(item["started_at_utc"]))
    stamps = obj["timestamp"]
    # Do not silently trim an unexpected live row or a new out-of-range label.
    # The ordinary parser separately checks timestamp types, order and prices.
    for timestamp in stamps:
        if isinstance(timestamp, bool) or not isinstance(timestamp, (int, float)):
            raise ValueError("Invalid bounded commodity timestamp")
        try:
            instant = dt.datetime.fromtimestamp(timestamp, UTC)
        except (ValueError, OverflowError, OSError) as exc:
            raise ValueError("Invalid bounded commodity timestamp") from exc
        # Yahoo may round period1 to the start of that local daily bar.
        if instant > cutoff or instant.astimezone(NY).date() < first.date():
            raise ValueError("Commodity response bar outside requested history bound")
    return {"request_revision": REVISION, "history_cutoff_utc": cutoff.isoformat(),
            "history_cutoff_new_york": cutoff.astimezone(NY).isoformat(),
            "live_quotes_filled": 0, "historical_rows_filled": 0}
