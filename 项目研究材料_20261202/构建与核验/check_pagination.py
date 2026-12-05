from pathlib import Path
from pypdf import PdfReader
import json,re,sys
out=Path(__file__).resolve().parent.parent;render=Path(sys.argv[1]) if len(sys.argv)>1 else out/'构建与核验/定稿渲染';rd=PdfReader(next(render.glob('*.pdf')))
heads=json.loads((out/'构建与核验/排版结构.json').read_text())['toc_headings'];cached=json.loads((out/'构建与核验/目录页码.json').read_text());mapping={};norm=lambda x:re.sub(r'\s+','',x)
for i,p in enumerate(rd.pages,1):
 txt=p.extract_text();lines=txt.splitlines()
 for h in heads:
  if any(norm(x)==norm(h) for x in lines):mapping[h]=i
assert set(mapping)==set(heads)
record={'pages':len(rd.pages),'toc_mapping':mapping,'matches_cached_toc':mapping==cached,'render_directory':str(render.resolve())}
(out/'构建与核验/最终分页核对.json').write_text(json.dumps(record,ensure_ascii=False,indent=2));(out/'构建与核验/目录页码.json').write_text(json.dumps(mapping,ensure_ascii=False,indent=2));(out/'构建与核验/定稿渲染文本.txt').write_text('\n\n'.join(f'PAGE {i}\n{p.extract_text()}' for i,p in enumerate(rd.pages,1)))
print(json.dumps(record,ensure_ascii=False));print('first_page_end',rd.pages[0].extract_text()[-300:])
