"""Calendar/channel timing audit; never equate scenarios with quote vintages."""
import datetime as dt
import hashlib
import json
from bisect import bisect_left
from collections import Counter
from pathlib import Path
from zoneinfo import ZoneInfo

from audit_trade_inputs import ROOT, DATA, PREDS, dump

OUT=ROOT/'盘前时点审计数据'
OUT.mkdir(exist_ok=True)
SH=ZoneInfo('Asia/Shanghai')
NY=ZoneInfo('America/New_York')
CT=ZoneInfo('America/Chicago')
WEBSITE_POLICY_START='2024-01-08'
FEED_DOC_DATE='2025-02-12'
PAIRS={'gold_chifeng':'GC_F','brent_petrochina':'BZ_F','wti_petrochina':'CL_F'}
NAMES={'gold_chifeng':'黄金→赤峰黄金','brent_petrochina':'布伦特→中国石油','wti_petrochina':'WTI→中国石油（对照）'}
VALID_DATES={}

def clock(date,hour,minute,tz):
    return dt.datetime.combine(dt.date.fromisoformat(date),dt.time(hour,minute),tzinfo=tz)

def iso(value): return value.isoformat() if value is not None else None

def inspect_archive(stem):
    path=ROOT/'原始数据'/f'{stem}.json'
    obj=json.loads(path.read_text())['chart']['result'][0]
    tz=ZoneInfo(obj['meta']['exchangeTimezoneName'])
    index={}
    local_times=Counter()
    for i,t in enumerate(obj['timestamp']):
        local=dt.datetime.fromtimestamp(t,tz)
        date=local.date().isoformat()
        assert date not in index
        local_times[local.strftime('%H:%M:%S')]+=1
        index[date]={'timestamp':t,'bar_label_local':local.isoformat(),
                     'bar_label_beijing':local.astimezone(SH).isoformat(),
                     'close':obj['indicators']['quote'][0]['close'][i]}
    return index,{'symbol':obj['meta']['symbol'],'short_name':obj['meta'].get('shortName'),
        'long_name':obj['meta'].get('longName'),'exchange_timezone':obj['meta']['exchangeTimezoneName'],
        'bar_label_local_time_counts':dict(local_times),
        'archive_last_label':max(index),'study_last_allowed_commodity_date':DATA['methodology']['commodity_cutoff'],
        'single_current_market_timestamp_beijing':iso(dt.datetime.fromtimestamp(obj['meta']['regularMarketTime'],SH)),
        'per_historical_bar_first_publication_time_present':False,
        'per_historical_bar_receipt_time_present':False,
        'per_historical_bar_contract_month_and_revision_id_present':False,
        'evidence_limit':'daily timestamp labels plus one current metadata snapshot; no historical publication/receipt/revision log'}

def timing(pair,row,index):
    date,cd=row['date'],row['commodity_last_date']
    label=index[cd]
    assert cd<date and label['close'] and label['close']>0
    deadline=clock(date,9,10,SH)
    auction_end=clock(date,9,25,SH)
    cdate=dt.date.fromisoformat(cd)
    nominal=clock(cd,17,0,NY).astimezone(SH) if pair!='brent_petrochina' else None
    web=dt.datetime.combine(cdate+dt.timedelta(days=1),dt.time(0,0),tzinfo=CT).astimezone(SH)
    policy_applicable=cd>=WEBSITE_POLICY_START
    series=VALID_DATES[pair]
    last=bisect_left(series,date)
    first=bisect_left(series,row['feature_stock_max_date'])
    assert series[last-1]==cd and last-first==row['commodity_new_count']
    assert first>0 and last>=6
    required=sorted(set(series[first-1:last]+[series[last-6]]))
    components=[]
    for d in required:
        release=dt.datetime.combine(dt.date.fromisoformat(d)+dt.timedelta(days=1),dt.time(0,0),tzinfo=CT).astimezone(SH)
        components.append({'price_date':d,'public_website_midnight_ct_scenario_beijing':iso(release),'policy_date_in_scope':d>=WEBSITE_POLICY_START,'actual_first_seen_time':None})
    if cdate.weekday()<=3:
        feed_start=clock(cd,17,30,CT).astimezone(SH)
        feed_end=clock(cd,21,30,CT).astimezone(SH)
        if cd<FEED_DOC_DATE: feed_status='before_document_update_date_no_historical_rule_certification'
        elif feed_end<=deadline: feed_status='current_doc_window_ends_before_freeze'
        elif feed_start>deadline: feed_status='current_doc_window_starts_after_freeze'
        else: feed_status='current_doc_window_spans_freeze_actual_release_unknown'
    else:
        feed_start=feed_end=None
        feed_status='weekday_not_covered_by_documented_window'
    return {'date':date,'pair':pair,'commodity_date':cd,'commodity_new_count':row['commodity_new_count'],
        'date_order_passed':True,'commodity_new_return_denominator_date':series[first-1],
        'commodity_lag5_denominator_date':series[last-6],
        'required_component_price_dates':required,'component_channel_scenarios':components,
        'bar_label_local':label['bar_label_local'],
        'bar_label_beijing':label['bar_label_beijing'],
        'input_freeze_beijing_assumption':iso(deadline),'auction_end_boundary_beijing':iso(auction_end),
        'nominal_gc_cl_1700et_session_end_reference_beijing':iso(nominal),
        'nominal_gc_cl_session_end_precedes_freeze':bool(nominal<=deadline) if nominal else None,
        'public_website_midnight_ct_scenario_beijing':iso(web),
        'public_website_policy_date_in_scope':policy_applicable,
        'public_website_channel_status':('scheduled_after_freeze' if web>deadline else 'schedule_not_later_than_freeze') if policy_applicable else 'before_policy_start_unverified',
        'public_website_scheduled_after_auction_end':bool(web>auction_end) if policy_applicable else None,
        'public_website_hours_after_freeze':(web-deadline).total_seconds()/3600 if policy_applicable else None,
        'final_feed_current_doc_window_start_beijing':iso(feed_start),
        'final_feed_current_doc_window_end_beijing':iso(feed_end),
        'final_feed_current_doc_window_status':feed_status,
        'actual_yahoo_close_first_seen_time':None,'actual_yahoo_close_revision_version':None,
        'actual_yahoo_close_available_before_input_freeze':'unverified',
        'lookahead_error_proven':False,
        'interpretation':'channel schedule diagnostic only; Yahoo Close is not proven to be the public-website settlement field'}

def summary(rows):
    result={'records':len(rows),'date_order_passed':sum(r['date_order_passed'] for r in rows),
      'public_website_channel_scenario':dict(Counter(r['public_website_channel_status'] for r in rows)),
      'after_auction_end_in_applicable_public_channel_scenario':sum(r['public_website_scheduled_after_auction_end'] is True for r in rows),
      'feed_window_reference':dict(Counter(r['final_feed_current_doc_window_status'] for r in rows)),
      'actual_yahoo_quote_vintage_verified_records':0,
      'proven_lookahead_records':0,
      'zero_means':'No record has evidence verifying the historical quote vintage; zero proven errors does not certify absence of lookahead.'}
    relevant=[r for r in rows if r['nominal_gc_cl_session_end_precedes_freeze'] is not None]
    result['gc_cl_nominal_session_reference']={'applicable_records':len(relevant),'nominal_ends_before_freeze':sum(r['nominal_gc_cl_session_end_precedes_freeze'] for r in relevant)}
    return result

def tab(headers,rows):
    return '\n'.join(['| '+' | '.join(headers)+' |','| '+' | '.join(['---']*len(headers))+' |']+['| '+' | '.join(map(str,r))+' |' for r in rows])

def run():
    indices,meta={},{}
    for pair,stem in PAIRS.items():
        indices[pair],meta[pair]=inspect_archive(stem)
        VALID_DATES[pair]=sorted(d for d,r in indices[pair].items() if r['close'] and r['close']>0 and d<=DATA['methodology']['commodity_cutoff'])
    pred_rows={}
    original_rows=[]
    cash_rows=[]
    original=json.loads((ROOT/'交易模拟审计数据/original_trade_ledger.json').read_text())
    cash=json.loads((ROOT/'交易模拟审计数据/cash_ledgers.json').read_text())
    datasets={p:{r['date']:r for r in DATA['datasets'][p]['rows']} for p in PAIRS}
    for pair in PAIRS:
        pred_rows[pair]=[timing(pair,datasets[pair][p['date']],indices[pair]) for p in PREDS[pair] if p['horizon']==2]
        for model in ['controls','augmented']:
            for t in cash[pair]['yahoo'][model]['trades']:
                cash_rows.append(dict(timing(pair,datasets[pair][t['entry_date']],indices[pair]),model=model,commodity_value_is_model_feature=(model=='augmented'),entry_date=t['entry_date'],exit_date=t['exit_date'],shares=t['shares']))
    for trade in original:
        pair=trade['pair']
        original_rows.append(dict(timing(pair,datasets[pair][trade['entry_date']],indices[pair]),model=trade['model'],commodity_value_is_model_feature=(trade['model']=='augmented'),trade_number=trade['trade_number'],entry_date=trade['entry_date'],exit_date=trade['exit_date']))
    sums={'as_of':'2026-12-01','input_freeze_assumption_beijing':'09:10','auction_end_boundary_beijing':'09:25',
          'public_website_policy_scope_start_commodity_date':WEBSITE_POLICY_START,
          'feed_reference_doc_update_date':FEED_DOC_DATE,
          'archive_metadata':meta,
          'primary_h2_prediction_dates':{p:summary(r) for p,r in pred_rows.items()},
          'original_trades':{},'cash_primary_yahoo_trades':{},
          'claim':'No actual Yahoo historical first-publication or receipt records; scenarios cannot certify availability or prove lookahead.'}
    for label,rows in [('original_trades',original_rows),('cash_primary_yahoo_trades',cash_rows)]:
        for pair in PAIRS:
            sums[label][pair]={m:summary([r for r in rows if r['pair']==pair and r['model']==m]) for m in ['controls','augmented']}
    dump(OUT/'primary_h2_prediction_timing.json',pred_rows)
    dump(OUT/'original_trade_timing.json',original_rows)
    dump(OUT/'cash_primary_trade_timing.json',cash_rows)
    dump(OUT/'timing_summary.json',sums)
    report=['# 盘前信息可得性补充审计',
      '日期：2026-12-01（北京时间）。承接交易模拟现金审计。本轮只补核时间与数据渠道，不重训、不改原信号、不重算或覆盖原收益。',
      '**结论：原档案支持日期排序核对，不能支持“每笔商品输入当时已在盘前可见”的认证。发现了免费官网结算渠道的时刻不匹配情景，但没有证据据此认定Yahoo历史Close实际使用了未来版本。** 较早可获取的授权行情渠道确实存在，必须匹配具体字段、合约和版本后才能判定。',
      '## 检查方法',
      '用09:10冻结输入作为审计工作假设，给09:15开盘集合竞价预留5分钟；同时检查09:25竞价结束边界。原研究没有历史下单/计算时间日志，所以这两个时点不是原策略已有的实测事实。[上交所交易规则](https://www.sse.com.cn/lawandrules/sselawsrules2025/stocks/exchange/c/c_20260424_10816482.shtml)及其历史规则对照见原审计。',
      '全部时间由Python zoneinfo使用America/New_York、America/Chicago、Asia/Shanghai逐日转换，包含夏令时。日线日期、时段结束、结算发布、供应商首次发布、研究者收到数据分别记账，不混用。',
      '## 1. 原档案的timestamp能证明什么',
      '三份商品日线timestamp均落在交易所时区America/New_York的00:00:00，它是本档案的日期标签。这个午夜既不是逐日报价的首次发布时间，也不是研究者实际收到该条最终Close的证据。原字段没有逐条first_seen/received_at、合约月份和修订版本；meta里只有一次当前行情快照。',
      '逐行还定位了新增商品收益的起始价格、其间各条日线及5日收益分母，保存在required_component_price_dates；下面的渠道计数只针对最新日线，不把最新一条的规则映射当成所有组成价格版本已被认证。基准模型没有使用商品收益值，基准行仅列同日对照日期，不能将这些数字解释成基准预测依赖商品值的缺失笔数。',
      '档案中最新商品日线标签为2026-11-30，原研究已固定只用到2026-11-27，未把最后这条可能未结束的日线纳入输入。该处理正确，但不能补足此前每一天的历史版本证据。',
      '## 2. 交易结束与结算发布是两个时间',
      'GC/CL常规17:00美国东部时间在次日北京时间05:00（美国夏令时）或06:00（冬令时）。这里仅作常规时段参考，GC依据[CME黄金事实卡](https://www.cmegroup.com/content/dam/cmegroup/market-regulation/files/gold-futures-and-options-fact-card.pdf)，CL沿用正常时段参考假设；没有将其扩展为BZ或全部节假日的实际结束日志。即使常规时段已经结束，也不能证明供应商Close对应的版本已经被收到。',
      'CME区分初步值、正式结算及不同数据渠道；其说明中的周一至周四正式结算发布窗口为17:30—21:30 CT，折为次日北京时间06:30—10:30或07:30—11:30，横跨A股开盘。该说明更新日为2025-02-12，较早历史与周五不据此认证。[CME技术说明](https://cmegroupclientsite.atlassian.net/wiki/spaces/EPICSANDBOX/pages/457414586/Settlement%2BPrices)。窗口跨过截止时刻，不等于每一天实际都晚发布。',
      '## 3. 免费官网渠道情景',
      'CME的历史公告把免费官网/结算文件的午夜CT发布安排列在2024-01-08调整事项中；当前FAQ仍区分午夜网站与较早授权行情渠道。为避免新规回填，以下仅对商品日期不早于2024-01-08计该情景。贸易日次日00:00 CT折为北京时间13:00或14:00；这只是按规则构造的渠道时刻，不是逐日实际发布观测。较早的股票开盘日前遇周末/长假，则可能已有足够间隔。[历史公告](https://www.cmegroup.com/notices/electronic-trading/2023/11/20231113.html)、[当前渠道FAQ](https://www.cmegroup.com/articles/faqs/access-to-cme-group-settlement-data-faq.html)。',
      '**下表里的“晚于盘前”仅指：如果该输入必须等到免费官网的午夜发布才能取得，这个渠道不能满足该笔交易的时刻。它不等于已经证实Yahoo Close或早期授权数据不可得。**']
    rows=[]
    for pair,groups in sums['original_trades'].items():
        for model,s in groups.items():
            c=s['public_website_channel_scenario']
            rows.append([NAMES[pair],'基准' if model=='controls' else '商品增强',s['records'],c.get('scheduled_after_freeze',0),c.get('schedule_not_later_than_freeze',0),c.get('before_policy_start_unverified',0)])
    report.append(tab(['原交易清单对象','模型','笔数','假设官网午夜才可得：晚于09:10','该规则映射不晚于09:10','政策起点前未认证'],rows))
    report += ['延后边界到09:25不能解决这些在13:00/14:00才发布的官网情景冲突。相反，授权行情、初步结算或真实逐笔收盘数据可能较早可用，不能用免费网页的延迟替代这些渠道的真实发布时间。',
      '对新增现金主情景的实际模拟入场日也另做了相同映射（含延期改变后续入场日的影响），完整清单在cash_primary_trade_timing.json；不复用原交易日冒充现金路径已经核查。',
      '## 4. 举例：同一个日期标签为何不足',
      '以下是北京时间换算示例，选取档案中实际主窗口预测日期；它们仅解释渠道差异，不按盈利挑样本。']
    examples=[]
    for pair in ['gold_chifeng','brent_petrochina']:
        bydate={r['date']:r for r in pred_rows[pair]}
        # One winter and one summer date, deterministic first eligible Tuesday per period.
        for month in ['2025-01','2025-07']:
            candidates=[r for r in pred_rows[pair] if r['date'].startswith(month) and dt.date.fromisoformat(r['date']).weekday()==1 and (dt.date.fromisoformat(r['date'])-dt.date.fromisoformat(r['commodity_date'])).days==1]
            if candidates:
                r=candidates[0]
                examples.append([NAMES[pair],r['date'],r['commodity_date'],r['bar_label_beijing'],r['public_website_midnight_ct_scenario_beijing'],r['final_feed_current_doc_window_start_beijing'] or '未给定',r['final_feed_current_doc_window_end_beijing'] or '未给定'])
    report.append(tab(['对象','A股日期','商品标签日','日线timestamp映射','官网午夜情景','正式结算当前规则窗口起','窗口止'],examples))
    report += ['1月示例早于技术文档更新日，仅展示当前窗口的时区换算，不认证当时规则。',
      '## 5. 本轮完成与未完成',
      f'已对{sum(len(r) for r in pred_rows.values()):,}条主窗口预测日期、{len(original_rows):,}条原交易以及{len(cash_rows):,}条现金主情景交易完成时区/渠道映射。模型之间和布伦特/WTI之间存在重复，均不是独立样本数量。',
      '日期顺序检查全部通过；真实Yahoo历史字段在冻结前已可见的证据仍为0条，已经证实的前视错误也为0条。两种“0”分别表示缺少认证证据和缺少定罪证据，不能理解成无风险通过。',
      '尚缺：同合约同字段的首次发布消息与修订记录、供应商实际接收/转发时间、历史连续代码换月映射、策略当日输入/模型版本、实际下单和竞价成交回报。当前metadata、现今网页和日线收盘价都无法倒推出这些历史证据。',
      '**因此，上一轮“尚未证实稳定、可实现额外收益”的结论维持。不能把免费官网延迟直接推成整套模型必然前视；也不能凭常规收盘在凌晨就宣布所有输入合格。**',
      '## 6. 下一阶段数据验收',
      '已经写好《数据证据验收清单_20261201.md》。应先取得可核查的一小段历史同版本数据进行字段/时刻对齐，再决定能否扩展至整个区间；付费数据购买和对外联系均未进行。若原Yahoo历史版本无法恢复，应以有版本时间的数据另开“重建试验”，清楚记录它改变了输入，不能把新行情或新收益回写为原模拟通过认证。',
      '## 复核文件',
      '- 盘前时点审计数据/timing_summary.json：分母、渠道情景分类、原档案metadata。',
      '- primary_h2_prediction_timing.json、original_trade_timing.json、cash_primary_trade_timing.json：逐条映射，原始字段始终标注unverified。',
      '- timing_input_manifest.json：本轮输入、代码、方案与规则摘录的哈希；原现金审计输入清单保留。',
      '- 规则摘录保存在交易模拟审计数据/timing_source_excerpt_initial.json及timing_source_excerpt_policy.json；这是2026-12-01取回的内容，不是当年的抓取档案。']
    path=ROOT/'盘前信息可得性补充审计_20261201.md'
    path.write_text('\n\n'.join(report)+'\n')
    inputs=[ROOT/'原始数据/audit_preopen_availability.py',ROOT/'盘前时点补审方案_20261201.md',ROOT/'预测研究数据/forecast_dataset.json',ROOT/'预测研究数据/rolling_predictions.json',ROOT/'交易模拟审计数据/original_trade_ledger.json',ROOT/'交易模拟审计数据/cash_ledgers.json',ROOT/'交易模拟审计数据/audit_input_manifest.json']
    inputs += [ROOT/'原始数据'/f'{stem}.json' for stem in PAIRS.values()]
    inputs += [ROOT/'交易模拟审计数据'/f for f in ['timing_source_excerpt_initial.json','timing_source_excerpt_policy.json']]
    dump(OUT/'timing_input_manifest.json',{'as_of':'2026-12-01','sha256':{str(p.relative_to(ROOT)):hashlib.sha256(p.read_bytes()).hexdigest() for p in inputs},'historical_availability_certified':False})
    print(json.dumps({'original_trade_summaries':sums['original_trades'],'prediction_dates':sum(len(r) for r in pred_rows.values()),'cash_trade_rows':len(cash_rows),'report':str(path)},ensure_ascii=False,indent=2))

if __name__=='__main__': run()
