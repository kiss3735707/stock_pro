"""Finalize the standalone V1.2 revision without modifying historical projects."""
from pathlib import Path
import datetime as dt
import hashlib
import json
import shutil
import zipfile

BASE = Path(__file__).resolve().parent
ROOT = BASE / 'gold_oil_paper_v1_2'
PARENT_NAME = '冻结版本/20261203T124238496710Z_urlencode'
sha = lambda p: hashlib.sha256(p.read_bytes()).hexdigest()


def write(p, obj):
    with p.open('x', encoding='utf-8') as f:
        json.dump(obj, f, ensure_ascii=False, indent=2, allow_nan=False)
        f.write('\n')


def verify_old():
    protected = json.loads((BASE / '旧版保护清单.json').read_text())['files']
    for row in protected:
        assert sha(Path(row['path'])) == row['sha256'], row['path']
    return len(protected)


def package_manifest():
    files = [p for p in sorted(ROOT.rglob('*')) if p.is_file() and '__pycache__' not in p.parts
             and '.venv' not in p.parts and 'cloud_logs' not in p.parts
             and p.name not in ['package_manifest.json', 'deployment_config.json']]
    target = ROOT / 'package_manifest.json'
    obj = {'files': {str(p.relative_to(ROOT)): sha(p) for p in files},
           'scope': 'V1.2 immutable distribution; deployment_config.json is mutable and excluded'}
    target.write_text(json.dumps(obj, ensure_ascii=False, indent=2) + '\n')
    return len(files)


def freeze():
    assert not (BASE / '最终冻结记录.json').exists(), 'Final release already frozen; do not overwrite'
    verify_old()
    # Earlier local candidates were development snapshots, never released versions.
    for draft in (ROOT / '冻结版本').glob('*_safety_v1_2'):
        dest = BASE / '未分发开发草稿' / draft.name
        dest.parent.mkdir(exist_ok=True)
        shutil.move(str(draft), dest)
    parent = ROOT / PARENT_NAME
    old = json.loads((parent / 'manifest.json').read_text())
    for rel, digest in old['files'].items():
        assert sha(parent / rel) == digest
    at = dt.datetime.now(dt.timezone.utc)
    bundle = ROOT / '冻结版本' / (at.strftime('%Y%m%dT%H%M%S%fZ') + '_safety_v1_2')
    shutil.copytree(parent, bundle)
    changed = ['paper.py', 'protocol.json', '研究规则.md', 'cloud_run.py', 'cloud_check.py',
               'test_paper.py', 'test_transport.py', 'test_cloud.py', 'test_safety.py']
    for name in changed:
        shutil.copyfile(ROOT / name, bundle / name)
    inherited = {name: digest for name, digest in old['files'].items() if name not in changed}
    for name, digest in inherited.items():
        assert sha(bundle / name) == digest
    model_frozen_at = old.get('parent_model_frozen_at_utc', old['frozen_at_utc'])
    lineage = {'revision': 'safety_v1_2', 'parent_bundle': PARENT_NAME,
               'parent_manifest_sha256': sha(parent / 'manifest.json'),
               'parent_model_frozen_at_utc': model_frozen_at, 'revision_frozen_at_utc': at.isoformat(),
               'retraining_performed': False, 'model_age_reset': False,
               'automatic_retry_or_fallback_added': False, 'identical_parent_file_hashes': inherited}
    write(bundle / 'safety_change.json', lineage)
    manifest = {**old, 'version': json.loads((ROOT / 'protocol.json').read_text())['version'],
                'frozen_at_utc': at.isoformat(), 'parent_model_frozen_at_utc': model_frozen_at,
                'files': {str(p.relative_to(bundle)): sha(p) for p in sorted(bundle.rglob('*'))
                          if p.is_file() and p.name != 'manifest.json' and '__pycache__' not in p.parts}}
    (bundle / 'manifest.json').write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + '\n')
    pointer = {'bundle': str(bundle.relative_to(ROOT)), 'manifest_sha256': sha(bundle / 'manifest.json')}
    (ROOT / 'active_version.json').write_text(json.dumps(pointer, ensure_ascii=False, indent=2) + '\n')
    write(BASE / '最终冻结记录.json', {**lineage, **pointer, 'old_files_verified': verify_old(),
                                 'protected_distribution_count': package_manifest()})


def archive():
    verify_old()
    fixed = json.loads((BASE / '最终冻结记录.json').read_text())
    assert sha(ROOT / fixed['bundle'] / 'manifest.json') == fixed['manifest_sha256']
    package = json.loads((ROOT / 'package_manifest.json').read_text())
    for name, digest in package['files'].items(): assert sha(ROOT / name) == digest
    assert json.loads((ROOT / 'deployment_config.json').read_text())['cloud_preopen_enabled'] is False
    dest = BASE / '黄金原油盘前模拟_安全修复版V1.2_20261205.zip'
    assert not dest.exists(), 'Do not replace an already distributed archive'
    files = [ROOT / name for name in package['files']] + [ROOT / 'package_manifest.json', ROOT / 'deployment_config.json']
    with zipfile.ZipFile(dest, 'x', zipfile.ZIP_DEFLATED, compresslevel=9) as z:
        for p in sorted(files): z.write(p, ROOT.name + '/' + str(p.relative_to(ROOT)))
    with zipfile.ZipFile(dest) as z:
        assert z.testzip() is None
        assert len(z.namelist()) == len(set(z.namelist())) == len(files)
        for p in files:
            assert hashlib.sha256(z.read(ROOT.name + '/' + str(p.relative_to(ROOT)))).hexdigest() == sha(p)
    write(BASE / '交付校验.json', {'archive': dest.name, 'bytes': dest.stat().st_size,
                              'sha256': sha(dest), 'files': len(files), 'cloud_deployed': False,
                              'cloud_preopen_enabled': False, 'new_formal_signals': 0,
                              'old_files_verified': verify_old()})
    print(dest, sha(dest))


if __name__ == '__main__':
    import sys
    archive() if '--zip' in sys.argv else freeze()
