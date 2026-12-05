import json
from pathlib import Path

ROOT=Path(__file__).parent.parent
OUT=ROOT/'预测研究数据'
r=json.loads((OUT/'forecast_results.json').read_text())
ds=json.loads((OUT/'forecast_dataset.json').read_text())
pred=json.loads((OUT/'rolling_predictions.json').read_text())
LABEL={'gold_chifeng':'黄金→赤峰黄金','brent_petrochina':'布伦特→中国石油','wti_petrochina':'WTI→中国石油'}
PRIMARY=['gold_chifeng','brent_petrochina']
def pct(v):
    text=f'{100*v:+.2f}%'
    return '0.00%' if text in ['-0.00%','+0.00%'] else text
def rate(v):return f'{100*v:.2f}%'

lines=['# 商品涨跌能否改善A股短期收益预测？','',
    '研究日期：2026-11-30。结论范围：黄金与赤峰黄金、布伦特原油与中国石油两个配对；WTI仅作原油口径对照。',
    '',
    '## 本轮结论','',
    '在本轮固定特征、固定参数及回溯式滚动预测中，加入商品价格变化，没有稳定改善相关股票开盘后1—3个交易日的收益预测。主要窗口T0开盘至T0+2收盘，赤峰黄金的预测均方误差相对基准上升约0.44%，中国石油上升约0.66%。这不是交易收益率，而是预测误差的相对变化。',
    '',
    '商品新增涨跌与股票次日开盘跳空有明显的样本相关性，但与开盘后的收益关系很弱。相关性不是因果证明，且这些历史价格已被看过，不能把本轮称为真正未接触过的样本外验证。',
    '',
    '机械价格路径模拟有部分较高的收益结果，但未完成成交约束核验，而且不叠加持仓会让少数信号差异改变后续整段入场时序；不能仅凭曲线较好认定商品提供稳定预测优势。相关结果完整保留在后文，未按好坏筛选。',
    '',
    '## 事先固定的检验方式','',
    '- 数据：全部具备必要观测的A股交易日，包含商品上涨、下跌及平稳日期。观察范围2021-11-30至2026-11-30；商品只用截至2026-11-27的完整日线。不是只研究原来涨超5%/15%的极端事件。',
    '- 预测目标：T0开盘价至T0+h收盘价的复权累计收益，h=1、2、3；h=2是主要窗口，h=1、3是稳健性对照。T0日内收益只作价格反应诊断。',
    '- 基准模型：股票前1日、前5日收益及前20日波动率，加上沪深300前1日、前5日收益，共5个特征。全部截至T0前一A股交易日收盘。',
    '- 增强模型：在基准模型上增加商品新增累计收益和最新完整商品日线的前5日累计收益，共增加2个特征。中国假期期间多个海外交易日的新增收益合并。',
    '- 算法：收益幅度用固定alpha=10的岭回归；上涨概率用固定C=1的L2逻辑回归。标准化只在每次训练样本内完成。运行环境无scikit-learn，已用NumPy等价目标函数求解，并检查最优性条件。',
    '- 时间安排：先留约504个A股交易日作初始训练，此后每21个A股交易日扩展训练一次。每次只训练退出日已在该预测块开始前收盘的标签，避免未来收益混入。',
    '- 主要滚动评价期间为2023-12-27至2026-11-26；不同窗口最后一个可评分日期略有不同。先前所有历史都已看过，此处是回溯式时间隔离检验，不是前瞻验证。',
    '- 不确定性：20个观测的移动块bootstrap，2000次，固定随机种子。近似95%区间保留短期依赖，但不是对结构变化、数据误差或事后探索的保证，且未作多重比较校正。',
    '',
    '## 数据覆盖','',
    '|配对|范围内A股交易日|特征完整日期|T0+2可用全期样本|T0+2滚动评分样本|',
    '|---|---:|---:|---:|---:|']
for key in PRIMARY+['wti_petrochina']:
    s=r['studies'][key];a=s['coverage']
    lines.append(f'|{LABEL[key]}|{a["calendar_rows"]}|{a["valid_feature_rows"]}|{a["usable_targets"]["2"]}|{s["rolling_metrics"]["2"]["n"]}|')
lines += ['',
    '缺少新增海外观测、停牌/缺失价格、或历史波动率输入不足的日期没有用0补齐。排除原因逐日保存在forecast_dataset.json的audit中；基准模型与增强模型始终使用完全相同的评分日期。',
    '',
    '## 关联发生在什么时候？','',
    '下表为全期有效数据的描述性Pearson相关系数，不是滚动预测准确率，也不是因果效应。不同目标的可用日期略有不同，分母相近但并非完全相同。',
    '',
    '|配对|商品涨跌与开盘跳空|与前收至T0收盘收益|与T0开盘至收盘|与T0开盘至T0+1|与T0开盘至T0+2|与T0开盘至T0+3|',
    '|---|---:|---:|---:|---:|---:|---:|']
for key in PRIMARY+['wti_petrochina']:
    d=r['studies'][key]['descriptive_all_valid_days']
    vals=[d['0']['corr_opening_gap'],d['0']['corr_close_to_close']]+[d[str(h)]['corr_new_commodity'] for h in [0,1,2,3]]
    lines.append('|'+ '|'.join([LABEL[key]]+[f'{x:+.3f}' for x in vals])+'|')
lines += ['',
    '例如黄金与赤峰黄金开盘跳空的相关系数约0.599，但与T0开盘至T0+2收盘收益的相关系数约−0.051；布伦特与中国石油对应约0.516和−0.012。这与“相当一部分关联已体现在开盘价”一致，不能据此推断开盘后必然反转或建立反向交易规则。',
    '',
    '## 主要窗口：T0开盘至T0+2收盘','',
    '误差改善率=1−增强模型预测误差平方和÷基准模型预测误差平方和。正值表示改善，负值表示变差。上涨方向准确率来自独立拟合的逻辑回归，不与收益岭回归混算。',
    '',
    '|配对|评分数|基准方向准确率|加入商品后准确率|收益预测误差改善率|改善率近似95%区间|',
    '|---|---:|---:|---:|---:|---|']
for key in PRIMARY+['wti_petrochina']:
    m=r['studies'][key]['rolling_metrics']['2'];lo,hi=m['uncertainty']['r2_relative_controls_95_interval']
    lines.append('|'+ '|'.join([LABEL[key],str(m['n']),rate(m['controls']['direction_accuracy']),rate(m['augmented']['direction_accuracy']),pct(m['incremental']['r2_relative_controls']),f'[{pct(lo)}, {pct(hi)}]'])+'|')
lines += ['',
    '主要配对的误差改善区间均跨0，没有稳定正向增量的证据。中国石油加入商品后的方向准确率虽略升，但仍低于本评分期一律判断上涨的56.19%；预测上涨概率的Brier和对数损失也没有改善。赤峰黄金主要窗口方向准确率不变。',
    '',
    '### 概率和简单对照','',
    'Brier分数和对数损失越低越好；它们同时考虑预测概率与实际方向，不能只看0.5阈值下的命中率。历史均值/频率对照也只从当时训练期估计，不使用评分期总体上涨比例训练。',
    '',
    '|配对|模型|收益MSE|Brier|对数损失|方向准确率|AUC|',
    '|---|---|---:|---:|---:|---:|---:|']
for key in PRIMARY:
    m=r['studies'][key]['rolling_metrics']['2']
    for kind,label in [('constant','训练期均值/频率'),('controls','股票与大盘基准'),('augmented','基准加商品')]:
        z=m[kind]
        lines.append('|'+ '|'.join([LABEL[key],label,f'{z["mse"]:.7f}',f'{z["brier"]:.6f}',f'{z["log_loss"]:.6f}',rate(z['direction_accuracy']),f'{z["auc"]:.3f}'])+'|')
lines += ['',
    '## T0+1、T0+3及WTI稳健性窗口','',
    '|配对|窗口|评分数|收益预测误差改善率|基准方向准确率|加入商品后准确率|',
    '|---|---|---:|---:|---:|---:|']
for key in PRIMARY+['wti_petrochina']:
    for h in [1,2,3]:
        m=r['studies'][key]['rolling_metrics'][str(h)]
        lines.append('|'+ '|'.join([LABEL[key],f'T0+{h}',str(m['n']),pct(m['incremental']['r2_relative_controls']),rate(m['controls']['direction_accuracy']),rate(m['augmented']['direction_accuracy'])])+'|')
lines += ['',
    '赤峰黄金T0+1误差改善约0.09%，幅度很小，其近似区间同样跨0。不能因其中一个窗口方向命中率增加，就忽略主要窗口及其他误差指标。WTI替代布伦特后也没有形成一致改善。',
    '',
    '## 主要窗口按年分解','',
    '|配对|年份|评分数|收益预测误差改善率|',
    '|---|---|---:|---:|']
for key in PRIMARY:
    for year,m in r['studies'][key]['yearly_rolling_metrics']['2'].items():
        lines.append(f'|{LABEL[key]}|{year}|{m["n"]}|{pct(m["incremental"]["r2_relative_controls"])}|')
lines += ['',
    '2023年每个配对仅3个评分日期，不作年度结论。赤峰黄金在2024、2025、2026年主要窗口均未改善；中国石油2025年略有改善，其余两个完整覆盖阶段变差，未体现跨阶段一致性。',
    '',
    '## 商品涨跌分组（描述性，不用于选规则）','',
    '以下只看滚动评分期间的T0+2实际收益。区间事先固定，包含上涨、下跌和平稳。分组结果仍有窗口重叠，不能直接解释为可交易策略。',
    '',
    '|配对|商品新增累计收益区间|样本数|T0+2平均收益|中位数|上涨比例|',
    '|---|---|---:|---:|---:|---:|']
for key in PRIMARY:
    for b in r['studies'][key]['commodity_return_bins_primary_h2']['rolling_prediction_period']:
        lines.append('|'+ '|'.join([LABEL[key],b['bin'],str(b['n']),pct(b['mean']),pct(b['median']),rate(b['positive_rate'])])+'|')
lines += ['',
    '## 机械价格路径演示：保留结果但不视为实盘业绩','',
    '固定规则：预测收益>0.2%才入场；只做多、全仓或现金、不叠加持仓；目标T0+2收盘退出；退出日无有效收盘则延期至首个有效收盘。三种总成本假设下入场信号不变。成本在退出时扣除。成本数字是情景假设，不是对任何券商费率的声明。',
    '',
    '未逐笔核查集合竞价、涨跌停、实际成交、整手交易及最低佣金；标记回撤只使用日收盘，不是盘中最大回撤。下面的累计收益只是按这些规则在历史调整价格上计算的路径，不能作为可实现收益或商品预测能力已成立的证据。',
    '',
    '|配对|模型|假设往返总成本|完成交易数|累计价格路径收益|按日收盘标记最大回撤|延期退出次数|',
    '|---|---|---:|---:|---:|---:|---:|']
for key in PRIMARY:
    for model,title in [('controls','股票与大盘基准'),('augmented','基准加商品')]:
        for cost in ['0.001','0.002','0.003']:
            s=r['studies'][key]['mechanical_price_path_illustrations'][model][cost]
            lines.append('|'+ '|'.join([LABEL[key],title,rate(float(cost)),str(s['n_trades']),pct(s['cumulative_price_path_return']),pct(s['maximum_marked_close_drawdown']),str(s['delayed_exit_count'])])+'|')
lines += ['',
    '### 为什么价格路径改善与预测误差变差可以同时发生？','',
    '预测误差评价所有评分日期；价格路径只交易被选中的少数日期，并且每次持有期间不接收新仓，少量信号变化会改变之后的入场时序。下面是结果后新增的解释性诊断，未改变模型或规则。',
    '',
    '|配对|基准日信号数|增强日信号数|两者共同日信号数|两条模拟路径共同入场日期数|',
    '|---|---:|---:|---:|---:|']
for key in PRIMARY:
    rows=[p for p in pred[key] if p['horizon']==2 and p['actual'] is not None]
    a={p['date'] for p in rows if p['return_controls']>.002}
    b={p['date'] for p in rows if p['return_augmented']>.002}
    sims=r['studies'][key]['mechanical_price_path_illustrations']
    ta={x['entry_date'] for x in sims['controls']['0.002']['trades']}
    tb={x['entry_date'] for x in sims['augmented']['0.002']['trades']}
    lines.append(f'|{LABEL[key]}|{len(a)}|{len(b)}|{len(a&b)}|{len(ta&tb)}|')
lines += ['',
    '模拟收益较高是需要另行审计的候选结果，不应隐去；但整体误差、概率损失、年度表现及成交约束尚未支持稳定优势。尚未对交易规则进行多种参数挑选，也未把任何一条曲线升级为买入建议。',
    '',
    '## 仍然存在的限制','',
    '- 本轮只检验2个商品特征、两类固定线性模型和2只股票。未验证所有非线性关系、全部黄金/石油股票或整个A股。',
    '- 公开连续期货可能存在换月、合约或数据商口径差异，尚未用交易所单合约历史结算价全部复核。',
    '- 股票采用当前下载的股息/拆股调整价格；全部涨跌幅与目标计算均使用同一口径。指数为不含股息的沪深300价格指数。',
    '- 没有新闻类型、公司业务结构、汇率和盘中价格，因此本轮不能回答“哪种新闻最有效”或“开盘后某分钟是否有机会”。',
    '- 日期排除和目标缺失会影响可评分范围；全部记录保留，没有用0代替缺失。',
    '- Bootstrap区间为依赖假设下的近似区间，不校正本次多个窗口与配对检验，也不消除已经观察过这些历史数据的问题。',
    '',
    '## 接下来最有价值的验证','',
    '优先完成连续期货/单合约数据核验与机械路径成交审计。若仍继续研究价格信号，应冻结当前定义并记录新增日期的前瞻预测。新闻事件类型、公司业务差异及盘中时点应另列新假设，避免把没有出现的优势通过反复调参“找出来”。本轮没有自动创建定时监控，也没有执行实盘交易。',
    '',
    '## 数据、方法与复现','',
    '- 原始行情：原始数据目录中的Yahoo Finance chart响应（GC=F、BZ=F、CL=F、600988.SS、601857.SS）及腾讯沪深300日线。原始文件SHA-256保存在forecast_dataset.json的methodology.source_sha256。',
    '- 固定方案：预测研究方案.md，先于本轮结果写入。',
    '- 依次运行原始数据目录中的build_forecast_dataset.py、run_forecast_study.py、validate_forecast_study.py、write_forecast_report.py；不会自动联网刷新行情。',
    '- 完整结果：预测研究数据/forecast_results.json；逐日预测：rolling_predictions.json；逐日特征与排除原因：forecast_dataset.json；核验结果：validation.json。',
    '- 岭回归/L2逻辑回归方法参考：https://scikit-learn.org/stable/modules/linear_model.html',
    '- 时间序列训练/测试隔离原则参考：https://scikit-learn.org/stable/modules/generated/sklearn.model_selection.TimeSeriesSplit.html',
    '- A股交易时点限制参考：https://www.sse.com.cn/lawandrules/sselawsrules/stocks/mainipo/c/c_20230217_5716871.shtml',
    '',
    '结论：当前应把“商品涨跌”视为解释开盘反应和构建后续假设的输入，尚不能把它单独当作可靠的开盘后短线收益预测器。']
path=ROOT/'预测研究报告.md'
path.write_text('\n'.join(lines)+'\n')
print(json.dumps({'report':str(path),'lines':len(lines)},ensure_ascii=False))
