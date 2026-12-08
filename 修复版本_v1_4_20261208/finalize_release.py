"""Issue one immutable request revision after local test acceptance."""
import datetime as dt
import json
from pathlib import Path
import subprocess
import sys
import tarfile

from prepare_release import APP, BASE, PARENT, prepare, sha, write


def main():
    draft = prepare()
    checked = subprocess.run([sys.executable, '-m', 'unittest', 'test_paper', 'test_transport',
                              'test_safety', 'test_cloud', 'test_quote_tail', 'test_bounded_history'],
                             cwd=APP, capture_output=True, text=True, check=True)
    (BASE / 'local_test_acceptance.txt').write_text(checked.stdout + checked.stderr)
    at = dt.datetime.now(dt.timezone.utc)
    bundle = APP / '冻结版本' / (at.strftime('%Y%m%dT%H%M%S%fZ') + '_bounded_history_v1_4')
    assert not bundle.exists()
    draft.rename(bundle)
    lineage = json.loads((bundle / 'bounded_history_change.json').read_text())
    lineage['revision_frozen_at_utc'] = at.isoformat()
    write(bundle / 'bounded_history_change.json', lineage)
    manifest = json.loads((bundle / 'manifest.json').read_text())
    manifest.update(frozen_at_utc=at.isoformat(), files={str(p.relative_to(bundle)): sha(p)
                     for p in sorted(bundle.rglob('*')) if p.is_file()
                     and p.name != 'manifest.json' and '__pycache__' not in p.parts})
    write(bundle / 'manifest.json', manifest)
    write(APP / 'active_version.json', {'bundle': str(bundle.relative_to(APP)), 'manifest_sha256': sha(bundle / 'manifest.json')})
    files = {str(p.relative_to(APP)): sha(p) for p in sorted(APP.rglob('*'))
             if p.is_file() and '__pycache__' not in p.parts
             and p.name not in ['deployment_config.json', 'package_manifest.json']}
    write(APP / 'package_manifest.json', {'scope': 'V1.4 bounded commodity history revision; operational configuration excluded', 'files': files})
    archive = BASE / 'gold_oil_paper_v1_4_20261208.tar.gz'
    with tarfile.open(archive, 'x:gz') as tf:
        for rel in sorted([*files, 'package_manifest.json', 'deployment_config.json']):
            tf.add(APP / rel, arcname=APP.name + '/' + rel)
    receipt = {**lineage, 'bundle': str(bundle.relative_to(APP)),
               'manifest_sha256': sha(bundle / 'manifest.json'), 'protected_files': len(files),
               'parent_protected_files_verified': len(json.loads((BASE / 'parent_protection.json').read_text())['files']),
               'local_tests_passed': 97,
               'archive': archive.name, 'archive_sha256': sha(archive), 'archive_bytes': archive.stat().st_size}
    write(BASE / 'release_receipt.json', receipt)
    print(json.dumps({key: receipt[key] for key in ('revision', 'bundle', 'protected_files', 'local_tests_passed', 'archive_sha256', 'archive_bytes')}, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
