from pathlib import Path
import json,re,hashlib,datetime
OUT=Path(__file__).resolve().parent.parent
ROOT=OUT.parent
load=lambda p:json.loads((ROOT/p).read_text())
f=load('预测研究数据/forecast_results.json'); br=load('稳健性验证数据/binned_results.json')
cs=load('交易模拟审计数据/cash_sensitivity_summary.json');fa=load('交易模拟审计数据/fixed_schedule_accounts.json');fs=load('交易模拟审计数据/fixed_schedule_selection.json')
models=load('前瞻模拟_v1_20261202/冻结版本/20261202T130121082456Z/models.json')
manifest=json.loads((OUT/'原始资料清单.json').read_text())
keys=['gold_chifeng','brent_petrochina','wti_petrochina']; names={'gold_chifeng':'黄金与赤峰黄金','brent_petrochina':'布伦特与中国石油','wti_petrochina':'WTI与中国石油'};mn={'controls':'基准','augmented':'增强','constant':'常数'}
def pc(x,d=2,sign=True):return f'{x*100:+.{d}f}%' if sign else f'{x*100:.{d}f}%'
def table(head,rows):return '\n'.join(['|'+'|'.join(map(str,head))+'|','|'+'|'.join(['---']*len(head))+'|']+['|'+'|'.join(map(str,r))+'|' for r in rows])
tables={}
tables['COVERAGE']=table(['配对','日历行','特征有效','h2目标完整','h2滚动评分'],[[names[k],f['studies'][k]['coverage']['calendar_rows'],f['studies'][k]['coverage']['valid_feature_rows'],f['studies'][k]['coverage']['usable_targets']['2'],f['studies'][k]['rolling_metrics']['2']['n']] for k in keys])
tables['DESCRIPTIVE']=table(['配对','共同样本数','商品与跳空相关','商品与前收至收盘相关','商品与T0至+2相关'],[[names[k],d['n'],f"{d['corr_opening_gap']:.3f}",f"{d['corr_close_to_close']:.3f}",f"{d['corr_new_commodity']:.3f}"] for k in keys for d in [f['studies'][k]['descriptive_all_valid_days']['2']]])
tables['MAIN_METRICS']=table(['配对','评分数','基准方向准确率','增强方向准确率','MSE改善','近似95%区间'],[[names[k],m['n'],pc(m['controls']['direction_accuracy'],sign=False),pc(m['augmented']['direction_accuracy'],sign=False),pc(m['incremental']['r2_relative_controls']),'['+', '.join(pc(v) for v in m['uncertainty']['r2_relative_controls_95_interval'])+']'] for k in keys for m in [f['studies'][k]['rolling_metrics']['2']]])
tables['MODEL_SCORES']=table(['配对与模型','MSE','Brier','对数损失','AUC'],[[names[k]+' '+mn[n],f"{m[n]['mse']:.7f}",f"{m[n]['brier']:.6f}",f"{m[n]['log_loss']:.6f}",f"{m[n]['auc']:.3f}"] for k in keys for m in [f['studies'][k]['rolling_metrics']['2']] for n in ['constant','controls','augmented']])
tables['HORIZONS']=table(['配对','T0+1 MSE改善','T0+2 MSE改善','T0+3 MSE改善'],[[names[k]]+[pc(f['studies'][k]['rolling_metrics'][str(h)]['incremental']['r2_relative_controls']) for h in [1,2,3]] for k in keys])
tables['BINNED']=table(['配对','线性改善','分组改善','分组近似95%区间'],[[names[k],pc(f['studies'][k]['rolling_metrics']['2']['incremental']['r2_relative_controls']),pc(m['incremental']['r2_relative_controls']),'['+', '.join(pc(v) for v in m['uncertainty']['r2_relative_controls_95_interval'])+']'] for k in keys for m in [br['studies'][k]['rolling_metrics']['2']]])
primary=lambda k:cs[k]['yahoo']['conservative_slip5bp']
tables['CASH']=table(['配对与模型','累计收益','期末资金 元','交易数'],[[names[k]+' '+mn[n],pc(s['marked_path_return']),f"{s['terminal_equity']:,.2f}",s['n_trades']] for k in keys for n,s in primary(k).items()])
tables['CASH_RISK']=table(['配对与模型','最大收盘回撤','日均股票市值占净值'],[[names[k]+' '+mn[n],pc(s['maximum_close_drawdown']),pc(s['average_marked_stock_fraction'],1,False)] for k in keys for n,s in primary(k).items()])
tables['SLIPPAGE']=table(['配对','每边滑点 bp','基准累计','增强累计','差 百分点'],[[names[k],sl,pc(s['controls']['marked_path_return']),pc(s['augmented']['marked_path_return']),f"{(s['augmented']['marked_path_return']-s['controls']['marked_path_return'])*100:+.2f}"] for k in keys for sl in [0,5,10] for s in [cs[k]['yahoo'][f'conservative_slip{sl}bp']]])
tables['FIXED_ACCOUNTS']=table(['配对','相位','基准累计','增强累计','差 百分点','始终买入累计'],[[names[k],p,pc(s['controls']['marked_path_return']),pc(s['augmented']['marked_path_return']),f"{(s['augmented']['marked_path_return']-s['controls']['marked_path_return'])*100:+.2f}",pc(s['always']['marked_path_return'])] for k in keys for p,s in fa[k]['yahoo'].items()])
tables['SLOT_ATTRIBUTION']=table(['配对及相位','槽数','仅基准买','仅增强买','均值差 bp','近似95%区间 bp'],[[names[k]+' '+p,s['slots'],s['groups']['controls_only']['count'],s['groups']['augmented_only']['count'],f"{s['bootstrap']['mean_per_slot']*10000:+.2f}",'['+', '.join(f'{v*10000:+.2f}' for v in s['bootstrap']['percentile95'])+']'] for k in keys for p,s in fs[k]['yahoo'].items()])
tables['TRAINING']=table(['配对','h1训练行','h2训练行','h3训练行'],[[names[k]]+[models[f'{k}/h{h}/controls']['n'] for h in [1,2,3]] for k in keys])
evidence=[['P01','初筛报告.md','商品极端触发及各短窗口'],['P02','预测研究报告.md 与 预测研究数据','滚动预测、损失及逐日结果'],['P03','稳健性检验报告_20261201.md 与 稳健性验证数据','分组、来源、年度与相位'],['P04','交易模拟审计报告_20261201.md 与 交易模拟审计数据','现金、费用、固定槽及归因'],['P05','盘前信息可得性补充审计_20261201.md 与 盘前时点审计数据','历史时刻与渠道证据缺口'],['P06','零预算推进记录_20261201.md 与 零预算前瞻准备','网络失败及成功来源快照'],['P07','前瞻模拟启动报告_20261202.md 与 研究规则.md','新阶段设计与资格'],['P08','前瞻模拟_v1_20261202 内冻结包及验证JSON','模型、参数、测试和演练'],['P09','原始数据 与 逐笔现金账本_20261201.md','行情、代码与可读账本']]
tables['EVIDENCE_INDEX']=table(['编号','主要相对路径','支持内容'],evidence)
source=OUT/'商品价格与相关A股短期收益研究报告.md'
template=OUT/'构建与核验/正文模板.md'
if not template.exists():template.write_text(source.read_text())
text=template.read_text()
for k,v in tables.items():text=text.replace('{{'+k+'}}',v)
text=text.replace('{{FILE_COUNT}}',str(manifest['file_count'])).replace('{{TOTAL_BYTES}}',f"{manifest['total_bytes']:,}")
assert not re.search(r'\{\{[A-Z_]+\}\}',text)
source.write_text(text)
(OUT/'构建与核验/正文事实表.json').write_text(json.dumps(tables,ensure_ascii=False,indent=2))
# Every original source remains byte-for-byte unchanged.
for rec in manifest['files']:
 p=ROOT/rec['path']; assert hashlib.sha256(p.read_bytes()).hexdigest()==rec['sha256'],str(p)
index=['# 项目资料索引与阅读顺序','','整理日期 2026年12月2日 北京时间','','## 阅读顺序','','先阅读研究报告，再按P01至P09回查各阶段底稿。完整原始文件均在资料包的原始项目目录中，目录结构保持不变。','','本索引为156项原文件的冻结清单，排除隐藏文件、Python缓存和本次整理目录；原始市场数据未联网更新。当前可见会话已整理为主题纪要，不是聊天系统逐字导出。','','## 资料包组成','','研究报告DOCX和Markdown为正文，原报告与操作材料汇编保留23份Markdown原文，原始资料清单提供SHA256及字节数，原始项目包含代码、行情、账本、模型、原始响应与失败记录。参考来源保存本次书目信息和页面核对结果。','','## 原始资料分类汇总','']
bydir={}
for rec in manifest['files']:
 group=rec['path'].split('/')[0] if '/' in rec['path'] else '项目根目录'
 bydir.setdefault(group,[]).append(rec)
index.append(table(['目录','文件数','总字节'],[[k,len(v),f"{sum(i['bytes'] for i in v):,}"] for k,v in bydir.items()]))
index+=['','## 完整逐文件清单','']
for group,records in bydir.items():
 index+=['### '+group,'']
 for r in records:index+=[f"**{r['path']}**  \n字节 {r['bytes']:,}  \nSHA256 `{r['sha256']}`",'']
(OUT/'项目资料索引.md').write_text('\n'.join(index))
# Preserve all original Markdown content with explicit source boundaries.
comp=['# 原报告与操作材料汇编','','整理日期 2026年12月2日 北京时间','','本文件按原相对路径汇编23份项目Markdown材料，原文保持其原有结论、链接和阶段时态，不因后续进展重写旧文件。当前状态以12月2日前瞻启动报告及综合研究报告为准。全部机器数据、代码、原始响应和哈希另见资料包。','','以下不是完整聊天逐字导出。逐笔现金账本也是原始模拟记录，不是实盘交易。','']
mds=[r for r in manifest['files'] if r['path'].endswith('.md')]
for i,r in enumerate(mds,1):
 comp+=['',f"# 原材料 {i} {r['path']}",'',f"原文件SHA256 `{r['sha256']}`",'',(ROOT/r['path']).read_text(),'']
(OUT/'原报告与操作材料汇编.md').write_text('\n'.join(comp))
print(json.dumps({'main_chars':len(text),'equations':len(re.findall(r'\$\$\n',text))//2,'original_files':len(manifest['files']),'original_markdown':len(mds),'tables':len(tables)},ensure_ascii=False))
