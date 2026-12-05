"""Issuer announcement dates, kept separate from the Yahoo price archive."""
from audit_trade_inputs import ROOT, OUT, dump

# Amounts are RMB per A share. All nine payment dates equal their ex-dates.
ACTIONS = {
 '600988.SS': [
  ('2024-05-28','2024-05-29',.05,.0495,'https://static.cninfo.com.cn/finalpage/2024-05-22/1220121342.PDF'),
  ('2025-06-26','2025-06-27',.16,.16,'https://vip.stock.finance.sina.com.cn/corp/view/vCB_AllBulletinDetail.php?id=11192246&stockid=600988'),
  ('2026-05-26','2026-05-27',.32,.32,'https://static.cninfo.com.cn/finalpage/2026-05-21/1225318861.PDF')],
 '601857.SS': [
  ('2024-06-25','2024-06-26',.23,.23,'https://vip.stock.finance.sina.com.cn/corp/view/vCB_AllBulletinDetail.php?id=10279963&stockid=601857'),
  ('2024-09-18','2024-09-19',.22,.22,'https://www.petrochina.com.cn/petrochina/gsgg/202409/c25b01643ef84b20a56e4988e8034be7/files/5ceb0ee9a8694c6cb0f95acb526535b3.pdf'),
  ('2025-06-24','2025-06-25',.25,.25,'https://static.cninfo.com.cn/finalpage/2025-06-17/1223887081.PDF'),
  ('2025-09-16','2025-09-17',.22,.22,'https://static.cninfo.com.cn/finalpage/2025-09-09/1224644178.PDF'),
  ('2026-06-25','2026-06-26',.25,.25,'https://www.petrochina.com.cn/petrochina/gsgg/202606/e3cc6e9eab5a49cdb2a4026f4905f5b1/files/969c01f7d6ee4fa4bb1b5ae02f030aa6.pdf'),
  ('2026-09-15','2026-09-16',.26,.26,'https://static.cninfo.com.cn/finalpage/2026-09-07/1225551906.PDF')]
}

def verified_dividends(symbol, yahoo_dividends):
    bydate = {r['date']: dict(r) for r in yahoo_dividends}
    for record, ex, amount, reference, url in ACTIONS[symbol]:
        assert abs(bydate[ex]['amount']-amount) < 1e-9
        bydate[ex].update(record_date=record, payment_date=ex,
                         reference_adjustment=reference, source_url=url,
                         verification='issuer announcement, retrospective retrieval')
    result = sorted(bydate.values(), key=lambda r:r['date'])
    assert all('payment_date' in r for r in result if r['date'] >= '2023-12-27')
    return result

def main():
    from audit_trade_inputs import yahoo
    dump(OUT/'corporate_actions_and_rules.json', {
      'retrieved_as_of':'2026-12-01',
      'dividends':{s:verified_dividends(s,yahoo(s)[1]) for s in ACTIONS},
      'rule_sources':[
       {'topic':'mainboard trading, board lots, T+1 and auction rules','url':'https://www.sse.com.cn/lawandrules/sselawsrules2025/stocks/exchange/c/c_20260424_10816482.shtml'},
       {'topic':'transaction fees and transfer fee','url':'https://one.sse.com.cn/onething/gptz/'},
       {'topic':'stamp duty 2023-08-28 change','url':'https://guangdong.chinatax.gov.cn/gdsw/zjfg/2023-08/28/content_e433352eec0d4215ad7a8d8370d501b6.shtml'},
       {'topic':'dividend tax 2015-101','url':'https://www.chinatax.gov.cn/n810341/n810755/c1797427/content.html'}],
      'commission_and_slippage':'assumptions, not broker-specific quotes',
      'cash_timing':'payment processed after morning entry; short-holding tax reserved immediately',
      'limits':'normal 10% screen only; historical status and official daily limit file not fully verified'})

if __name__ == '__main__': main()
