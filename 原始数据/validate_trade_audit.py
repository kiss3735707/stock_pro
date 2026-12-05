"""Independent Decimal cash reconstruction of exported account ledgers."""
import datetime as dt
import hashlib
import json
from decimal import Decimal as D, ROUND_HALF_UP

from audit_trade_inputs import ROOT, OUT, CAL, POS, PREDS, yahoo, tencent, dump
from audit_corporate_actions import verified_dividends

def money(x): return D(str(x)).quantize(D('.01'),rounding=ROUND_HALF_UP)
def expected_costs(amount,date,side,slip):
    amount=money(amount)
    return {'commission':money(max(D(5),amount*D('.0003'))),
            'transfer':money(amount*(D('.00001') if date >= '2022-04-29' else D('.00002'))),
            'stamp':money(amount*(D('.0005') if date >= '2023-08-28' else D('.001'))) if side=='sell' else D(0),
            'slippage':money(amount*D(str(slip)))}

def accounts(node,path=()):
    if isinstance(node,dict):
        if 'daily' in node and 'trades' in node:
            yield path,node
        else:
            for k,v in node.items(): yield from accounts(v,path+(k,))

def main():
    ledgers=json.loads((OUT/'cash_ledgers.json').read_text())
    n_accounts,n_trades,n_days=0,0,0
    max_cash_difference=0.
    for path,r in accounts(ledgers):
        pair,source=path[:2]
        symbol='600988.SS' if pair=='gold_chifeng' else '601857.SS'
        raw,div,_=yahoo(symbol)
        prices=raw if source=='yahoo' else tencent(symbol)
        div=verified_dividends(symbol,div)
        predictions={(x['date'],x['horizon']):x for x in PREDS[pair]}
        entries,exits={},{}
        previous_exit=None
        cash=D(100000)
        for t in r['trades']:
            assert t['entry_date'] not in entries and t['exit_date'] not in exits
            assert previous_exit is None or t['entry_date']>previous_exit
            previous_exit=t['exit_date']
            assert POS[t['exit_date']] > POS[t['entry_date']]
            assert POS[t['exit_date']] >= POS[t['planned_exit_date']]
            q=t['shares'];assert isinstance(q,int) and q>0 and q%100==0
            assert money(t['open'])==money(prices[t['entry_date']]['open'])
            assert money(t['exit_close'])==money(prices[t['exit_date']]['close'])
            prev=money(prices[CAL[POS[t['entry_date']]-1]]['close'])
            adjust=sum((D(str(v.get('reference_adjustment',v['amount']))) for v in div if v['date']==t['entry_date']),D(0))
            upper=((prev-adjust)*D('1.10')).quantize(D('.01'),rounding=ROUND_HALF_UP)
            assert money(t['budget_price'])==upper
            hypothetical=upper*q
            assert hypothetical+sum(expected_costs(hypothetical,t['entry_date'],'buy',r['slippage_each_side_assumption']).values()) <= money(t['cash_before'])
            next_amount=upper*(q+100)
            assert next_amount+sum(expected_costs(next_amount,t['entry_date'],'buy',r['slippage_each_side_assumption']).values()) > money(t['cash_before'])
            for side,amount_key,date_key,fee_key in [('buy','gross_amount','entry_date','costs'),('sell','sell_gross_amount','exit_date','sell_costs')]:
                amount=money(t['open'] if side=='buy' else t['exit_close'])*q
                assert amount==money(t[amount_key])
                expected=expected_costs(amount,t[date_key],side,r['slippage_each_side_assumption'])
                assert all(v==money(t[fee_key][k]) for k,v in expected.items()), (path,t['entry_date'],side,expected,t[fee_key])
            assert money(t['payment'])==money(t['gross_amount'])+sum(money(v) for v in t['costs'].values())
            assert money(t['sell_proceeds'])==money(t['sell_gross_amount'])-sum(money(v) for v in t['sell_costs'].values())
            expected_events=[v for v in div if t['entry_date'] < v['date'] <= t['exit_date']]
            assert [v['date'] for v in expected_events]==[v['date'] for v in t['dividend_events']]
            for v in t['dividend_events']:
                assert v['record_date']>=t['entry_date'] and v['record_date']<v['date']
                assert v['payment_date']==v['date']
                assert money(v['gross_cash'])==money(D(str(v['amount']))*q)
                assert money(v['reserved_tax'])==money(money(v['gross_cash'])*(D(0) if r['buy_hold'] else D('.2')))
            if not r['buy_hold']:
                assert predictions[(t['entry_date'],r['horizon'])]['return_'+r['model']] > .002 or r['always_buy']
            if r['phase'] is not None:
                assert (POS[t['entry_date']]-504)%(r['horizon']+1)==r['phase']
            entries[t['entry_date']]=t;exits[t['exit_date']]=t
            n_trades+=1
        active=None;last_mark=None
        for day in r['daily']:
            date=day['date']
            if date in entries:
                assert active is None
                active=entries[date]
                assert abs(cash-D(str(active['cash_before'])))<D('.011')
                cash-=money(active['payment']);last_mark=money(active['open'])
            if active:
                for v in active['dividend_events']:
                    if v['payment_date']==date: cash+=money(v['net_cash'])
            intraday=active is not None
            if date in exits:
                assert active is exits[date]
                cash+=money(active['sell_proceeds']);active=None
            stock=D(0)
            if active:
                bar=prices.get(date)
                if bar and bar.get('volume',0)>0 and all(bar.get(k) and bar[k]>0 for k in ['open','high','low','close']): last_mark=money(bar['close'])
                stock=last_mark*active['shares']
            difference=float(abs(cash-D(str(day['cash']))))
            max_cash_difference=max(max_cash_difference,difference)
            assert difference<.011 and cash>=0
            assert abs(stock-money(day['marked_stock_value']))<D('.011')
            assert abs(cash+stock-D(str(day['equity'])))<D('.011')
            assert day['had_intraday_position']==intraday
            n_days+=1
        assert active is None and r['open_position_at_cutoff'] is None
        assert abs(cash-D(str(r['terminal_equity'])))<D('.011')
        assert abs(float(cash/D(100000)-1)-r['marked_path_return'])<1e-10
        n_accounts+=1
    stats=json.loads((OUT/'fixed_schedule_selection.json').read_text())
    n_stats=0
    for pair,srcs in stats.items():
        for source,phases in srcs.items():
            for phase,s in phases.items():
                rows=s['rows'];h=s['horizon']
                expected_dates={p['date'] for p in PREDS[pair] if p['horizon']==h and POS[p['date']]+h <len(CAL) and (POS[p['date']]-504)%(h+1)==int(phase)}
                assert expected_dates=={x['date'] for x in rows}
                assert len(rows)==sum(g['count'] for g in s['groups'].values())==s['slots']
                assert all(abs(x['delta']-(int(x['augmented'])-int(x['controls']))*x['unit_return'])<1e-12 for x in rows)
                assert abs(sum(x['delta'] for x in rows)/len(rows)-s['bootstrap']['mean_per_slot'])<1e-12
                assert s['groups']['both_buy']['incremental_sum_unit_return']==0
                assert s['groups']['neither_buy']['incremental_sum_unit_return']==0
                n_stats+=1
    stage=json.loads((OUT/'stage1_summary.json').read_text())
    manifest=json.loads((OUT/'audit_input_manifest.json').read_text())
    for rel,sha in manifest['sha256'].items(): assert hashlib.sha256((ROOT/rel).read_bytes()).hexdigest()==sha,rel
    for rel,sha in stage['input_sha256'].items(): assert hashlib.sha256((ROOT/rel).read_bytes()).hexdigest()==sha,rel
    report={'status':'passed','date':'2026-12-01','independently_reconstructed_accounts':n_accounts,
            'cash_ledger_trade_rows':n_trades,'cash_ledger_day_rows':n_days,
            'paired_statistics_blocks_checked':n_stats,'maximum_cash_reconstruction_difference_rmb':max_cash_difference,
            'checks':['Decimal fees, daily cash and marked NAV','100-share lots and affordable next-lot rejection','preopen reference-price budget','no same-day or overlapping resale','dividend rights, pay dates and tax reserve','frozen-signal entry and calendar phases','cash-zero paired attribution','all source/plan hashes'],
            'not_verified':['historical commodity quote versions and release times','single-contract roll construction','historical special-status daily official price limits','auction queue, liquidity, actual order acceptance or fills','true prospective performance']}
    dump(OUT/'independent_validation.json',report)
    print(json.dumps(report,ensure_ascii=False,indent=2))

if __name__=='__main__': main()
