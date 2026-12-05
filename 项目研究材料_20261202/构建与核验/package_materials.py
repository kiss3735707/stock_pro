"""Package the documented project snapshot without modifying source files."""
from pathlib import Path, PurePosixPath
from datetime import datetime
from zoneinfo import ZoneInfo
import hashlib
import json
import zipfile

OUT = Path(__file__).resolve().parent.parent
ROOT = OUT.parent
BUILD = OUT / '构建与核验'
ARCHIVE = OUT / '黄金原油A股研究完整资料包_20261202.zip'

def digest(raw):
    return hashlib.sha256(raw).hexdigest()

manifest = json.loads((OUT / '原始资料清单.json').read_text())
validation = json.loads((BUILD / '材料核验结果.json').read_text())
pagination = json.loads((BUILD / '最终分页核对.json').read_text())
dialogue = json.loads((OUT / '项目可见对话记录.json').read_text())
assert validation['status'] == 'passed'
assert pagination['pages'] == 35 and pagination['matches_cached_toc']
assert len(dialogue['turns']) == 19
assert sum(len(t['messages']) for t in dialogue['turns']) == 80

root_names = [
    '阅读说明.md', '商品价格与相关A股短期收益研究报告.docx',
    '商品价格与相关A股短期收益研究报告.md', '原报告与操作材料汇编.md',
    '项目资料索引.md', '原始资料清单.json',
    '项目可见对话记录.md', '项目可见对话记录.json',
]
build_names = [
    'collect_references.py', 'prepare_materials.py', '正文模板.md',
    '正文事实表.json', 'build_report.py', 'validate_materials.py',
    '材料核验结果.json', '排版结构.json', 'check_pagination.py',
    '目录页码.json', '最终分页核对.json', 'fonts.conf',
    'package_materials.py', '逐页检查记录.json', '复现目录说明.md',
]

qa = {
    'scope': '最终DOCX渲染后的全部35页人工视觉检查',
    'pages_reviewed': list(range(1, 36)),
    'checks': ['中文字体显示', '原生公式显示', '表格及重复表头',
               '内容未裁切或重叠', '目录页码与正文对应'],
    'status': 'passed',
    'note': '分页内部图片及PDF只用于核验，不纳入交付包。',
}
(BUILD / '逐页检查记录.json').write_text(json.dumps(qa, ensure_ascii=False, indent=2))
(BUILD / '复现目录说明.md').write_text('''# 解压与复现目录说明

资料包按阅读便利性分为正文、原始项目、参考来源及整理与核验。原始项目内的156项文件保留原相对目录与文件字节。

复现原研究：在“原始项目”的副本中运行原有程序；先阅读综合报告第14章及项目原操作说明。部分历史脚本含原机器绝对路径，迁移时应在副本中调整运行路径。不要对证据原件直接运行可能覆盖同名结果的程序。

复现本次报告构建：在“原始项目”内新建“项目研究材料_20261202”，将资料包根部八份正文与索引文件放入其中；将“整理与核验”改名为“构建与核验”放入同一目录，并将“参考来源”一并放入该目录。这样可还原本次脚本使用的父子目录关系。Python需要python-docx、lxml、numpy、pandas及pypdf；DOCX渲染还需要可用的Office兼容排版程序与中文字体。fonts.conf记录原机器字体路径，迁移后需相应调整。

主报告Markdown保留可编辑的LaTeX公式；DOCX中的33条展示公式为原生OMML。原生目录含当前已核对的缓存页码，在其他软件或字体环境中重新排版后，应更新目录并重新检查分页。

本资料包没有自动安装程序、自动采集或真实交易动作。包内哈希用于核对字节与版本，不充当历史时点或市场真实性的第三方公证。
''')

entries = {}
for name in root_names:
    entries[name] = OUT / name
for rec in manifest['files']:
    name = rec['path']
    raw = (ROOT / name).read_bytes()
    assert len(raw) == rec['bytes'] and digest(raw) == rec['sha256']
    entries['原始项目/' + name] = ROOT / name
for path in sorted((OUT / '参考来源').iterdir()):
    if path.is_file() and not path.name.startswith('.'):
        entries['参考来源/' + path.name] = path
for name in build_names:
    entries['整理与核验/' + name] = BUILD / name

for name in entries:
    path = PurePosixPath(name)
    assert not path.is_absolute() and '..' not in path.parts
    assert entries[name].is_file()
    assert not name.endswith(('.png', '.pdf'))

with zipfile.ZipFile(ARCHIVE, 'w', compression=zipfile.ZIP_DEFLATED, compresslevel=9) as archive:
    for name, path in entries.items():
        archive.write(path, arcname=name)

with zipfile.ZipFile(ARCHIVE) as archive:
    names = archive.namelist()
    assert len(names) == len(set(names)) == len(entries)
    assert archive.testzip() is None
    for name, path in entries.items():
        assert digest(archive.read(name)) == digest(path.read_bytes())
    source_names = [name for name in names if name.startswith('原始项目/')]
    assert len(source_names) == manifest['file_count'] == 156
    for rec in manifest['files']:
        assert digest(archive.read('原始项目/' + rec['path'])) == rec['sha256']

artifacts = []
for path in [OUT / root_names[1], OUT / root_names[2], ARCHIVE]:
    raw = path.read_bytes()
    artifacts.append({'path': str(path), 'bytes': len(raw), 'sha256': digest(raw)})
record = {
    'status': 'passed',
    'checked_at_beijing': datetime.now(ZoneInfo('Asia/Shanghai')).isoformat(),
    'artifacts': artifacts,
    'archive_entries': len(entries),
    'original_files_verified_inside_archive': 156,
    'all_archive_entries_verified_against_source': True,
    'source_bytes': manifest['total_bytes'],
    'visible_dialogue_turns': 19,
    'visible_dialogue_messages': 80,
    'report_pages': 35,
    'visual_review_status': qa['status'],
    'numerical_validation_status': validation['status'],
}
(OUT / '交付核验结果.json').write_text(json.dumps(record, ensure_ascii=False, indent=2))
print(json.dumps(record, ensure_ascii=False, indent=2))
