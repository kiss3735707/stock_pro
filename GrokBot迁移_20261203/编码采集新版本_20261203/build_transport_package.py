"""Create a new immutable transport revision; keep all old files unchanged."""
from pathlib import Path
import datetime as dt
import hashlib
import json
import shutil
import zipfile

BASE = Path(__file__).resolve().parent
OLD = BASE.parent / 'gold_oil_paper'
DEST = BASE / 'gold_oil_paper_urlencoded_v1_1'

def sha(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()

def save(p, v):
    p.write_text(json.dumps(v, ensure_ascii=False, indent=2, allow_nan=False) + '\n')

def build():
    assert not DEST.exists(), 'Do not overwrite an existing release'
    shutil.copytree(OLD, DEST, ignore=shutil.ignore_patterns('__pycache__', 'cloud_logs', '.venv', 'package_manifest.json'))
    pointer = json.loads((OLD / 'active_version.json').read_text())
    old_bundle = OLD / pointer['bundle']
    old_manifest = json.loads((old_bundle / 'manifest.json').read_text())
    assert sha(old_bundle / 'manifest.json') == pointer['manifest_sha256']
    for name, value in old_manifest['files'].items():
        assert sha(old_bundle / name) == value
    original = (OLD / 'paper.py').read_text()
    before = '"url": f"https://web.ifzq.gtimg.cn/appstock/app/fqkline/get?param={symbol},day,,,70,"'
    after = '"url": "https://web.ifzq.gtimg.cn/appstock/app/fqkline/get?" + urllib.parse.urlencode({"param": f"{symbol},day,,,70,"})'
    assert original.count(before) == 1
    replacement = original.replace(before, after)
    (DEST / 'paper.py').write_text(replacement)
    protocol = json.loads((OLD / 'protocol.json').read_text())
    protocol['version'] = 'v1_20261202_transport_urlencode_20261203'
    protocol['transport_revision'] = {
        'change': 'URL percent-encoding of all three Tencent param values',
        'host': 'web.ifzq.gtimg.cn', 'automatic_fallback': False, 'automatic_retry': False,
        'data_fields_changed': False, 'model_parameters_changed': False,
        'parent_model_frozen_at_utc': old_manifest['frozen_at_utc'],
        'age_anchor_remains': protocol['earliest_candidate_date'],
    }
    save(DEST / 'protocol.json', protocol)
    rule = (OLD / '研究规则.md').read_text()
    rule += '''\n\n## 2026年12月3日采集传输修订\n\n本独立版本仅将原主机三个腾讯请求的param值用urllib.parse.urlencode编码，逗号变为%2C。主机、路径、解码后的参数、原始day字段、窗口、数据校验和8端点一次采集规则保持一致。不增加备用主机、自动重试或择优选价。改变的是HTTP请求表示方式，不声称修复了未确认的根因。\n\n模型参数及训练输入保留原字节。新版本冻结时刻用于证明新采集程序在信号之前已存在；模型的训练/拟合时点仍为2026年12月2日，最早候选日仍为12月3日，21交易日年龄不因传输修订重置。旧版本及所有旧记录继续保留。\n\n用户转述12月3日20:39的一次诊断中，原主机及候选备用主机均返回70条日线，与第二次演练保留的Yahoo中国石油数据在26个所需交易日按分一致。本地尚未取得该次云端原始文件，不能称为独立核验或盘前可用性认证。只有新版本在云端实际演练后，才能判断本次部署是否取得9条完整配对/窗口预测。\n'''
    (DEST / '研究规则.md').write_text(rule)
    frozen = dt.datetime.now(dt.timezone.utc)
    bundle = DEST / '冻结版本' / (frozen.strftime('%Y%m%dT%H%M%S%fZ') + '_urlencode')
    shutil.copytree(old_bundle, bundle)
    for name in ['paper.py', 'protocol.json', '研究规则.md']:
        shutil.copyfile(DEST / name, bundle / name)
    lineage = {
        'parent_bundle': pointer['bundle'], 'parent_manifest_sha256': pointer['manifest_sha256'],
        'parent_model_frozen_at_utc': old_manifest['frozen_at_utc'],
        'revision_frozen_at_utc': frozen.isoformat(), 'retraining_performed': False,
        'model_age_reset': False, 'automatic_retry_or_fallback_added': False,
        'identical_parent_file_hashes': {n: h for n, h in old_manifest['files'].items()
                                       if n not in ['paper.py', 'protocol.json', '研究规则.md']},
        'user_reported_cloud_diagnostic': {
            'time_beijing': '2026-12-03 20:39:38 to 20:39:40',
            'sha256_reported': '53dc15a996dc63f3ac59498ce47d8c54eb9a026c8e0d8dbc57b4089b50de73b3',
            'raw_files_received_and_independently_checked_here': False,
        },
    }
    save(bundle / 'transport_change.json', lineage)
    manifest = {**old_manifest, 'version': protocol['version'], 'frozen_at_utc': frozen.isoformat(),
                'parent_model_frozen_at_utc': old_manifest['frozen_at_utc'],
                'files': {str(p.relative_to(bundle)): sha(p) for p in sorted(bundle.rglob('*'))
                          if p.is_file() and p.name != 'manifest.json'}}
    save(bundle / 'manifest.json', manifest)
    save(DEST / 'active_version.json', {'bundle': str(bundle.relative_to(DEST)), 'manifest_sha256': sha(bundle / 'manifest.json')})
    config = json.loads((DEST / 'deployment_config.json').read_text())
    config.update({'deployment_id': 'grok_cloud_urlencoded_v1_1_20261203', 'cloud_preopen_enabled': False,
                   'first_formal_date': None, 'local_schedule_disabled_verified': False,
                   'phase': 'new_transport_revision_rehearsal_acceptance_only'})
    save(DEST / 'deployment_config.json', config)
    for name in ['本地迁移验收结果.json', '发给GrokBot的指令.txt', '先读我_部署说明.md']:
        (DEST / name).unlink()
    # The old bundle remains byte-identical in the release for lineage checks.
    for n, expected in old_manifest['files'].items():
        assert sha(DEST / pointer['bundle'] / n) == expected
    for n, expected in lineage['identical_parent_file_hashes'].items():
        assert sha(bundle / n) == expected
    save(BASE / '版本构建记录.json', {'status': 'built_not_cloud_deployed', **lineage,
                                   'new_bundle': str(bundle.relative_to(DEST)),
                                   'new_manifest_sha256': sha(bundle / 'manifest.json')})

def package():
    files = [p for p in sorted(DEST.rglob('*')) if p.is_file() and '__pycache__' not in p.parts
             and 'cloud_logs' not in p.parts and p.name != 'package_manifest.json']
    save(DEST / 'package_manifest.json', {'files': {str(p.relative_to(DEST)): sha(p) for p in files},
         'scope': 'distribution snapshot; mutable deployment_config excluded by checker'})
    files += [DEST / 'package_manifest.json']
    dest = BASE / 'GrokBot编码采集新版本_v1_1_20261203.zip'
    with zipfile.ZipFile(dest, 'w', zipfile.ZIP_DEFLATED, compresslevel=9) as z:
        for p in files:
            z.write(p, DEST.name + '/' + str(p.relative_to(DEST)))
    with zipfile.ZipFile(dest) as z:
        assert len(z.namelist()) == len(set(z.namelist())) == len(files)
        assert z.testzip() is None
        for p in files:
            assert hashlib.sha256(z.read(DEST.name + '/' + str(p.relative_to(DEST)))).hexdigest() == sha(p)
    print(json.dumps({'archive': str(dest), 'bytes': dest.stat().st_size, 'sha256': sha(dest), 'files': len(files)}, ensure_ascii=False))

if __name__ == '__main__':
    import sys
    package() if '--zip-only' in sys.argv else build()
