"""Stage one: preserve signals and independently audit the saved trades."""
import datetime as dt
import hashlib
import json
from collections import Counter
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).parent.parent
OUT = ROOT/'交易模拟审计数据'
OUT.mkdir(exist_ok=True)
DATA = json.loads((ROOT/'预测研究数据/forecast_dataset.json').read_text())
RESULTS = json.loads((ROOT/'预测研究数据/forecast_results.json').read_text())
PREDS = json.loads((ROOT/'预测研究数据/rolling_predictions.json').read_text())
CAL = DATA['methodology']['calendar']
POS = {d: i for i, d in enumerate(CAL)}

def yahoo(symbol):
    obj = json.loads((ROOT/'原始数据'/f'{symbol}.json').read_text())['chart']['result'][0]
    dates = [dt.datetime.fromtimestamp(t, ZoneInfo(obj['meta']['exchangeTimezoneName'])).strftime('%Y-%m-%d') for t in obj['timestamp']]
    quote = obj['indicators']['quote'][0]
    prices = {d: {k: v[i] for k, v in quote.items()} for i, d in enumerate(dates)}
    dividends = sorted([{'date': dt.datetime.fromtimestamp(v['date'], ZoneInfo('Asia/Shanghai')).strftime('%Y-%m-%d'), 'amount': v['amount']} for v in obj.get('events', {}).get('dividends', {}).values()], key=lambda r: r['date'])
    return prices, dividends, obj

def tencent(symbol):
    code = 'sh'+symbol.split('.')[0]
    output = {}
    for p in sorted((ROOT/'稳健性验证数据/来源').glob(f'{code}_raw_*.json')):
        for r in json.loads(p.read_text())['data'][code]['day']:
            assert r[0] not in output
            output[r[0]] = dict(zip(['open', 'close', 'high', 'low', 'volume'], map(float, r[1:6])))
    return output

def valid(bar):
    return bool(bar and bar.get('volume') and bar['volume'] > 0 and all(bar.get(k) is not None and bar[k] > 0 for k in ['open', 'high', 'low', 'close']))

def cent(x):
    return float(Decimal(str(x)).quantize(Decimal('.01'), rounding=ROUND_HALF_UP))

def price_limits(prices, dividends, date):
    i = POS[date]
    previous = prices.get(CAL[i-1]) if i else None
    if not valid(previous):
        return None
    dividend = sum((Decimal(str(r.get('reference_adjustment', r['amount']))) for r in dividends if r['date'] == date), Decimal(0))
    # Vendor float 11.949999809 is a quoted 11.95. Normalize the tick first;
    # otherwise a true 13.145 upper limit can be incorrectly rounded to 13.14.
    reference = Decimal(str(cent(previous['close'])))-dividend
    return (float((reference*Decimal('1.10')).quantize(Decimal('.01'),rounding=ROUND_HALF_UP)),
            float((reference*Decimal('.90')).quantize(Decimal('.01'),rounding=ROUND_HALF_UP)))

def cross_dividends(dividends, entry, exit):
    return [r for r in dividends if entry < r['date'] <= exit]

def dump(path, obj):
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=2, allow_nan=False))

def main():
    from audit_corporate_actions import verified_dividends
    ledger = []
    summaries = {}
    for pair, s in RESULTS['studies'].items():
        symbol = s['stock']
        yp, div, raw = yahoo(symbol)
        div = verified_dividends(symbol,div)
        tp = tencent(symbol)
        frame = {r['date']: r for r in DATA['datasets'][pair]['rows']}
        lookup = {(r['date'], r['horizon']): r for r in PREDS[pair]}
        simulations = s['mechanical_price_path_illustrations']
        summaries[pair] = {}
        for model in ['controls', 'augmented']:
            main = simulations[model]['0.002']
            old_trades = main['trades']
            nav, previous_exit = 1., None
            group_rows = []
            for number, tr in enumerate(old_trades, 1):
                e, x = tr['entry_date'], tr['exit_date']
                pred = lookup[(e, 2)]
                f = frame[e]
                ybar, yexit, tbar, texit = yp.get(e), yp.get(x), tp.get(e), tp.get(x)
                assert valid(ybar) and valid(yexit)
                gross = frame[x]['entry_close']/pred['entry_open']-1
                assert abs(gross-tr['gross_return']) < 1e-12
                assert abs(gross-.002-tr['net_return']) < 1e-12
                assert pred[f'return_{model}'] > .002
                assert f['feature_stock_max_date'] < e and f['commodity_last_date'] < e
                assert pred['model_training_label_cutoff'] < e
                assert POS[x] >= POS[e]+2
                assert CAL[POS[e]+2] == tr['planned_exit_date']
                assert previous_exit is None or e > previous_exit
                previous_exit = x
                nav *= 1+gross-.002
                events = cross_dividends(div, e, x)
                raw_return = yexit['close']/ybar['open']-1
                cash_return = (yexit['close']+sum(d['amount'] for d in events))/ybar['open']-1
                treturn = (texit['close']+sum(d['amount'] for d in events))/tbar['open']-1 if valid(tbar) and valid(texit) else None
                el, xl = price_limits(yp, div, e), price_limits(yp, div, x)
                flags = []
                if el is None: flags.append('entry_limit_reference_missing')
                elif cent(ybar['open']) >= el[0]: flags.append('entry_at_or_above_screened_upper_limit')
                if xl is None: flags.append('exit_limit_reference_missing')
                elif cent(yexit['close']) <= xl[1]: flags.append('exit_at_or_below_screened_lower_limit')
                if valid(tbar) and abs(ybar['open']-tbar['open']) > .005: flags.append('entry_open_source_disagreement')
                if valid(texit) and abs(yexit['close']-texit['close']) > .005: flags.append('exit_close_source_disagreement')
                if events: flags.append('crosses_ex_dividend')
                row = {'pair': pair, 'stock': symbol, 'model': model, 'trade_number': number,
                       'entry_date': e, 'planned_exit_date': tr['planned_exit_date'], 'exit_date': x,
                       'forecast': tr['forecast'], 'training_label_cutoff': pred['model_training_label_cutoff'],
                       'stock_feature_last_date': f['feature_stock_max_date'], 'commodity_last_date': f['commodity_last_date'],
                       'original_adjusted_gross_return': gross, 'original_net_return': tr['net_return'],
                       'yahoo_raw_entry_open': ybar['open'], 'yahoo_raw_exit_close': yexit['close'],
                       'tencent_raw_entry_open': tbar['open'] if valid(tbar) else None,
                       'tencent_raw_exit_close': texit['close'] if valid(texit) else None,
                       'raw_price_return': raw_return, 'raw_plus_gross_cash_dividend_return': cash_return,
                       'alternative_source_raw_plus_gross_cash_dividend_return': treturn,
                       'adjusted_minus_cash_dividend_return': gross-cash_return,
                       'dividends': events, 'daily_bar_flags': flags,
                       'date_order_check': 'passed', 'contemporaneous_commodity_value_verified': False,
                       'auction_fill_verified': False,
                       'execution_evidence': 'daily bars only; dates consistent, quote vintage, order book and fills unverified'}
                ledger.append(row)
                group_rows.append(row)
            assert abs(nav-1-main['cumulative_price_path_return']) < 1e-10
            for cost in [.001, .003]:
                other = simulations[model][str(cost)]
                assert [(r['entry_date'], r['exit_date']) for r in old_trades] == [(r['entry_date'], r['exit_date']) for r in other['trades']]
                val = 1.
                for r in old_trades: val *= 1+r['gross_return']-cost
                assert abs(val-1-other['cumulative_price_path_return']) < 1e-10
            counts = Counter(flag for r in group_rows for flag in r['daily_bar_flags'])
            summaries[pair][model] = {'trades': len(old_trades), 'reproduced_original_path_return': nav-1,
                                     'all_date_order_checks_passed': True, 'flags': dict(counts),
                                     'max_adjusted_vs_cash_dividend_return_difference': max(abs(r['adjusted_minus_cash_dividend_return']) for r in group_rows),
                                     'contemporaneous_quote_and_auction_execution': 'not_verified'}
    files = [ROOT/'预测研究数据/forecast_dataset.json', ROOT/'预测研究数据/forecast_results.json', ROOT/'预测研究数据/rolling_predictions.json', ROOT/'交易模拟审计方案_20261201.md']
    manifest = {str(p.relative_to(ROOT)): hashlib.sha256(p.read_bytes()).hexdigest() for p in files}
    dump(OUT/'original_trade_ledger.json', ledger)
    dump(OUT/'stage1_summary.json', {'date': '2026-12-01', 'input_sha256': manifest, 'total_ledger_rows': len(ledger), 'summary': summaries})
    print(json.dumps({'total_rows': len(ledger), 'summary': summaries}, ensure_ascii=False, indent=2))

if __name__ == '__main__':
    main()
