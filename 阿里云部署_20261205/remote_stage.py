"""Verify and extract the exact accepted release into a new directory only.

Compatible with system Python 3.6+. This script does not install a runtime,
contact data providers, enable formal publication, or create schedules.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import stat
import zipfile

EXPECTED_SHA256 = '89e3d720732938c589884be862b6357626fe1a013e7acc5e665b6c7ebd39265d'


def require(condition, message):
    if not condition:
        raise ValueError(message)


def stage(archive, destination):
    require(destination.is_absolute(), 'Destination must be absolute')
    require(not os.path.lexists(str(destination)), 'Destination already exists; do not overwrite')
    require(hashlib.sha256(archive.read_bytes()).hexdigest() == EXPECTED_SHA256,
            'Archive SHA256 differs from accepted V1.2')
    with zipfile.ZipFile(str(archive)) as source:
        members = source.infolist()
        names = [item.filename for item in members]
        require(len(names) == 109 and len(set(names)) == 109, 'Unexpected file count or duplicate')
        for item in members:
            path = PurePosixPath(item.filename)
            require(not path.is_absolute() and '..' not in path.parts and '\\' not in item.filename,
                    'Unsafe archive path')
            require(not stat.S_ISLNK(item.external_attr >> 16), 'Archive symlink rejected')
        require(source.testzip() is None, 'Archive CRC failure')
        # Exact accepted archive is verified before creating anything remotely.
        destination.mkdir(parents=True, exist_ok=False)
        source.extractall(str(destination))
    roots = list(destination.glob('*/package_manifest.json'))
    require(len(roots) == 1, 'Expected one application root')
    root = roots[0].parent
    manifest = json.loads(roots[0].read_text(encoding='utf-8'))
    require(len(manifest['files']) == 107, 'Unexpected protected file count')
    for relative, expected in manifest['files'].items():
        require(hashlib.sha256((root / relative).read_bytes()).hexdigest() == expected,
                'Protected file mismatch: ' + relative)
    config = json.loads((root / 'deployment_config.json').read_text(encoding='utf-8'))
    require(config['cloud_preopen_enabled'] is False, 'Formal publication must remain disabled')
    require(config['first_formal_date'] is None, 'Cutover date must remain unset')
    require(config['actual_orders_enabled'] is False, 'Actual orders must remain disabled')
    result = {
        'status': 'staged_only_not_runtime_accepted',
        'application_root': str(root),
        'archive_sha256': EXPECTED_SHA256,
        'archive_files': len(names),
        'protected_files_verified': len(manifest['files']),
        'cloud_preopen_enabled': False,
        'scheduler_created': False,
        'network_rehearsal_attempted': False,
    }
    (destination / 'stage_receipt.json').write_text(
        json.dumps(result, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    return result


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('archive', type=Path)
    parser.add_argument('destination', type=Path)
    args = parser.parse_args()
    print(json.dumps(stage(args.archive, args.destination), ensure_ascii=False, indent=2))
