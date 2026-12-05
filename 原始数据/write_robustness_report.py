import json
from pathlib import Path

ROOT = Path(__file__).parent.parent
OUT = ROOT/'稳健性验证数据'
old = json.loads((ROOT/'预测研究数据/forecast_results.json').read_text())
new = json.loads((OUT/'binned_results.json').read_text())
audit = json.loads((OUT/'second_source_audit.json').read_text())
alt = json.loads((OUT/'equity_source_sensitivity.json').read_text())
validation = json.loads((OUT/'robustness_validation.json').read_text())
assert validation['all_passed']
LABELS = {'gold_chifeng': '黄金→赤峰黄金600988', 'brent_petrochina': '布伦特→中国石油601857', 'wti_petrochina': 'WTI→中国石油（对照）'}

def pct(x):
    return f'{x*100:+.2f}%'

def interval(v):
    return '['+', '.join(pct(x) for x in v)+']'

def link(label, relative):
    return f'[{label}](<{ROOT/relative}>)'

lines = [
    '# 商品价格能否预测相关A股开盘后1—3日收益？稳健性补充检验',
    '',
    '研究日期：2026-12-01（北京时间）。本报告承接第一轮，保留原始结果与数据，不把新增方法称为从未看过历史的样本外发现。',
    '',
    '## 当前结论',
    '',
    '**在这两只股票、这些价格特征与固定规则下，目前仍未获得“商品价格变化能提供稳定额外预测信息”的证据。** 黄金的新增简单分组模型没有改善；原油分组模型在+2、+3窗口有小幅改善，但年度与非重叠日期组之间不一致，近似区间仍跨0。替换股票价格来源后，判断没有改变。',
    '',
    '这不证明商品对股票没有影响，也不证明所有事件、股票、模型均无法产生优势。结论只覆盖本轮明确检验过的输入、时间点、股票与方法；连续期货和复权数据仍有未完成的核验。',
    '',
    '## 我们到底预测什么',
    '',
    '- T0是获得完整海外商品日线后首个A股交易日；目标收益=股票T0+h收盘复权价÷T0开盘复权价−1，h取1、2、3，+2为主检验。若周一为T0且没有休市，+1是周二收盘、+2是周三、+3是周四。T0日内只作诊断。',
    '- “额外”表示在股票前1日/5日收益、20日波动率和沪深300前1日/5日收益之外，增加商品信号能否改善同日期预测。不是单纯检查两条价格曲线是否同涨同跌。',
    '- 商品数据冻结到2026-11-27，股票到2026-11-30；原主检验的滚动评分日期为2023-12-27至2026-11-26。训练先积累约504个A股交易日，此后每21日扩展重估。所有训练目标必须在预测块开始前结束。',
    '- 原线性模型加入商品新增收益、近5个商品交易日收益。新分组模型仅把商品新增收益按小于−2%、[−2%,−0.5%)、[−0.5%,+0.5%)、[+0.5%,+2%)、大于等于+2%分五档。',
    '- 各档修正=训练期该档基准模型残差之和÷（该档样本数+50），收益与上涨概率分别估计；只用当时已经结束的训练观察。没有用测试期分组收益来生成测试期信号。空档修正为0，概率截断至[0.000001,0.999999]。',
    '- “商品新增收益”是新增完整海外日线的复合涨跌，中国长假期间合并多条日线。日线不能精确分离前一A股15:00至次日09:30的纯隔夜收益，部分日内信息在前一A股收盘前已出现。这是输入精度的限制，不是使用未来信息。',
    '',
    '## 主要窗口：T0开盘至T0+2收盘',
    '',
    '预测误差改善率=1−增强模型MSE÷股票/大盘基准MSE。正值为改善，负值为变差；它不是股票收益率或策略收益。下面两个方法在完全相同的原评分日期比较。',
    '',
    '|配对|评分数|原线性模型改善率|新增分组模型改善率|分组改善率近似95%区间|',
    '|---|---:|---:|---:|---|',
]
for pair, s in new['studies'].items():
    b = old['studies'][pair]['rolling_metrics']['2']
    a = s['rolling_metrics']['2']
    lines.append(f"|{LABELS[pair]}|{a['n']}|{pct(b['incremental']['r2_relative_controls'])}|{pct(a['incremental']['r2_relative_controls'])}|{interval(a['uncertainty']['r2_relative_controls_95_interval'])}|")
lines += [
    '',
    '例如布伦特分组模型的+0.30%表示预测平方误差相对基准减少约千分之三，不表示买入中国石油赚0.30%。区间包含负值与正值，样本仍不足以排除没有增益的情况。区间采用20观测移动块bootstrap、2000次重采样，未作多重比较校正。',
    '',
    '### 1日、2日、3日是否一致',
    '',
    '|配对|方法|T0+1改善率|T0+2改善率|T0+3改善率|',
    '|---|---|---:|---:|---:|',
]
for pair, s in new['studies'].items():
    for label, source in [('原线性', old['studies'][pair]), ('新增分组', s)]:
        v = [pct(source['rolling_metrics'][str(h)]['incremental']['r2_relative_controls']) for h in [1, 2, 3]]
        lines.append('|'+ '|'.join([LABELS[pair], label]+v)+'|')
lines += [
    '',
    '新分组模型的9个配对/窗口误差改善区间均跨0。没有根据其中表现较好的窗口重新选择主要目标。',
    '',
    '### 分年度稳定性',
    '',
    '|配对|方法|2024改善率|2025改善率|2026改善率|',
    '|---|---|---:|---:|---:|',
]
for pair, s in new['studies'].items():
    for label, values in [('原线性', old['studies'][pair]['yearly_rolling_metrics']['2']), ('新增分组', s['yearly_metrics']['2'])]:
        v = [pct(values[y]['incremental']['r2_relative_controls']) for y in ['2024', '2025', '2026']]
        lines.append('|'+ '|'.join([LABELS[pair], label]+v)+'|')
lines += [
    '',
    '2023只有3个评分日期，不作为年度稳定性依据。原油分组2025年变差、2026年改善；这使得总体的小幅正值仍不足以作为稳定规则。',
    '',
    '### 上涨概率有没有改善',
    '',
    '|配对|基准方向准确率|分组后方向准确率|Brier改善|对数损失改善|',
    '|---|---:|---:|---:|---:|',
]
for pair, s in new['studies'].items():
    v = s['rolling_metrics']['2']
    lines.append(f"|{LABELS[pair]}|{v['controls']['direction_accuracy']:.2%}|{v['augmented']['direction_accuracy']:.2%}|{v['incremental']['brier_improvement']:+.6f}|{v['incremental']['log_loss_improvement']:+.6f}|")
lines += [
    '',
    '最后两列正值才是改善。黄金和布伦特分组模型概率损失变差；WTI小幅变好，但对应区间也跨0。中国石油本评分期始终判断上涨的准确率为56.19%，高于这里的模型方向准确率；该事后总体频率仅作直观对照，未拿来训练预测。',
    '',
    '### 避免同一段涨跌被重复计数',
    '',
    '相邻日期入场的+2持有期会重叠。另按A股交易日序号除以3的余数分三组，每组只比较相互不重叠的持有期，三组全部保留。',
    '',
    '|配对|方法|日期组0改善率|日期组1改善率|日期组2改善率|',
    '|---|---|---:|---:|---:|',
]
for pair, s in new['studies'].items():
    for model, label in [('original_linear', '原线性'), ('new_bins', '新增分组')]:
        v = [pct(s['nonoverlap_primary_h2'][model][str(i)]['incremental']['r2_relative_controls']) for i in range(3)]
        lines.append('|'+ '|'.join([LABELS[pair], label]+v)+'|')
lines += [
    '',
    '原油分组模型在不同入场日期组表现有正有负，没有跨三组一致的优势。这是固定日期相位敏感性检查，不能从中选择最优组来报告策略收益；不重叠也不能保证各次收益完全独立。',
    '',
    '## 第二来源行情核对与敏感性',
    '',
    '腾讯与Yahoo为不同公开行情分发渠道，未证明其上游完全独立。本轮比较的是未复权原始股票开盘/收盘价，不能代替分红复权因子的独立核验。',
    '',
    '|股票|共同有效交易日|收盘价最大差额（元）|开盘/收盘差额超过0.005元的日期数|',
    '|---|---:|---:|---:|',
]
for symbol, s in audit['stock_raw_price_checks'].items():
    lines.append(f"|{symbol}|{s['common_dates']}|{s['max_close_absolute_yuan_difference']:.8f}|{s['open_or_close_over_half_cent_count']}|")
lines += [
    '',
    '收盘价基本一致，但两只股票的2021-12-20、2025-05-23开盘价有分歧。2024-07-05，Yahoo成交量为0且OHLC为同值，腾讯有正常交易记录；原研究把该日视为缺失，其后波动率等输入也受影响。两源核对能发现差异，尚不足以决定所有分歧的正确值。',
    '',
    '因此保留原数据结果，并统一改用腾讯原始OHLC、仍沿用冻结的Yahoo逐日复权因子，重建股票滞后特征和+2收益。模型、阈值及参数全部固定。在与原研究相同的评分日期比较如下：',
    '',
    '|配对|原线性（原股票源）|原线性（腾讯股票源）|分组（原股票源）|分组（腾讯股票源）|',
    '|---|---:|---:|---:|---:|',
]
for pair, s in new['studies'].items():
    original_linear = old['studies'][pair]['rolling_metrics']['2']['incremental']['r2_relative_controls']
    original_bins = s['rolling_metrics']['2']['incremental']['r2_relative_controls']
    source = alt['studies'][pair]['metrics']
    lines.append('|'+ '|'.join([LABELS[pair], pct(original_linear), pct(source['linear']['original_scoring_dates']['incremental']['r2_relative_controls']), pct(original_bins), pct(source['bins']['original_scoring_dates']['incremental']['r2_relative_controls'])])+'|')
lines += [
    '',
    '替代股票源后的主要区间仍全部跨0。在恢复缺失数据后的全部有效评分日期，黄金659条、中国石油684条；分组改善率分别约−0.32%、+0.09%（布伦特）、+0.12%（WTI），仍未出现稳定证据。此处股票源变更包括恢复缺失日期和训练样本，不只是替换两天开盘价。',
    '',
    '### 原油现货方向对照',
    '',
    '|EIA现货与原期货口径|匹配相同起止日期的收益区间数|收益相关系数|涨跌符号一致率|',
    '|---|---:|---:|---:|',
]
for name, s in audit['oil_spot_direction_checks'].items():
    lines.append(f"|{name.upper()}|{s['same_preceding_and_current_date_intervals']}|{s['return_correlation']:.3f}|{s['strict_sign_agreement_rate']:.2%}|")
lines += [
    '',
    'EIA文件发布日为2026-11-25，可比日线到2026-11-24。这里只保留两序列的前一个有效日期与当前日期都相同的收益区间。布伦特与WTI最大单区间收益差分别约18.08和16.38个百分点；现货、期货、交易时点和合约切换均可能产生差异，不能把这个方向对照称为通过连续期货验证。也未因分歧大而选择性删掉日期。',
    '',
    '原BZ=F的Yahoo元数据是NYMEX Brent Crude Oil Last Day Financial Futures口径；不把它写成ICE布伦特单合约。GC=F、BZ=F和CL=F的全期换月规则与交易所单合约结算价仍未完成独立核对。EIA历史现货没有重建当时的发布时间和修订版本，因此没有放进预测特征。',
    '',
    '## 如何理解经济意义',
    '',
    '上一轮全期有效样本中，黄金与赤峰黄金开盘跳空相关约0.599、布伦特与中国石油约0.516；与开盘至+2收益对应约−0.051、−0.012。这些是描述性相关系数，支持“许多价格关联已体现在开盘”这一解释，但不能证明因果或推出开盘后必然反转。',
    '',
    '上一轮部分机械价格路径模拟收益较高，完整保留在原报告中。本轮没有重新挑交易规则；预测误差改善不足，也不能独自证明某个门槛下的交易选择一定没有经济价值。原模拟尚缺成交限制、复权、成本与入场时序独立审计，不能升级为已验证盈利策略。',
    '',
    '目前不宜仅凭“昨夜黄金/原油上涨”就把次日开盘买入设为已验证规则。更适合保留为待检验信号；若继续，应先核对期货单合约和可获得时间，再冻结规则记录新增日期，或者另立新闻事件、公司暴露度与盘中时点的假设。不能把这次结果外推到整个黄金/石油板块。',
    '',
    '## 复现、核验与文件',
    '',
    f"新增分组检验共核验{validation['folds_checked']}个训练块、{validation['row_predictions_checked']}条预测、{validation['independent_training_residual_values_checked']:,}个训练残差数值；独立复算{validation['independent_score_groups_checked']}组评分，校验{validation['second_source_hashes_checked']}份第二来源文件哈希和{validation['alternative_source_score_groups_checked']}组替代行情评分。新基准预测与第一轮逐日一致。数值与时间隔离核验通过，不代表数据源准确或未来有效。",
    '',
    '- '+link('第一轮报告（含原交易路径结果）', '预测研究报告.md'),
    '- '+link('第二轮初始方案快照', '稳健性检验方案_20261201_初始快照.md')+'；'+link('含来源敏感性补充的方案', '稳健性检验方案_20261201.md'),
    '- '+link('分组模型完整结果', '稳健性验证数据/binned_results.json')+'；'+link('逐日分组预测', '稳健性验证数据/binned_predictions.json'),
    '- '+link('第二来源核对结果', '稳健性验证数据/second_source_audit.json')+'；'+link('替代股票行情结果', '稳健性验证数据/equity_source_sensitivity.json'),
    '- '+link('本轮核验结果', '稳健性验证数据/robustness_validation.json'),
    '',
    '离线复现脚本按run_robustness_study.py、audit_second_sources.py、run_equity_source_sensitivity.py、validate_robustness_study.py、write_robustness_report.py的顺序运行；均位于原始数据目录，读取已保存来源。download_second_sources.py会联网刷新第二来源，应另行保留新版本，避免覆盖本次来源。',
    '',
    '方法与来源：',
    '',
    '- [时间序列训练/测试隔离说明（scikit-learn官方）](https://scikit-learn.org/stable/modules/generated/sklearn.model_selection.TimeSeriesSplit.html)',
    '- [EIA布伦特现货日线](https://www.eia.gov/dnav/pet/hist/RBRTEd.htm)',
    '- [EIA WTI现货日线](https://www.eia.gov/dnav/pet/hist/RWTCd.htm)',
    '- [CME NYMEX Brent Last Day Financial产品说明](https://www.cmegroup.com/markets/energy/crude-oil/brent-crude-oil-last-day.html)',
    '- [CME结算价说明及历史数据入口](https://www.cmegroup.com/market-data/settlements.html)',
    '',
    '文件：稳健性检验报告_20261201.md。As of 2026-12-01。',
]
(ROOT/'稳健性检验报告_20261201.md').write_text('\n'.join(lines)+'\n')
print(str(ROOT/'稳健性检验报告_20261201.md'))
