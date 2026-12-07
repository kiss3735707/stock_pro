"""Freeze a new parser release; never retrain or change parent files."""
from pathlib import Path
import datetime as dt
import hashlib
import json
import shutil
import tarfile

BASE = Path(__file__).resolve().parent
APP = BASE / 'gold_oil_paper_v1_3'


def sha(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()


def write(p, value):
    p.write_text(json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False) + '\n')


def main():
    assert not (BASE / 'release_receipt.json').exists(), 'Never overwrite an issued revision'
    protected = json.loads((BASE / 'parent_protection.json').read_text())
    for rel, expected in protected['files'].items():
        assert sha(Path(protected['root']) / rel) == expected
    pointer = json.loads((APP / 'active_version.json').read_text())
    parent = APP / pointer['bundle']
    old = json.loads((parent / 'manifest.json').read_text())
    for rel, expected in old['files'].items():
        assert sha(parent / rel) == expected
    at = dt.datetime.now(dt.timezone.utc)
    bundle = APP / '冻结版本' / (at.strftime('%Y%m%dT%H%M%S%fZ') + '_parser_v1_3')
    shutil.copytree(parent, bundle)
    changed = ['paper.py', 'cloud_check.py', 'test_quote_tail.py', 'replay_saved_preopen.py']
    for name in changed:
        shutil.copyfile(APP / name, bundle / name)
    unchanged = {n: h for n, h in old['files'].items() if n not in changed}
    for name, expected in unchanged.items():
        assert sha(bundle / name) == expected
    lineage = {'revision': 'parser_v1_3', 'parent_bundle': pointer['bundle'],
               'parent_manifest_sha256': pointer['manifest_sha256'],
               'revision_frozen_at_utc': at.isoformat(),
               'parent_model_frozen_at_utc': old['parent_model_frozen_at_utc'],
               'model_parameters_changed': False, 'training_input_changed': False,
               'retraining_performed': False, 'model_age_reset': False,
               'protocol_changed': False, 'automatic_retry_or_fallback_added': False,
               'change': 'Exclude strictly recognized unique-date current quote at end of commodity response; never fill missing daily close',
               'identical_parent_file_hashes': unchanged}
    write(bundle / 'parser_change.json', lineage)
    manifest = {**old, 'frozen_at_utc': at.isoformat(), 'parser_revision': 'v1_3',
                'files': {str(p.relative_to(bundle)): sha(p) for p in sorted(bundle.rglob('*'))
                          if p.is_file() and p.name != 'manifest.json' and '__pycache__' not in p.parts}}
    write(bundle / 'manifest.json', manifest)
    write(APP / 'active_version.json', {'bundle': str(bundle.relative_to(APP)), 'manifest_sha256': sha(bundle / 'manifest.json')})
    files = {str(p.relative_to(APP)): sha(p) for p in sorted(APP.rglob('*'))
             if p.is_file() and '__pycache__' not in p.parts
             and p.name not in ['deployment_config.json', 'package_manifest.json']}
    write(APP / 'package_manifest.json', {'scope': 'V1.3 parser revision; operational configuration excluded', 'files': files})
    archive = BASE / 'gold_oil_paper_v1_3_20261207.tar.gz'
    with tarfile.open(archive, 'x:gz') as tf:
        for rel in sorted([*files, 'package_manifest.json', 'deployment_config.json']):
            tf.add(APP / rel, arcname=APP.name + '/' + rel)
    receipt = {**lineage, 'bundle': str(bundle.relative_to(APP)),
               'manifest_sha256': sha(bundle / 'manifest.json'), 'protected_files': len(files),
               'parent_protected_files_verified': len(protected['files']),
               'archive': archive.name, 'archive_sha256': sha(archive), 'archive_bytes': archive.stat().st_size}
    write(BASE / 'release_receipt.json', receipt)
    print(json.dumps(receipt, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
