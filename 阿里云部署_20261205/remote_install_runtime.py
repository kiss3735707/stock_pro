"""Install the verified, isolated runtime bundle with no network requests."""
import argparse
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import subprocess
import tarfile

APP = Path('/opt/gold_oil_paper/releases/v1_2_20261205/gold_oil_paper_v1_2')
DEST = Path('/opt/gold_oil_paper/runtime/py31214_numpy235')


def require(condition, message):
    if not condition:
        raise ValueError(message)


def install(bundle, expected):
    require(hashlib.sha256(bundle.read_bytes()).hexdigest() == expected, 'Bundle SHA256 mismatch')
    require(not os.path.lexists(DEST), 'Runtime destination already exists')
    require(not os.path.lexists(APP / '.venv'), 'Application venv already exists')
    require((APP / 'package_manifest.json').is_file(), 'Stage the accepted application first')
    with tarfile.open(bundle, 'r:gz') as archive:
        for member in archive.getmembers():
            path = PurePosixPath(member.name)
            require(not path.is_absolute() and '..' not in path.parts, 'Unsafe runtime path')
        DEST.mkdir(parents=True, exist_ok=False)
        archive.extractall(DEST, filter='data')
    manifest = json.loads((DEST / 'runtime_bundle_manifest.json').read_text())
    for relative, item in manifest['files'].items():
        path = DEST / relative
        if 'symlink' in item:
            require(path.is_symlink() and str(path.readlink()) == item['symlink'], 'Runtime symlink changed')
        else:
            require(not path.is_symlink(), 'Unexpected runtime symlink')
            require(hashlib.sha256(path.read_bytes()).hexdigest() == item['sha256'], 'Runtime file changed: ' + relative)
    python = DEST / 'python/bin/python3.12'
    subprocess.run([str(python), '--version'], check=True)
    subprocess.run([str(python), '-m', 'venv', str(APP / '.venv')], check=True)
    vpython = APP / '.venv/bin/python'
    wheels = list((DEST / 'wheels').glob('numpy-2.3.5-cp312-cp312-*.whl'))
    require(len(wheels) == 1, 'Expected pinned NumPy wheel')
    subprocess.run([str(vpython), '-m', 'pip', 'install', '--no-index', '--no-deps',
                    '--disable-pip-version-check', str(wheels[0])], check=True)
    subprocess.run([str(vpython), '-c',
                    'import platform,numpy; assert platform.python_version()=="3.12.14"; '
                    'assert numpy.__version__=="2.3.5"; print(platform.python_version(),numpy.__version__)'], check=True)
    report = {'status': 'runtime_installed_offline', 'bundle_sha256': expected,
              'python': '3.12.14', 'numpy': '2.3.5', 'application_root': str(APP),
              'runtime_files_verified': len(manifest['files']), 'network_requests': 0}
    (DEST / 'runtime_install_receipt.json').write_text(json.dumps(report, indent=2) + '\n')
    print(json.dumps(report, indent=2))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('bundle', type=Path)
    parser.add_argument('sha256')
    args = parser.parse_args()
    install(args.bundle, args.sha256)
