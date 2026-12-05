"""Render readable audit outputs from the frozen JSON results."""
import json
from pathlib import Path
from audit_trade_inputs import ROOT, OUT, dump

def load(name): return json.loads((OUT/name).read_text())
NAMES={'gold_chifeng':'黄金→赤峰黄金','brent_petrochina':'布伦特→中国石油','wti_petrochina':'WTI→中国石油（对照）'}
MODEL={'controls':'基准','augmented':'商品增强'}
def pct(x): return f'{x*100:+.2f}%'
def pp(x): return f'{x*100:+.2f}'
def bp(x): return f'{x*10000:+.2f}'
def money(x): return f'{x:,.2f}'
def table(headers, rows):
    return '\n'.join(['| '+' | '.join(headers)+' |','| '+' | '.join(['---']*len(headers))+' |']+['| '+' | '.join(map(str,r))+' |' for r in rows])

def main():
    S,F,U,L,H,T=[load(f) for f in ['cash_sensitivity_summary.json','fixed_schedule_accounts.json','fixed_schedule_selection.json','cash_ledgers.json','horizon_sensitivity.json','top5_exclusion_counterfactual.json']]
    first=load('stage1_summary.json');v=load('independent_validation.json')
    report=['# 商品信号交易模拟审计报告',
      '审计日期：2026-12-01（北京时间）。金额单位：人民币。以下均为回溯、条件模拟，不是实际交易业绩。',
      '## 1. 可以确认到哪一步',
      '**原模拟的逐笔算术与保存日期顺序能复现；加入股数、费用与现金约束后，原路径中的增强收益仍较高。但尚不能确认商品信号带来稳定、可实现的额外利润。** 固定入场日期后，原油对照出现负增益；黄金的同额资本收益差区间在三个起点均覆盖0。',
      '有利证据也保留：布伦特的一组固定日期对照均值区间为正，原路径年度收益三年均优于基准。这属于值得追查的局部线索；该组仅10个信号分歧槽，另外两组日期并未重复这一结果，且没有多重比较校正和前瞻样本。',
      '## 2. 本轮固定了什么',
      '- 原数据覆盖2021-11-30至2026-11-30；商品完整日线至2026-11-27。滚动预测从2023-12-27起；前约504个A股交易日用于初始训练，所以这不是完整五年的样本外交易检验。末尾未结束的持有窗口不开新仓。',
      '- 主窗口为T0开盘买入、T0+2收盘卖出，即覆盖T0、T0+1、T0+2三个交易日。T0+1、T0+3只作原有同口径辅助检验；没有把T0当天卖出纳入可交易路径。',
      '- 基准用原来的股票/大盘滞后收益与波动等5个特征；增强再加入最近商品收益与商品5日收益。原模型、历史预测和预测收益严格大于0.2%的门槛全部冻结。这不是“黄金/原油单日涨5%就买入”的新策略。',
      '- 赤峰黄金代码600988，中国石油代码601857。GC=F对应黄金；BZ=F是NYMEX布伦特财务结算相关连续代码，不能等同ICE某个到期合约的逐日结算记录；CL=F仅作WTI对照。',
      '- 基准和增强使用相同的初始资金10万元研究假设，彼此独立记账；这不是用户资产信息。无杠杆，现金不计息，不叠加持仓，不将下午卖出款回用于同日上午买入。',
      '## 3. 原逐笔与输入审计',
      f'共复现{first["total_ledger_rows"]:,}条原交易记录及原三档成本曲线，保存的训练标签结束日、股票输入日、商品日期均在入场日前，持有期和不重叠检查通过。该数量包含模型间相同交易及布伦特/WTI对同一中国石油行情的重复观察，不能当作1,142个独立事件。',
      'Yahoo复权收益与未复权价格加税前现金分红的逐笔差异最大约0.063个百分点；本轮改为未复权价格记股数、现金分红单列，不重复计算复权与红利。日历顺序通过不代表历史价格当时已经发布，保存日期字段本身也不证明历史模型实际部署过。',
      '行情差异保留：2024-07-05两只股票Yahoo为无量/陈旧日线、腾讯有正常交易；2025-05-23赤峰黄金开盘27.32与27.10存在分歧。另有2021-12-20开盘差异，处于训练阶段；本轮仍冻结原预测，没有借替代行情重训信号。两源均非交易所逐笔成交审计底稿。',
      '另对全段未复权收盘价/复权收盘价比值核对：以相邻调整因子相对变化绝对值大于0.001%为记录门槛，赤峰黄金3次、中国石油10次，均匹配供应商保存的除息日期；供应商未记录拆股事件。未见该档案内无法解释的显著调整因子跳变，但这不是交易所公司行动完整性认证，详见adjustment_factor_audit.json。',
      '## 4. 现金重算规则与主结果',
      '主情景：Yahoo原始价格、每边5基点滑点、保守涨跌停筛查、100股整手。盘前按当日正常涨停参考价预算数量并预留费用，实际按开盘价记账，余款留现金；数量不使用事后开盘价决定。“按开盘价事后满仓取整”另存为有后见信息的比较情景。',
      '佣金假设每边万分之三、最低5元，假设包含券商代收的经手/监管项目；过户费和卖出印花税另列。样本交易期采用过户费0.01‰双向、印花税0.5‰卖方；短持跨除息按20%股息税预留。佣金及滑点不是已测得的真实券商或成交报价。依据见第11节。',
      '所有日线有价格/成交量才允许成交；保守情景将涨停开盘买单、跌停收盘卖单视作未成交，卖不出则顺延。正常主板10%仅作筛查，历史特殊状态/官方逐日涨跌停价未完全核实；不能据日线确定竞价排队可成交。']
    rows=[]
    for pair in NAMES:
        for m,r in S[pair]['yahoo']['conservative_slip5bp'].items():
            original=first['summary'][pair][m]['reproduced_original_path_return']
            rows.append([NAMES[pair],MODEL[m],pct(original),pct(r['marked_path_return']),money(r['terminal_equity']),r['n_trades'],pct(r['maximum_close_drawdown']),f'{r["average_marked_stock_fraction"]*100:.1f}%'])
    report += [table(['对象','模型','原简化曲线累计','现金主情景累计','期末资金','交易数','最大收盘回撤','日均收盘股票市值/净值'],rows),
      '这些是约三年累计收益，不是年化收益；回撤只用每日收盘净值，未涵盖日内最坏浮亏。原曲线与现金结果间差异同时涉及数量预算、闲置现金、费用、分红及延期造成的路径变化，不能全部归因于交易成本。',
      '同等盘前预算、首次预测日起持有至截止日、分红留现金且不再投资的描述性买入持有对照：赤峰黄金'+pct(L['gold_chifeng']['yahoo']['buy_hold']['marked_path_return'])+'，中国石油'+pct(L['brent_petrochina']['yahoo']['buy_hold']['marked_path_return'])+'。持有超过一年按免股息税情景，资金暴露与短期策略不同，不能直接解释为风险调整后的超额收益。',
      '### 成本与来源敏感性']
    rows=[]
    for pair in NAMES:
        for slip in [0,5,10]:
            r=S[pair]['yahoo'][f'conservative_slip{slip}bp']
            rows.append([NAMES[pair],f'{slip}基点',pct(r['controls']['marked_path_return']),pct(r['augmented']['marked_path_return']),pp(r['augmented']['marked_path_return']-r['controls']['marked_path_return'])])
    report += [table(['对象','每边滑点假设','基准累计','增强累计','增强－基准（百分点）'],rows)]
    rows=[]
    for pair in NAMES:
        r=S[pair]['tencent']['conservative_slip5bp']
        rows.append([NAMES[pair],pct(r['controls']['marked_path_return']),pct(r['augmented']['marked_path_return'])])
    report += [table(['腾讯执行价敏感性（冻结原预测）','基准累计','增强累计'],rows),
      '两行情源只差少数日，也可能通过延期/不同入场价改变后续路径。日线成交情景和保守情景均已保存；后者不是收益下界，延迟卖出或错开日期有时反而提高收益。完整费用分项、延期标记及对照在cash_sensitivity_summary.json与cash_ledgers.json。',
      '## 5. 固定同一批入场日期，结果还在吗',
      '每三个A股交易日固定一个候选槽，把三个起始相位全部报告。0/1/2相位首个有预测的候选日依次为2023-12-29、2023-12-27、2023-12-28。每槽两模型分别买入或留现金，另列每槽始终买入；若前仓延期未卖出，下槽不能强行叠仓。']
    rows=[]
    for pair in NAMES:
        for ph,r in F[pair]['yahoo'].items():
            rows.append([NAMES[pair],ph,pct(r['controls']['marked_path_return']),pct(r['augmented']['marked_path_return']),pp(r['augmented']['marked_path_return']-r['controls']['marked_path_return']),pct(r['always']['marked_path_return'])])
    report += [table(['对象','相位','基准累计','增强累计','差（百分点）','固定槽始终买入'],rows),
      '**布伦特三个相位的账户增益分别为+63.13、+8.80、−13.45个百分点。黄金三个相位虽然都为正，但幅度为+9.76、+85.31、+24.12个百分点，起点影响很大。** 两模型原不重叠路径中，黄金仅82个入场日相同；布伦特仅116个相同。小信号差异会错开后续大量入场日，所以原曲线差距不是商品贡献的纯度量。',
      '## 6. 同额资本的商品增量归因',
      '每个固定槽单独放入10万元，按同样股数/费用规则计算机会净收益；无信号为现金收益0。每槽增量=(增强是否买入−基准是否买入)×该槽机会净收益。共同买入和共同不买的增量严格为0。这是信号选择诊断，不能把槽收益相加当作真实账户复利。延期退出的独立机会另行标记，真实账户是否可复用资金以前节为准。',
      '每相位连续5槽循环块重采样2,000次，种子20261201，报告均值差的95%经验区间；没有跨相位拼独立样本，也没有校正这轮及以往已看过的多组结果。1基点=0.01个百分点。']
    rows=[]
    for pair in NAMES:
        for ph,r in U[pair]['yahoo'].items():
            b=r['bootstrap'];g=r['groups']
            rows.append([NAMES[pair],ph,r['slots'],g['controls_only']['count'],g['augmented_only']['count'],bp(b['mean_per_slot']),'['+', '.join(bp(x) for x in b['percentile95'])+']'])
    report += [table(['对象','相位','槽数','仅基准买','仅增强买','每槽均值差（基点）','95%回溯区间（基点）'],rows),
      '黄金三组、布伦特两组区间跨0。布伦特相位0的区间全正，但221槽中只有10槽产生信号差异，且前三个正贡献槽为2024-09-27（增强独有买入）、2026-03-09和2026-03-04（基准独有买入而发生亏损）；前者10.05%、后两者分别约10.05%、9.78%的同额资本贡献，约占该相位净增量的84.5%。不能将少数成功避跌归因为已经证实的事件因果关系。WTI不是独立复制样本，它复用了中国石油及不少相同机会。',
      '黄金相位0的真实账户累计差为正、同额机会平均差略负，并不矛盾：真实账户随资金路径改变后续每笔规模，机会诊断固定每笔资本，回答的是不同问题。',
      '### 与同年度、同交易数随机挑日对照',
      '各年份内保持模型选中槽数不变，随机挑槽2,000次。下表为随机机会收益和不低于模型的比例，比例越小仅表示在这批已看过的数据里模型好于随机；不是已校正的显著性检验，更不能证明新增商品特征有用。']
    rows=[]
    for pair in NAMES:
        for ph,r in U[pair]['yahoo'].items():
            rows.append([NAMES[pair],ph,f'{r["random_same_count"]["controls"]["fraction_random_ge_observed"]*100:.2f}%',f'{r["random_same_count"]["augmented"]["fraction_random_ge_observed"]*100:.2f}%'])
    report += [table(['对象','相位','随机不低于基准','随机不低于增强'],rows),
      '黄金部分相位的两套模型都好于随机，但商品增强对基准的配对区间仍跨0。原油增强在三个起点并未稳定好于同年度等次数随机选择。',
      '## 7. 年份与大盈利交易依赖',
      '以下为原不重叠路径的现金主情景年度账户收益。2023仅最后数个交易日；2026仅至11月30日，均不是完整年度。']
    rows=[]
    for pair in NAMES:
        for m,r in S[pair]['yahoo']['conservative_slip5bp'].items():
            rows.append([NAMES[pair],MODEL[m]]+[pct(r['yearly'][y]['return']) for y in ['2023','2024','2025','2026']])
    report += [table(['对象','模型','2023尾段','2024','2025','2026至11月末'],rows),
      '黄金增强在2025年跑输基准；布伦特原路径三年均较好，但固定槽的同额增量在相位1的2024/2025年、相位2的2025/2026年为负。不能拿原路径的年度正差代替固定日期检验。',
      '对集中度，先识别各路径按金额计最大的5笔正收益，删除这些原入场日，固定其余原入场日，重新计算股数、现金与费用；不新增交易。这个反事实会故意删除最好的交易，只用于敏感性诊断，不是公平的未来收益预测。']
    rows=[]
    for pair in NAMES:
        for m,r in S[pair]['yahoo']['conservative_slip5bp'].items():
            cf=T[pair]['yahoo'][m]['recalculated_account']
            rows.append([NAMES[pair],MODEL[m],pct(r['marked_path_return']),f'{r["top5_positive_pnl_divided_by_total_pnl"]*100:.1f}%',pct(cf['marked_path_return'])])
    report += [table(['对象','模型','原主情景累计','原前5笔金额/全部净利润','删除后重算累计'],rows),
      '比例可超过100%，表示其余交易合计亏损。该比例用原资金规模计算；删除后累计收益是重新自融资的反事实，不能拿原净利润直接减5笔金额冒充反事实账户收益。',
      '## 8. T0+1与T0+3辅助检查',
      '同一预测/费用/数量规则，报告每个窗口所有固定相位的账户累计差；不据结果挑选新的主窗口。']
    rows=[]
    for pair in NAMES:
        for h,r in H[pair]['yahoo'].items():
            diffs=[pp(x['augmented']['marked_path_return']-x['controls']['marked_path_return']) for x in r['all_fixed_phases'].values()]
            rows.append([NAMES[pair],'T0+'+h,' / '.join(diffs)])
    report += [table(['对象','退出日','各相位增强－基准（累计百分点）'],rows),
      '黄金在短窗口也出现起点正负反转；原油T0+1两起点较好，T0+3存在负起点。这些均属既有模型的回溯辅助结果，未做样本外重新确认，不能挑中最好的一组当作最终策略。',
      '## 9. 对账、修正及完整性',
      f'独立程序用Decimal重新构建{v["independently_reconstructed_accounts"]}条账户、{v["cash_ledger_trade_rows"]:,}条现金交易记录、{v["cash_ledger_day_rows"]:,}个账户日及{v["paired_statistics_blocks_checked"]}组配对统计。核对整手、盘前预算可负担性、费用、分红权利与发放日、现金/市值/净值、非重叠及源文件哈希；通过。最大现金差仅为浮点存储误差（小于0.000001元），无未平仓尾仓。重复路径和重复交易均计入该工程检查数量，不是独立市场样本数。',
      '实现中发现并已修正两类舍入问题：供应商把11.95存成11.949999809时，必须先规范至分再用十进制计算涨跌停价，否则13.145可能错舍至13.14；手续费遇到半分钱时也改用十进制四舍五入。全部结果在修正后重跑、再独立对账，未使用错误中间结果作为结论。',
      '方案最初版本在阶段一结果前写入，盘前数量预算及统计细则在阶段一后、现金/固定槽结果生成前补入；旧摘要快照保留，新阶段一摘要匹配现行方案哈希。这是公开记录的回溯审计方案修订，不宣称严格预注册。',
      '## 10. 尚未完成的实盘可实现性门槛',
      '- 没有历史逐日可获取的商品报价版本、首次发布时间、修订档案；“商品日期早于A股日”不能替代这一证据。',
      '- 没有完成逐一到期合约、连续期货换月与报价异常核查；Yahoo Close也不能直接认作A股盘前已可用的交易所最终结算价。',
      '- 没有开盘/收盘集合竞价订单簿、排队和真实成交证据，也没有覆盖全部历史特殊状态的官方逐日涨跌停价底稿；固定滑点只是情景，不证明实际可成交。',
      '- 模型和阈值此前已经在历史上被观察，当前是冻结信号后的回溯审计，不是从未看过的留出样本，也没有新增前瞻交易记录。',
      '**本轮完成的是“可验证部分的交易模拟审计”。还没有满足“商品信号能稳定多赚到可实现收益”的证据门槛。** 下一步应先取得带时间戳和版本的历史商品行情，并核对竞价执行条件，再固定一套规则开展前瞻纸面记录；不根据本轮赢家继续改门槛或加仓。',
      '## 11. 规则与公司行动来源',
      '费用依据：[上交所股票投资费用说明](https://one.sse.com.cn/onething/gptz/)、[财政部/税务总局印花税公告](https://www.mof.gov.cn/jrttts/202308/t20230828_3904235.htm)。股息税：[财税〔2015〕101号](https://www.chinatax.gov.cn/n810341/n810755/c1797427/content.html)。交易机制：[上交所2026交易规则](https://www.sse.com.cn/lawandrules/sselawsrules2025/stocks/exchange/c/c_20260424_10816482.shtml)，本次主要使用正常主板100股整手、10%筛查及不可当日回转的规则；未宣称仅凭当前规则证明全部历史状态。',
      '核实的9项A股公司行动如下。全部派息日与除息日相同；现金在当日开盘入场判断后计入，短持先预留税额；持有到登记日收盘才计权益。赤峰2024实际每股现金0.05元，而参考价扣减为0.0495元，已分别处理。']
    actions=load('corporate_actions_and_rules.json')['dividends']
    rows=[]
    for symbol,events in actions.items():
        for e in events:
            if e['date']<'2023-12-27': continue
            rows.append([symbol,e['record_date'],e['date'],e['payment_date'],e['amount'],e['reference_adjustment'],f'[公司公告]({e["source_url"]})'])
    report += [table(['股票','登记日','除息日','发放日','现金元/股','参考价扣减','来源'],rows),
      '其中两项以新浪转载的发行人原公告核对，另七项为巨潮/发行人PDF；本次取回用于校核，不冒充历史当日保存的版本。来源网址和摘录见corporate_actions_and_rules.json、official_source_excerpts.json。',
      '## 12. 可复核文件',
      '- 原逐笔：交易模拟审计数据/original_trade_ledger.json；日期与原收益检查：stage1_summary.json。',
      '- 现金全账：cash_ledgers.json；费用/滑点/来源/数量敏感性：cash_sensitivity_summary.json。',
      '- 固定日期自融资账户：fixed_schedule_accounts.json；同额机会与重采样、随机挑日：fixed_schedule_selection.json。',
      '- 辅助窗口：horizon_sensitivity.json；删除前5笔反事实：top5_exclusion_counterfactual.json。',
      '- 独立验证：independent_validation.json；输入和方案哈希：audit_input_manifest.json；可读逐笔：逐笔现金账本_20261201.md。',
      '- 复现顺序：原始数据/audit_corporate_actions.py → audit_action_factors.py → audit_trade_inputs.py → run_trade_audit.py → validate_trade_audit.py → write_trade_audit_report.py。',
      '所有JSON位于本项目“交易模拟审计数据”；所有脚本位于“原始数据”。原研究文件保留。']
    path=ROOT/'交易模拟审计报告_20261201.md'
    path.write_text('\n\n'.join(report)+'\n')
    ledger=['# 主情景逐笔现金账本','2026-12-01。Yahoo原始执行价格、每边5基点滑点、保守筛查、盘前预算整手；初始10万元仅为研究假设。三组对象含同一中国石油的重复敏感性，模型间也存在重复交易。不是实际成交记录。全部费用已含滑点，分红列为预留税后的净现金。完整每日余额、原始费用分项、延期标记与腾讯对照见交易模拟审计数据/cash_ledgers.json。']
    for pair in NAMES:
        for m in ['controls','augmented']:
            r=L[pair]['yahoo'][m]
            ledger += ['## '+NAMES[pair]+' / '+MODEL[m],f'完成{r["n_trades"]}笔；期末资金{money(r["terminal_equity"])}元，累计{pct(r["marked_path_return"])}。']
            rows=[]
            for i,t in enumerate(r['trades'],1):
                costs=sum(t['costs'].values())+sum(t['sell_costs'].values())
                rows.append([i,t['entry_date'],t['planned_exit_date'],t['exit_date'],t['shares'],f'{t["open"]:.2f}',f'{t["exit_close"]:.2f}',money(t['cash_before']),money(costs),money(t['net_dividends']),money(t['net_pnl']),money(t['cash_after_exit'])])
            ledger.append(table(['笔','买入','计划卖出','实际模拟卖出','股数','开盘元','收盘元','入场前现金','双边费用/滑点','净分红','净盈亏','退出后现金'],rows))
    lp=ROOT/'逐笔现金账本_20261201.md';lp.write_text('\n\n'.join(ledger)+'\n')
    dump(OUT/'readable_report_summary.json',{'audit_report':str(path),'readable_ledger':str(lp),'primary_yahoo_cumulative_returns':{p:{m:r['marked_path_return'] for m,r in S[p]['yahoo']['conservative_slip5bp'].items()} for p in NAMES},'validation':v,'conclusion':'conditional profitability survives on original paths; stable incremental realizable benefit not established'})
    print(json.dumps({'report':str(path),'report_chars':len(path.read_text()),'ledger':str(lp),'ledger_rows':sum(L[p]['yahoo'][m]['n_trades'] for p in NAMES for m in MODEL)},ensure_ascii=False))

if __name__=='__main__': main()
