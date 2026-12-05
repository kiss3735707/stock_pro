"""Build a portable copy; never modify the original research directory."""
from pathlib import Path
import hashlib
import json
import shutil
import zipfile

BASE = Path(__file__).resolve().parent
SOURCE = BASE.parent / '前瞻模拟_v1_20261202'
DEST = BASE / 'gold_oil_paper'

def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()

def build():
    DEST.mkdir(exist_ok=True)
    pointer = json.loads((SOURCE / 'active_version.json').read_text())
    bundle = SOURCE / pointer['bundle']
    manifest = json.loads((bundle / 'manifest.json').read_text())
    assert sha(bundle / 'manifest.json') == pointer['manifest_sha256']
    originals = ['active_version.json', 'paper.py', 'protocol.json', '研究规则.md', 'test_paper.py',
                 pointer['bundle'] + '/manifest.json']
    originals += [pointer['bundle'] + '/' + name for name in manifest['files']]
    rehearsal = '演练记录/20261202T130142123785Z'
    originals += [str(p.relative_to(SOURCE)) for p in (SOURCE / rehearsal).iterdir() if p.is_file()]
    rows = []
    for name in originals:
        source = SOURCE / name
        if name.startswith('演练记录/'):
            target_name = name.replace('演练记录/', 'historical_rehearsal/', 1)
        else:
            target_name = name
        target = DEST / target_name
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source, target)
        assert sha(target) == sha(source)
        rows.append({'original_relative_path': name, 'package_path': target_name,
                     'bytes': source.stat().st_size, 'sha256': sha(source)})
    for name, expected in manifest['files'].items():
        assert sha(DEST / pointer['bundle'] / name) == expected
    (BASE / '原文件保全核对.json').write_text(json.dumps({
        'status': 'passed', 'source_files_preserved': len(rows),
        'bundle_manifest_sha256': pointer['manifest_sha256'], 'files': rows,
    }, ensure_ascii=False, indent=2))

def package():
    files = []
    for path in sorted(DEST.rglob('*')):
        if path.is_file() and '__pycache__' not in path.parts and not path.name.startswith('.'):
            if path.parts[len(DEST.parts)] in ['cloud_logs', '演练记录', '正式记录', '发布凭据', '盘前运行', '评价记录']:
                continue
            files.append(path)
    payload = {str(p.relative_to(DEST)): sha(p) for p in files if p.name != 'package_manifest.json'}
    (DEST / 'package_manifest.json').write_text(json.dumps({'files': payload,
        'scope': 'distribution snapshot, not an external timestamp proof'}, ensure_ascii=False, indent=2))
    files = [p for p in files if p.name != 'package_manifest.json'] + [DEST / 'package_manifest.json']
    archive = BASE / 'GrokBot黄金原油盘前模拟迁移包_20261203.zip'
    with zipfile.ZipFile(archive, 'w', zipfile.ZIP_DEFLATED, compresslevel=9) as z:
        for p in files:
            z.write(p, 'gold_oil_paper/' + str(p.relative_to(DEST)))
    with zipfile.ZipFile(archive) as z:
        assert len(z.namelist()) == len(set(z.namelist())) == len(files)
        assert z.testzip() is None
        for p in files:
            raw = z.read('gold_oil_paper/' + str(p.relative_to(DEST)))
            assert hashlib.sha256(raw).hexdigest() == sha(p)
    print(json.dumps({'archive': str(archive), 'bytes': archive.stat().st_size,
                      'sha256': sha(archive), 'entries': len(files)}, ensure_ascii=False))

if __name__ == '__main__':
    import sys
    if '--zip-only' not in sys.argv:
        build()
    else:
        package()
