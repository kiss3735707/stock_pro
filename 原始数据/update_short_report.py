import json
import re
from pathlib import Path

ROOT = Path(__file__).parent
data = json.loads((ROOT/'results.json').read_text())
path = ROOT.parent/'初筛报告.md'
report = path.read_text()
def PCT(x):
    shown = f'{x*100:+.2f}%'
    return '0.00%' if shown in ('-0.00%', '+0.00%') else shown
LABELS = [('赤峰黄金_黄金','赤峰黄金／黄金'),('中国石油_布伦特','中国石油／布伦特')]
TRIGGERS = [('daily_5','单日涨幅>5%'),('consecutive_15','连续上涨累计>15%')]

report = report.replace(
    '- 信号日期后第一个A股交易日为T0，假设按T0开盘价买入，按T0+1、T0+5、T0+20交易日收盘价卖出。下表的“5日后”指T0+5，而非把T0算作第一天。',
    '- 信号日期后第一个A股交易日为T0，统一以T0开盘价为基准，观察T0、T0+1、T0+2、T0+3、T0+5、T0+20收盘时的累计价格收益。T0只是当日价格反应，不代表普通A股当日新买入即可卖出的可实现收益；T0+1起才满足最早次日卖出的时间要求。T0+5中的5指T0之后5个交易日，而非把T0算作第一天。'
)

lines = ['## 短期窗口补充（T0至T0+3）','',
    '本次只补充短期窗口，沿用同一批原始行情、起止日期及商品筛选条件。没有执行后文的单合约核验、新闻归因或新策略检验。',
    '',
    '研究方向是“商品涨幅达到条件→纳入该信号→观察股票之后的收益”，不是先挑股票上涨的日期。股票下跌的样本完整保留；“触发”只表示进入研究样本，不表示商品价格机械触发股票上涨，也不构成因果证明。',
    '',
    '以下所有收益均为：对应日股票复权收盘价÷T0复权开盘价−1。T0+1、+2、+3为累计收益，不是各日单独涨跌幅。股票筛选条件、原始事件数、原有T0+1/+5/+20结果均保持不变。',
    '',
    '### 累计收益均值（所有原始触发，未扣费用）','',
    '|配对|商品条件|事件数|T0|T0+1|T0+2|T0+3|T0+5对照|',
    '|---|---|---:|---:|---:|---:|---:|---:|']
for key,label in LABELS:
    for trigger,title in TRIGGERS:
        s=data['studies'][key]['triggers'][trigger]['raw']
        lines.append('|'+ '|'.join([label,title,str(s['raw_events'])]+[PCT(s[str(h)]['mean']) for h in [0,1,2,3,5]])+'|')
lines += ['',
    '黄金每个条件仅有1次触发，表内数值只是单次历史结果，不能用来估计普遍胜率或预测下一次表现。原油样本存在重叠，也不能把26次触发当成26个独立事件。',
    '',
    '### 中国石油／布伦特：短期分布','',
    '|商品条件|窗口|有效样本数|均值|中位数|上涨次数|上涨比例|最差单次|最好单次|',
    '|---|---|---:|---:|---:|---:|---:|---:|---:|']
oil=data['studies']['中国石油_布伦特']['triggers']
for trigger,title in TRIGGERS:
    for h in [0,1,2,3]:
        s=oil[trigger]['raw'][str(h)]
        wins=sum(e.get(f'return_{h}',float('-inf'))>0 for e in oil[trigger]['events'] if f'return_{h}' in e and not e.get('flat_opening_bar'))
        lines.append('|'+ '|'.join([title,'T0' if h==0 else f'T0+{h}',str(s['n']),PCT(s['mean']),PCT(s['median']),str(wins),f'{s["win_rate"]:.1%}',PCT(s['min']),PCT(s['max'])])+'|')

events=oil['daily_5']['events']
win=[e['return_2'] for e in events if e['return_2']>0]
loss=[e['return_2'] for e in events if e['return_2']<0]
worst=sorted(events,key=lambda e:e['return_2'])[:3]
gap=sum(e['opening_gap'] for e in events)/len(events)
lines += ['',
    f'布伦特单日>5%的信号后，中国石油T0平均开盘跳空{PCT(gap)}，但T0开盘至收盘平均仅{PCT(oil["daily_5"]["raw"]["0"]["mean"])}。这提示开盘前反应和开盘后收益必须分开观察，不能把隔夜跳空当作开盘买入能获得的收益。',
    '',
    f'T0+2虽然{len(win)}/{len(events)}次为正，但均值仍为{PCT(oil["daily_5"]["raw"]["2"]["mean"])}，中位数为{PCT(oil["daily_5"]["raw"]["2"]["median"])}。上涨样本平均{PCT(sum(win)/len(win))}，下跌样本平均{PCT(sum(loss)/len(loss))}，说明上涨次数多不等于平均盈利。最差三次按海外信号日分别为'+ '、'.join(f'{e["signal_date"]}（{PCT(e["return_2"])}）' for e in worst)+'。',
    '',
    '上述窗口和分布均为描述性结果，不是已扣除成本、处理持仓重叠、通过成交核验或通过样本外检验的交易业绩。',
    '',
    '### WTI口径的短期对照','',
    '|配对|商品条件|事件数|T0均值|T0+1均值|T0+2均值|T0+3均值|',
    '|---|---|---:|---:|---:|---:|---:|']
for trigger,title in TRIGGERS:
    s=data['studies']['中国石油_WTI']['triggers'][trigger]['raw']
    lines.append('|'+ '|'.join(['中国石油／WTI',title,str(s['raw_events'])]+[PCT(s[str(h)]['mean']) for h in [0,1,2,3]])+'|')
lines += ['',
    'WTI与布伦特触发集合及结果不同，不能在看完收益后挑表现较好的一种作为唯一结论。主口径仍为事先选定的布伦特。',
    '',
    '复算方式：先在原始数据目录运行analyze.py，再运行update_short_report.py。两者只读已保存的原始行情，不自动更新数据截止日。',
    '']

section='\n'.join(lines)
start='## 短期窗口补充（T0至T0+3）'
end='## 主要结果（非去重事件，未扣费用）'
if start in report:
    report=report[:report.index(start)]+report[report.index(end):]
assert report.count(end)==1
report=report.replace(end,section+'\n'+end,1)

for key,label in LABELS:
    for trigger,title in TRIGGERS:
        heading=f'### {key}：'+('单日>5%' if trigger=='daily_5' else '连涨累计>15%')
        table=['|海外信号日期|连涨起点/当日|商品信号涨幅|T0日期|T0开盘跳空|T0累计|T0+1累计|T0+2累计|T0+3累计|T0+5累计|T0+20累计|',
               '|---|---|---:|---|---:|---:|---:|---:|---:|---:|---:|']
        for e in data['studies'][key]['triggers'][trigger]['events']:
            row=[e['signal_date'],e['episode_start'],PCT(e['commodity_return']),e.get('entry_date','不可用'),PCT(e['opening_gap']) if 'opening_gap' in e else '不可用']
            row += [PCT(e[f'return_{h}']) if f'return_{h}' in e else '不可用' for h in [0,1,2,3,5,20]]
            table.append('|'+'|'.join(row)+'|')
        pattern=re.escape(heading)+r'\n\n\|[^\n]+\n\|[^\n]+\n(?:\|[^\n]+\n)+'
        report,n=re.subn(pattern,heading+'\n\n'+'\n'.join(table)+'\n',report,count=1)
        assert n==1,(key,trigger,n)

path.write_text(report)
print(json.dumps({'report':str(path),'lines':len(report.splitlines()),'short_windows':[0,1,2,3],'scope':'same frozen dataset, no later-stage tests'},ensure_ascii=False))
