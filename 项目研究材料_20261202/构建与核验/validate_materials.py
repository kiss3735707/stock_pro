from pathlib import Path
import json,hashlib,zipfile,re
import numpy as np
from lxml import etree
OUT=Path(__file__).resolve().parent.parent;ROOT=OUT.parent
ld=lambda p:json.loads((ROOT/p).read_text())
manifest=json.loads((OUT/'原始资料清单.json').read_text());orig=[]
for rec in manifest['files']:
 raw=(ROOT/rec['path']).read_bytes();assert hashlib.sha256(raw).hexdigest()==rec['sha256'];assert len(raw)==rec['bytes'];orig.append(rec['path'])
pred=ld('预测研究数据/rolling_predictions.json');results=ld('预测研究数据/forecast_results.json');scorechecks=[]
for pair,rows in pred.items():
 for h in [1,2,3]:
  r=[a for a in rows if a['horizon']==h and a['actual'] is not None];y=np.array([a['actual'] for a in r]);m=results['studies'][pair]['rolling_metrics'][str(h)];assert len(r)==m['n']
  for n in ['constant','controls','augmented']:
   yhat=np.array([a['return_'+n] for a in r]);p=np.array([a['probability_'+n] for a in r]);dy=(y>0).astype(float)
   vals={'mse':np.mean((y-yhat)**2),'mae':np.mean(np.abs(y-yhat)),'brier':np.mean((dy-p)**2),'log_loss':np.mean(-(dy*np.log(p)+(1-dy)*np.log(1-p))),'direction_accuracy':np.mean((p>.5)==dy)}
   for k,v in vals.items():assert abs(v-m[n][k])<1e-12,(pair,h,n,k)
  scorechecks.append({'pair':pair,'horizon':h,'rows':len(r),'passed':True})
slots=ld('交易模拟审计数据/fixed_schedule_selection.json');slotchecks=[]
for pair,v in slots.items():
 for phase,s in v['yahoo'].items():
  delta=np.array([(int(r['augmented'])-int(r['controls']))*r['unit_return'] for r in s['rows']]);assert len(delta)==s['slots'];assert abs(delta.mean()-s['bootstrap']['mean_per_slot'])<1e-12
  slotchecks.append({'pair':pair,'phase':phase,'slots':len(delta),'passed':True})
base=ROOT/'前瞻模拟_v1_20261202';active=json.loads((base/'active_version.json').read_text());bundle=base/'冻结版本/20261202T130121082456Z';models=json.loads((bundle/'models.json').read_text());data=json.loads((bundle/'training_dataset.json').read_text());modelchecks=[]
for key,m in models.items():
 pair,hx,name=key.split('/');h=int(hx[1:]);names=['stock_lag1','stock_lag5','stock_vol20','market_lag1','market_lag5','commodity_new','commodity_lag5']
 rows=[r for r in data['datasets'][pair]['rows'] if r['valid_features'] and r.get(f'y_{h}') is not None and r.get(f'exit_date_{h}') and r[f'exit_date_{h}']<='2026-11-30' and all(r.get(k) is not None and np.isfinite(r[k]) for k in names)]
 assert len(rows)==m['n'];x=np.array([[r[k] for k in m['features']] for r in rows]);y=np.array([r[f'y_{h}'] for r in rows]);mean=x.mean(0);scale=x.std(0);scale=np.where(scale>1e-12,scale,1.);z=np.column_stack([np.ones(len(x)),(x-mean)/scale]);reg=np.column_stack([np.zeros(x.shape[1]),np.eye(x.shape[1])])*np.sqrt(10)
 beta=np.linalg.lstsq(np.vstack([z,reg]),np.r_[y,np.zeros(x.shape[1])],rcond=None)[0];err=float(np.max(abs(beta-np.array(m['ridge']))));assert err<1e-10
 modelchecks.append({'model':key,'n':len(rows),'independent_coefficient_error':err})
ns={'w':'http://schemas.openxmlformats.org/wordprocessingml/2006/main','m':'http://schemas.openxmlformats.org/officeDocument/2006/math'}
with zipfile.ZipFile(OUT/'商品价格与相关A股短期收益研究报告.docx') as z:
 xml=etree.fromstring(z.read('word/document.xml'));styles=etree.fromstring(z.read('word/styles.xml'));core=z.read('docProps/core.xml').decode()
 assert len(xml.findall('.//m:oMath',ns))==33;assert len(xml.findall('.//w:tbl',ns))==24
 assert all(t.find('w:tr/w:trPr/w:tblHeader',ns) is not None for t in xml.findall('.//w:tbl',ns))
 assert any('TOC ' in (x.text or '') for x in xml.findall('.//w:instrText',ns))
 assert '{{' not in ''.join(xml.itertext());assert not re.search('dc:creator>[^<]+',core)
text=(OUT/'商品价格与相关A股短期收益研究报告.md').read_text();assert not re.search(r'\{\{[A-Z_]+\}\}',text)
gloss=text.split('# 附录C 专业术语解释')[1].split('# 附录D')[0];terms=re.findall(r'^\*\*(.+?)\*\*',gloss,re.M)
formal=list((base/'正式记录').glob('*.json'));assert len(formal)==0
report={'status':'passed','scope':'本次整理的源文件保全、数值与原生结构核对；不刷新市场数据、不重跑完整交易引擎','original_file_hashes':len(orig),'source_bytes':manifest['total_bytes'],'prediction_score_checks':scorechecks,'equal_capital_slot_checks':slotchecks,'independent_frozen_models':modelchecks,'native_equations':33,'native_tables':24,'glossary_entries':len(terms),'formal_prediction_days':len(formal),'main_characters':len(text)}
(OUT/'构建与核验/材料核验结果.json').write_text(json.dumps(report,ensure_ascii=False,indent=2));print(json.dumps({k:v for k,v in report.items() if not isinstance(v,list)},ensure_ascii=False))
