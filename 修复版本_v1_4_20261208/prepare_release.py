"""Prepare an unpublished V1.4 test bundle; refuse to change an issued release."""
import datetime as dt
import hashlib
import json
from pathlib import Path
import shutil

BASE = Path(__file__).resolve().parent
APP = BASE / 'gold_oil_paper_v1_4'
PARENT = BASE.parent / '修复版本_v1_3_20261207/gold_oil_paper_v1_3'
CHANGED = ['paper.py', 'commodity_history.py', 'cloud_check.py', 'test_bounded_history.py', 'test_safety.py']


def sha(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()


def write(p, value):
    p.write_text(json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False) + '\n')


def prepare():
    assert not (BASE / 'release_receipt.json').exists(), 'Never modify an issued release'
    protected = json.loads((BASE / 'parent_protection.json').read_text())
    for rel, expected in protected['files'].items():
        assert sha(PARENT / rel) == expected, rel
    pointer = json.loads((PARENT / 'active_version.json').read_text())
    parent_bundle = APP / pointer['bundle']
    old = json.loads((parent_bundle / 'manifest.json').read_text())
    bundle = APP / '冻结版本/DRAFT_transport_v1_4_NOT_ISSUED'
    if not bundle.exists():
        shutil.copytree(parent_bundle, bundle)
    for name in CHANGED:
        shutil.copyfile(APP / name, bundle / name)
    identical = {n: h for n, h in old['files'].items() if n not in CHANGED}
    for name, expected in identical.items():
        assert sha(bundle / name) == expected
    at = dt.datetime.now(dt.timezone.utc)
    lineage = {'revision': 'bounded_commodity_history_v1_4', 'parent_bundle': pointer['bundle'],
               'parent_manifest_sha256': pointer['manifest_sha256'],
               'revision_frozen_at_utc': at.isoformat(),
               'parent_model_frozen_at_utc': old['parent_model_frozen_at_utc'],
               'model_parameters_changed': False, 'training_input_changed': False,
               'protocol_changed': False, 'model_age_reset': False, 'retraining_performed': False,
               'automatic_retry_or_fallback_added': False,
               'request_change': 'Three commodity queries use explicit 100-calendar-day history ending at the latest elapsed New York 18:00 guard; no null filling or quote promotion',
               'first_live_preopen_acceptance_pending': True,
               'identical_parent_file_hashes': identical}
    write(bundle / 'bounded_history_change.json', lineage)
    manifest = {**old, 'frozen_at_utc': at.isoformat(),
                'source_request_revision': 'bounded_commodity_history_v1_4',
                'files': {str(p.relative_to(bundle)): sha(p) for p in sorted(bundle.rglob('*'))
                          if p.is_file() and p.name != 'manifest.json' and '__pycache__' not in p.parts}}
    write(bundle / 'manifest.json', manifest)
    write(APP / 'active_version.json', {'bundle': str(bundle.relative_to(APP)), 'manifest_sha256': sha(bundle / 'manifest.json')})
    write(APP / 'package_manifest.json', {'scope': 'UNISSUED V1.4 test bundle',
          'files': {str(p.relative_to(APP)): sha(p) for p in sorted(APP.rglob('*'))
                    if p.is_file() and '__pycache__' not in p.parts
                    and p.name not in ['deployment_config.json', 'package_manifest.json']}})
    return bundle


if __name__ == '__main__':
    print(prepare())
