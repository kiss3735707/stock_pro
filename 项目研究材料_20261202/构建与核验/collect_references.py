from pathlib import Path
import urllib.request,urllib.parse,json,datetime,hashlib,concurrent.futures
OUT=Path(__file__).resolve().parent.parent/'参考来源'
SOURCES={
 'ridge_crossref':'https://api.crossref.org/works/10.1080%2F00401706.1970.10488634',
 'brier_crossref':'https://api.crossref.org/works/'+urllib.parse.quote('10.1175/1520-0493(1950)078<0001:VOFEIT>2.0.CO;2',safe=''),
 'bootstrap_crossref':'https://api.crossref.org/works/10.1214%2Faos%2F1176347265',
 'cme_faq':'https://www.cmegroup.com/articles/faqs/access-to-cme-group-settlement-data-faq.html',
 'sse_calendar_2026':'https://www.sse.com.cn/disclosure/dealinstruc/closed/c/c_20251222_10802510.shtml'
}
def fetch(item):
 key,url=item; start=datetime.datetime.now(datetime.timezone.utc).isoformat()
 try:
  req=urllib.request.Request(url,headers={'User-Agent':'ResearchMaterialCompilation/1.0'})
  with urllib.request.urlopen(req,timeout=20) as response:
   raw=response.read(); status=response.status
  filename=key+('.json' if 'crossref' in key else '.html'); (OUT/filename).write_bytes(raw)
  res={'key':key,'url':url,'received_at_utc':datetime.datetime.now(datetime.timezone.utc).isoformat(),'bytes':len(raw),'sha256':hashlib.sha256(raw).hexdigest(),'file':filename,'status':status}
  if 'crossref' in key:
   m=json.loads(raw)['message'];res['metadata']={k:m.get(k) for k in ['title','author','container-title','published','volume','issue','page','DOI','URL','link']}
  return res
 except Exception as e:return {'key':key,'url':url,'started_at_utc':start,'error':str(e)}
with concurrent.futures.ThreadPoolExecutor(max_workers=5) as pool: records=list(pool.map(fetch,SOURCES.items()))
(OUT/'来源核对记录.json').write_text(json.dumps(records,ensure_ascii=False,indent=2))
for r in records: print(json.dumps(r,ensure_ascii=False))
