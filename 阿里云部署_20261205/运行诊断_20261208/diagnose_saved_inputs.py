"""Diagnose retained Dec 8 inputs offline; never collect or publish forecasts."""
import datetime as dt
import hashlib
import json
from pathlib import Path
import sys
from zoneinfo import ZoneInfo

HERE = Path(__file__).resolve().parent
PROJECT = HERE.parent.parent
APP = PROJECT / "修复版本_v1_3_20261207/gold_oil_paper_v1_3"
sys.path.insert(0, str(APP))
import paper


def diagnose():
    source_dir = HERE / "evidence/run"
    sources = paper.read(source_dir / "sources.json")
    original = paper.read(source_dir / "record.json")
    protocol = paper.read(APP / "protocol.json")
    for source in sources:
        assert paper.sha(source_dir / source["raw_file"]) == source["sha256"]
    output = {
        "target_date": original["target_date"],
        "network_requests": 0,
        "formal_records_created": 0,
        "raw_source_hashes_verified": len(sources),
        "parser_sha256": hashlib.sha256((APP / "paper.py").read_bytes()).hexdigest(),
        "source_http_statuses": {s["id"]: s["http_status"] for s in sources},
        "pair_results": {},
    }
    for pair, spec in protocol["pairs"].items():
        source = next(s for s in sources if s["symbol"] == spec["commodity"])
        obj = paper.read(source_dir / source["raw_file"])["chart"]["result"][0]
        quote = obj["indicators"]["quote"][0]
        tail = [
            {"index": i,
             "new_york_time": dt.datetime.fromtimestamp(obj["timestamp"][i], ZoneInfo("America/New_York")).isoformat(),
             **{key: quote[key][i] for key in ("open", "high", "low", "close", "volume")}}
            for i in range(len(obj["timestamp"]) - 3, len(obj["timestamp"]))
        ]
        diagnostics = {}
        try:
            paper.features_for(pair, original["target_date"], sources, source_dir, protocol, diagnostics)
            raise AssertionError("Expected the production missing-close failure")
        except ValueError as exc:
            error = str(exc)
        assert error == "Missing or invalid commodity close inside eligible history"
        assert error in next(p["reason"] for p in original["skipped_pairs"] if p["pair"] == pair)
        output["pair_results"][pair] = {
            "reproduced_error": error,
            "tail_rows": tail,
            "diagnostics": diagnostics,
        }
    return output


if __name__ == "__main__":
    result = diagnose()
    (HERE / "offline_diagnostic_results.json").write_text(
        json.dumps(result, ensure_ascii=False, indent=2) + "\n")
    print(json.dumps({"raw_hashes_verified": result["raw_source_hashes_verified"],
                      "same_production_errors_reproduced": len(result["pair_results"]),
                      "network_requests": 0, "formal_records_created": 0}, ensure_ascii=False))
