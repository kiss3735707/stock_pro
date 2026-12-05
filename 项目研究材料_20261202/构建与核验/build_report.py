from pathlib import Path
from copy import deepcopy
import re,json
from docx import Document
from docx.shared import Inches,Pt,RGBColor
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.enum.table import WD_TABLE_ALIGNMENT,WD_CELL_VERTICAL_ALIGNMENT
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
OUT=Path(__file__).resolve().parent.parent
SOURCE=OUT/'商品价格与相关A股短期收益研究报告.md'
DEST=OUT/'商品价格与相关A股短期收益研究报告.docx'
PAGE_MAP=json.loads((OUT/'构建与核验/目录页码.json').read_text()) if (OUT/'构建与核验/目录页码.json').exists() else {}
NS={'m':'http://schemas.openxmlformats.org/officeDocument/2006/math'}
def el(tag,**attrs):
 x=OxmlElement(tag)
 for k,v in attrs.items():x.set(qn(k),str(v))
 return x
def mr(t,plain=False):
 r=el('m:r')
 if plain:
  pr=el('m:rPr');pr.append(el('m:sty',**{'m:val':'p'}));r.append(pr)
 rp=el('w:rPr');rf=el('w:rFonts',**{'w:ascii':'STIX Two Math','w:hAnsi':'STIX Two Math'});rp.append(rf);r.append(rp)
 tx=el('m:t');tx.text=t;tx.set(qn('xml:space'),'preserve');r.append(tx)
 return r
# Deliberately scoped LaTeX subset for the 33 report equations, producing native OMML.
class MathParser:
 syms={'Pi':'Π','tau':'τ','rho':'ρ','beta':'β','theta':'θ','sigma':'σ','delta':'δ','Delta':'Δ','mu':'μ','nabla':'∇','top':'⊤','in':'∈','le':'≤','ge':'≥','mid':'∣','sum':'∑','prod':'∏','quad':'  '}
 def __init__(self,s):self.s=s;self.i=0
 def ws(self):
  while self.i<len(self.s) and self.s[self.i].isspace():self.i+=1
 def group(self):
  self.ws()
  if self.i<len(self.s) and self.s[self.i]=='{':
   self.i+=1;v=self.seq('}');assert self.s[self.i]=='}';self.i+=1;return v
  return self.atom(scripts=False)
 def atom(self,scripts=True):
  self.ws();assert self.i<len(self.s)
  c=self.s[self.i]
  if c=='{':base=self.group()
  elif c=='\\':
   self.i+=1
   m=re.match('[A-Za-z]+',self.s[self.i:])
   if not m:
    base=[mr(self.s[self.i])];self.i+=1
   else:
    cmd=m.group();self.i+=len(cmd)
    if cmd in ['left','right']:return self.atom(scripts=scripts)
    if cmd=='frac':
     a=self.group();b=self.group();node=el('m:f');num=el('m:num');den=el('m:den');num.extend(a);den.extend(b);node.extend([num,den]);base=[node]
    elif cmd=='sqrt':
     node=el('m:rad');pr=el('m:radPr');pr.append(el('m:degHide',**{'m:val':'1'}));node.append(pr);node.append(el('m:deg'));e=el('m:e');e.extend(self.group());node.append(e);base=[node]
    elif cmd in ['hat','bar']:
     node=el('m:acc');pr=el('m:accPr');pr.append(el('m:chr',**{'m:val':'̂' if cmd=='hat' else '̄'}));node.append(pr);e=el('m:e');e.extend(self.group());node.append(e);base=[node]
    elif cmd in ['mathrm','mathbb','mathcal']:
     v=self.group();text=''.join(x.text or '' for n in v for x in n.iter() if x.tag==qn('m:t'))
     if cmd=='mathbb':text={'Z':'ℤ'}.get(text,text)
     if cmd=='mathcal':text={'F':'ℱ'}.get(text,text)
     base=[mr(text,True)]
    elif cmd in ['log','exp','arg','min','max']:base=[mr(cmd,True)]
    elif cmd in self.syms:base=[mr(self.syms[cmd])]
    else:raise ValueError('Unsupported command '+cmd)
  else:base=[mr('−' if c=='-' else c)];self.i+=1
  if scripts:
   sub=sup=None
   while True:
    self.ws()
    if self.i>=len(self.s) or self.s[self.i] not in '_^':break
    mark=self.s[self.i];self.i+=1;value=self.group()
    if mark=='_':sub=value
    else:sup=value
   if sub is not None or sup is not None:
    node=el('m:sSubSup' if sub is not None and sup is not None else 'm:sSub' if sub is not None else 'm:sSup');e=el('m:e');e.extend(base);node.append(e)
    if sub is not None:n=el('m:sub');n.extend(sub);node.append(n)
    if sup is not None:n=el('m:sup');n.extend(sup);node.append(n)
    base=[node]
  return base
 def seq(self,stop=None):
  result=[]
  while True:
   self.ws()
   if self.i>=len(self.s) or self.s[self.i]==stop:break
   result.extend(self.atom())
  return result

def fontstyle(style,size,latin='Times New Roman',cjk='Songti SC',bold=False):
 style.font.name=latin;style.font.size=Pt(size);style.font.bold=bold;style.font.italic=False;style.font.color.rgb=RGBColor(0,0,0)
 pr=style.element.get_or_add_rPr();rf=pr.find(qn('w:rFonts'))
 if rf is None:rf=el('w:rFonts');pr.append(rf)
 for k,v in [('w:ascii',latin),('w:hAnsi',latin),('w:eastAsia',cjk)]:rf.set(qn(k),v)
 for attr in ['w:asciiTheme','w:hAnsiTheme','w:eastAsiaTheme','w:cstheme']:
  if qn(attr) in rf.attrib:del rf.attrib[qn(attr)]
 lang=el('w:lang',**{'w:val':'zh-CN','w:eastAsia':'zh-CN'});pr.append(lang)

def inline(p,text):
 # Prevent CJK line-breaking from splitting decimal numbers or percentages.
 text=re.sub(r'[+−]?\d+(?:[.,]\d+)*(?:%|‰)?',lambda m:'\u2060'.join(m.group()),text)
 for token in re.split(r'(\*\*.*?\*\*|`[^`]+`)',text):
  if not token:continue
  if token.startswith('**') and token.endswith('**'):p.add_run(token[2:-2]).bold=True
  elif token.startswith('`') and token.endswith('`'):
   r=p.add_run(token[1:-1]);r.font.name='Courier New';r.font.size=Pt(8.5)
  else:p.add_run(token)

doc=Document();sec=doc.sections[0];sec.page_width=Inches(8.5);sec.page_height=Inches(11)
sec.top_margin=Inches(.75);sec.bottom_margin=Inches(.70);sec.left_margin=sec.right_margin=Inches(.85);sec.footer_distance=Inches(.3)
fontstyle(doc.styles['Normal'],11)
doc.styles['Normal'].element.get_or_add_pPr().append(el('w:wordWrap',**{'w:val':'0'}))
pf=doc.styles['Normal'].paragraph_format;pf.line_spacing=Pt(18);pf.space_after=Pt(5);pf.widow_control=True
for name,size in [('Title',22),('Subtitle',13),('Heading 1',16),('Heading 2',12.5),('Heading 3',11.5)]:
 fontstyle(doc.styles[name],size,cjk='Heiti SC',bold=name!='Subtitle')
 sp=doc.styles[name].paragraph_format;sp.line_spacing=1.1;sp.space_before=Pt(15 if name.startswith('Heading') else 0);sp.space_after=Pt(8);sp.keep_with_next=True
for name in ['TOC 1','TOC Heading']:
 if name not in doc.styles:doc.styles.add_style(name,1)
 fontstyle(doc.styles[name],10.5 if name=='TOC 1' else 16,cjk='Songti SC' if name=='TOC 1' else 'Heiti SC',bold=name!='TOC 1')
 doc.styles[name].paragraph_format.space_after=Pt(4)
for node in list(doc.styles.element.iter(qn('w:pBdr'))):
 node.getparent().remove(node)
settings=doc.settings.element;mp=el('m:mathPr');mp.append(el('m:mathFont',**{'m:val':'STIX Two Math'}));settings.append(mp)
settings.append(el('w:updateFields',**{'w:val':'true'}))
# A real PAGE field in the footer.
p=sec.footer.paragraphs[0];p.alignment=WD_ALIGN_PARAGRAPH.CENTER
r=p.add_run();r.font.size=Pt(9);r._r.append(el('w:fldChar',**{'w:fldCharType':'begin'}));it=el('w:instrText');it.text=' PAGE ';r._r.append(it);r._r.append(el('w:fldChar',**{'w:fldCharType':'separate'}));tt=el('w:t');tt.text='1';r._r.append(tt);r._r.append(el('w:fldChar',**{'w:fldCharType':'end'}))
raw=SOURCE.read_text();lines=raw.splitlines()
# Native TOC field with cached heading links and page fields; verified page values added after render.
headings=['摘要','阅读指引']+[m.group(1) for m in re.finditer(r'^# (.+)$',raw,re.M)][1:]
# The first two entries originate from level-2 Markdown front matter.
bookmarks={h:f'chapter_{i:02}' for i,h in enumerate(headings,1)}
def toc():
 doc.add_page_break();p=doc.add_paragraph('目录','TOC Heading')
 first=doc.add_paragraph(style='TOC 1');r=first.add_run();r._r.append(el('w:fldChar',**{'w:fldCharType':'begin'}));it=el('w:instrText');it.text=' TOC \\o "1-1" \\h \\z \\u ';r._r.append(it);r._r.append(el('w:fldChar',**{'w:fldCharType':'separate'}))
 for i,h in enumerate(headings):
  p=first if i==0 else doc.add_paragraph(style='TOC 1')
  tabs=el('w:tabs');tabs.append(el('w:tab',**{'w:val':'right','w:leader':'dot','w:pos':'9792'}));p._p.get_or_add_pPr().append(tabs)
  hl=el('w:hyperlink',**{'w:anchor':bookmarks[h],'w:history':'1'});rr=el('w:r');tx=el('w:t');tx.text=h;rr.append(tx);hl.append(rr);p._p.append(hl);p.add_run('\t')
  r=p.add_run();r._r.append(el('w:fldChar',**{'w:fldCharType':'begin'}));it=el('w:instrText');it.text=' PAGEREF '+bookmarks[h]+' \\h ';r._r.append(it);r._r.append(el('w:fldChar',**{'w:fldCharType':'separate'}));tx=el('w:t');tx.text=str(PAGE_MAP.get(h,''));r._r.append(tx);r._r.append(el('w:fldChar',**{'w:fldCharType':'end'}))
 p.add_run()._r.append(el('w:fldChar',**{'w:fldCharType':'end'}));doc.add_page_break()

def mark(p,text):
 if text not in bookmarks:return
 bid=str(headings.index(text)+1);beg=el('w:bookmarkStart',**{'w:id':bid,'w:name':bookmarks[text]});end=el('w:bookmarkEnd',**{'w:id':bid});p._p.insert(0,beg);p._p.append(end)

def addtable(block):
 rows=[[c.strip() for c in line.strip().strip('|').split('|')] for line in block]
 rows=[r for r in rows if not all(re.match(r'^:?-+:?$',c) for c in r)]
 n=len(rows[0]);assert all(len(r)==n for r in rows)
 header=rows[0]
 if n==6:widths=[1.45,.42,.98,.98,1.02,1.95] if '区间' in header[-1] else [1.5,.42,1.06,1.06,1.08,1.68]
 elif n==5:widths=[1.60,1.0,1.35,1.40,1.45] if '共同样本数' in header else [2.0,1.1,1.1,1.25,1.35]
 elif n==4:widths=[2.15,1.15,1.75,1.75]
 elif n==3:widths=[1.55,2.85,2.40] if header[0]=='编号' else [1.7,2.55,2.55]
 else:widths=[6.8/n]*n
 if header[0]=='配对及相位':widths=[1.65,.46,.66,.66,.83,2.54]
 if header[0]=='符号':widths=[.95,2.35,3.5]
 if header[0]=='项目':widths=[1.3,5.5]
 if header[0]=='股票':widths=[1.12,1.15,1.95,2.58]
 t=doc.add_table(rows=len(rows),cols=n);t.alignment=WD_TABLE_ALIGNMENT.CENTER;t.autofit=False
 pr=t._tbl.tblPr
 for node in list(pr):
  if node.tag in [qn('w:tblBorders'),qn('w:tblW'),qn('w:tblLayout')]:pr.remove(node)
 pr.append(el('w:tblLayout',**{'w:type':'fixed'}));pr.append(el('w:tblW',**{'w:w':str(round(6.8*1440)),'w:type':'dxa'}))
 borders=el('w:tblBorders')
 for edge in ['top','left','bottom','right','insideH','insideV']:borders.append(el('w:'+edge,**{'w:val':'single','w:sz':'4','w:color':'D9D9D9'}))
 pr.append(borders)
 grid=t._tbl.tblGrid
 for x in list(grid):grid.remove(x)
 for w in widths:grid.append(el('w:gridCol',**{'w:w':str(round(w*1440))}))
 for i,row in enumerate(t.rows):
  trpr=row._tr.get_or_add_trPr();trpr.append(el('w:cantSplit'))
  if i==0:trpr.append(el('w:tblHeader'))
  for j,cell in enumerate(row.cells):
   cell.width=Inches(widths[j]);cell.vertical_alignment=WD_CELL_VERTICAL_ALIGNMENT.CENTER
   tcpr=cell._tc.get_or_add_tcPr();mar=el('w:tcMar')
   for edge,v in [('top',65),('bottom',65),('left',85),('right',85)]:mar.append(el('w:'+edge,**{'w:w':str(v),'w:type':'dxa'}))
   tcpr.append(mar)
   if i==0:tcpr.append(el('w:shd',**{'w:fill':'EEEEEE'}))
   p=cell.paragraphs[0];p.paragraph_format.space_after=Pt(0);p.paragraph_format.space_before=Pt(0);p.paragraph_format.line_spacing=1.12;p.paragraph_format.keep_with_next=i<2
   p.alignment=WD_ALIGN_PARAGRAPH.LEFT if j==0 or (n<=3 and j>0) else WD_ALIGN_PARAGRAPH.CENTER
   inline(p,rows[i][j])
   for r in p.runs:r.font.size=Pt(9.5);r.bold=i==0
 # Breathing room without retaining a blank flow paragraph.
 t.rows[-1].cells[0].paragraphs[0].paragraph_format.space_after=Pt(2)
 return t

idx=0;eqn=0;have_chapter=False;has_toc=False;tables=0
while idx<len(lines):
 line=lines[idx].strip()
 if not line:idx+=1;continue
 if line=='$$':
  eq=[];idx+=1
  while idx<len(lines) and lines[idx].strip()!='$$':eq.append(lines[idx]);idx+=1
  latex=' '.join(eq);eqn+=1;p=doc.add_paragraph();p.alignment=WD_ALIGN_PARAGRAPH.CENTER;p.paragraph_format.space_before=Pt(7);p.paragraph_format.space_after=Pt(8);p.paragraph_format.keep_together=True;p.paragraph_format.line_spacing=1.0
  om=el('m:oMath');om.extend(MathParser(latex).seq());p._p.append(om)
  r=p.add_run(f'   ({eqn})');r.font.size=Pt(9.5)
  # Smaller type on the two longest displays, retaining legibility.
  if eqn in [16,27]:
   pp=p._p.get_or_add_pPr();rp=el('w:rPr');rp.append(el('w:sz',**{'w:val':'20'}));pp.append(rp)
  idx+=1;continue
 if line.startswith('|'):
  block=[]
  while idx<len(lines) and lines[idx].strip().startswith('|'):block.append(lines[idx]);idx+=1
  addtable(block);tables+=1;continue
 if line.startswith('# '):
  h=line[2:]
  if idx==0:p=doc.add_paragraph(h,'Title')
  else:
   if not has_toc:toc();has_toc=True
   have_chapter=True;p=doc.add_paragraph(h,'Heading 1');mark(p,h)
  idx+=1;continue
 if line.startswith('## '):
  h=line[3:]
  if h=='阅读指引' and not has_toc:toc();has_toc=True
  style='Heading 2' if have_chapter else 'Heading 1';p=doc.add_paragraph(h,style);mark(p,h);idx+=1;continue
 p=doc.add_paragraph();inline(p,line)
 if idx<7:
  p.style='Subtitle' if '黄金与赤峰黄金' in line else 'Normal';p.paragraph_format.space_after=Pt(8)
 elif line.startswith('关键词'):p.paragraph_format.space_after=Pt(10)
 elif line.startswith('[R') or line.startswith('[P'):
  p.paragraph_format.line_spacing=Pt(14.5)
  for r in p.runs:r.font.size=Pt(9.5)
 idx+=1
props=doc.core_properties;props.title='商品价格与相关A股短期收益研究报告';props.subject='黄金和原油的增量预测、现金审计与前瞻记录';props.author='';props.last_modified_by='';props.keywords='黄金 原油 A股 增量预测 研究';props.comments=''
doc.save(DEST)
(OUT/'构建与核验/排版结构.json').write_text(json.dumps({'native_equations':eqn,'native_tables':tables,'toc_headings':headings,'bookmarks':bookmarks,'source_chars':len(raw),'output_bytes':DEST.stat().st_size},ensure_ascii=False,indent=2))
print(json.dumps({'docx':str(DEST),'equations':eqn,'tables':tables,'toc_headings':len(headings),'bytes':DEST.stat().st_size},ensure_ascii=False))
