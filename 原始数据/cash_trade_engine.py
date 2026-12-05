"""Explicit cash-ledger simulation. Daily data cannot establish auction fills."""
import math
import datetime as dt
from decimal import Decimal
from collections import Counter

from audit_trade_inputs import CAL, POS, cent, cross_dividends, price_limits, valid

INITIAL = 100000.
COMMISSION = .0003
MIN_COMMISSION = 5.
THRESHOLD = .002

def fees(amount, date, side, slip):
    base = Decimal(str(cent(amount)))
    transfer_rate = Decimal('.00001') if date >= '2022-04-29' else Decimal('.00002')
    stamp_rate = (Decimal('.0005') if date >= '2023-08-28' else Decimal('.001')) if side == 'sell' else Decimal(0)
    return {'commission': cent(max(Decimal(str(MIN_COMMISSION)), base*Decimal(str(COMMISSION)))),
            'transfer': cent(base*transfer_rate), 'stamp': cent(base*stamp_rate),
            'slippage': cent(base*Decimal(str(slip)))}

def total_fees(item):
    return sum(item.values())

def budget_shares(cash, budget_price, date, slip):
    shares = max(0, int(cash/(budget_price*100)))*100
    while shares > 0:
        amount = cent(shares*budget_price)
        if amount+total_fees(fees(amount, date, 'buy', slip)) <= cash+1e-8:
            return shares
        shares -= 100
    return 0

def enter(cash, date, bar, limits, slip, sizing):
    if limits is None:
        return None
    op = cent(bar['open'])
    if op > limits[0]+.005 or op < limits[1]-.005:
        return None
    budget = op if sizing == 'opening_price_hindsight' else limits[0]
    shares = budget_shares(cash, budget, date, slip)
    if not shares:
        return None
    amount = cent(shares*op)
    costs = fees(amount, date, 'buy', slip)
    payment = amount+total_fees(costs)
    assert payment <= cash+1e-8
    return {'shares': shares, 'open': op, 'gross_amount': amount,
            'costs': costs, 'payment': payment, 'cash_before': cash,
            'budget_price': budget, 'share_sizing': sizing}

def close_position(position, date, bar, slip):
    amount = cent(position['shares']*cent(bar['close']))
    costs = fees(amount, date, 'sell', slip)
    proceeds = amount-total_fees(costs)
    pnl = proceeds+position['net_dividends']-position['payment']
    return {'exit_date': date, 'exit_close': cent(bar['close']),
            'sell_gross_amount': amount, 'sell_costs': costs,
            'sell_proceeds': proceeds, 'net_pnl': pnl,
            'net_return_on_gross_buy_amount': pnl/position['gross_amount'],
            'account_trade_return': pnl/position['cash_before']}

def drawdown(nav):
    peak, worst = INITIAL, 0.
    for v in nav:
        peak = max(peak, v)
        worst = min(worst, v/peak-1)
    return worst

def summarize_trades(trades):
    pnls = [t['net_pnl'] for t in trades]
    top = sorted([t for t in trades if t['net_pnl'] > 0], key=lambda t: t['net_pnl'], reverse=True)[:5]
    gain = sum(pnls)
    return {'n_trades': len(trades), 'sum_realized_pnl': gain,
            'positive_trade_rate': sum(v > 0 for v in pnls)/len(pnls) if pnls else None,
            'top5_positive_pnl': sum(t['net_pnl'] for t in top),
            'top5_positive_pnl_divided_by_total_pnl': sum(t['net_pnl'] for t in top)/gain if gain else None,
            'top5_dates': [t['entry_date'] for t in top],
            'frozen_trade_list_pnl_excluding_original_top5': gain-sum(t['net_pnl'] for t in top)}

def simulate(prices, dividends, predictions, model, horizon=2, slip=.0005,
             barrier='conservative', sizing='preopen_limit_budget', phase=None,
             always=False, buy_hold=False, initial=INITIAL, allowed_entries=None):
    assert initial == INITIAL
    first = 504
    cash, position = initial, None
    trades, nav, daily, blocked = [], [], [], []
    counters = Counter()
    lookup = {r['date']: r for r in predictions if r['horizon'] == horizon}
    first_prediction_date = min(lookup)
    bought_hold = False
    for i in range(first, len(CAL)):
        date = CAL[i]
        bar = prices.get(date)
        held_at_open = position is not None
        scheduled = phase is None or (i-first) % (horizon+1) == phase
        if allowed_entries is not None:
            scheduled = scheduled and date in allowed_entries
        if buy_hold:
            scheduled = not bought_hold and date >= first_prediction_date
        if not held_at_open and scheduled and (i+horizon < len(CAL) or buy_hold):
            pred = lookup.get(date)
            signal = (pred is not None) and (always or pred['return_'+model] > THRESHOLD)
            if buy_hold:
                signal = True
            if signal:
                limits = price_limits(prices, dividends, date)
                reason = None
                if not valid(bar): reason = 'missing_entry_price_or_volume'
                elif limits is None: reason = 'entry_reference_missing'
                elif cent(bar['open']) > limits[0]+.005 or cent(bar['open']) < limits[1]-.005:
                    reason = 'entry_price_outside_screened_limits'
                elif barrier == 'conservative' and cent(bar['open']) >= limits[0]-.005:
                    reason = 'assume_no_fill_at_upper_limit_open'
                if reason:
                    counters[reason] += 1
                    blocked.append({'date': date, 'reason': reason})
                else:
                    entry = enter(cash, date, bar, limits, slip, sizing)
                    if entry is None:
                        counters['insufficient_budget_or_invalid_entry'] += 1
                    else:
                        cash -= entry['payment']
                        position = dict(entry, entry_date=date, entry_pos=i,
                                        planned_exit_pos=len(CAL)-1 if buy_hold else i+horizon,
                                        planned_exit_date=CAL[-1] if buy_hold else CAL[i+horizon],
                                        forecast=None if buy_hold else pred['return_'+model],
                                        gross_dividends=0., net_dividends=0., dividend_tax=0.,
                                        dividend_events=[], delayed_exit_days=0,
                                        last_mark=entry['open'])
                        bought_hold = bought_hold or buy_hold
        elif held_at_open and scheduled:
            counters['scheduled_date_blocked_by_existing_position'] += 1
        intraday_position = position is not None
        if position is not None:
            counters['days_with_intraday_position'] += 1
            for dividend in dividends:
                if dividend['date'] == date and position['entry_date'] < date:
                    gross = cent(position['shares']*dividend['amount'])
                    # Reserve tax immediately. Short research trades are <=1 month.
                    tax_rate = 0. if buy_hold else .20
                    tax = cent(gross*tax_rate)
                    net = gross-tax
                    cash += net
                    position['gross_dividends'] += gross
                    position['net_dividends'] += net
                    position['dividend_tax'] += tax
                    position['dividend_events'].append(dict(dividend, gross_cash=gross, reserved_tax=tax, net_cash=net))
            if i >= position['planned_exit_pos']:
                limits = price_limits(prices, dividends, date)
                reason = None
                if not valid(bar): reason = 'missing_exit_price_or_volume'
                elif barrier == 'conservative' and limits is None: reason = 'exit_reference_missing'
                elif limits is not None and (cent(bar['close']) > limits[0]+.005 or cent(bar['close']) < limits[1]-.005):
                    reason = 'exit_price_outside_screened_limits'
                elif barrier == 'conservative' and cent(bar['close']) <= limits[1]+.005:
                    reason = 'assume_no_fill_at_lower_limit_close'
                if reason:
                    counters[reason] += 1
                    position['delayed_exit_days'] += 1
                    blocked.append({'date': date, 'entry_date': position['entry_date'], 'reason': reason})
                else:
                    exit = close_position(position, date, bar, slip)
                    if position['dividend_events']:
                        holding_days = (dt.date.fromisoformat(date)-dt.date.fromisoformat(position['entry_date'])).days
                        assert holding_days > 365 if buy_hold else holding_days <= 30
                    cash += exit['sell_proceeds']
                    row = dict(position, **exit, cash_after_exit=cash)
                    assert abs(cash-row['cash_before']-row['net_pnl']) < 1e-6
                    assert row['shares'] % 100 == 0 and row['shares'] > 0
                    assert POS[row['exit_date']] > row['entry_pos']
                    trades.append(row)
                    position = None
        mark_value = 0.
        if position is not None:
            if valid(bar):
                position['last_mark'] = cent(bar['close'])
            else:
                counters['missing_mark_carried_forward'] += 1
            mark_value = position['shares']*position['last_mark']
        equity = cash+mark_value
        assert cash >= -1e-6 and equity > 0
        nav.append(equity)
        daily.append({'date': date, 'cash': cash, 'marked_stock_value': mark_value,
                      'equity': equity, 'shares_at_close': position['shares'] if position else 0,
                      'had_intraday_position': bool(intraday_position)})
    years = {}
    previous = initial
    for row in daily:
        year = row['date'][:4]
        if year not in years: years[year] = {'starting_equity': previous}
        years[year]['ending_equity'] = row['equity']
        previous = row['equity']
    for y in years.values(): y['return'] = y['ending_equity']/y['starting_equity']-1
    result = {'initial_cash_assumption': initial, 'horizon': horizon,
              'slippage_each_side_assumption': slip, 'barrier_assumption': barrier,
              'share_sizing': sizing, 'phase': phase, 'always_buy': always, 'buy_hold': buy_hold,
              'model': model, 'first_date': CAL[first], 'last_date': CAL[-1],
              'terminal_equity': nav[-1], 'marked_path_return': nav[-1]/initial-1,
              'maximum_close_drawdown': drawdown(nav),
              'average_marked_stock_fraction': sum(d['marked_stock_value']/d['equity'] for d in daily)/len(daily),
              'fraction_days_with_intraday_position': counters['days_with_intraday_position']/len(daily),
              'yearly': years, 'flags': dict(counters), 'blocked': blocked,
              'open_position_at_cutoff': position,
              'trades': trades, 'daily': daily,
              'evidence': 'conditional raw daily-price cash ledger, not verified auction execution or live performance'}
    result.update(summarize_trades(trades))
    if position is None:
        assert abs(initial+result['sum_realized_pnl']-nav[-1]) < 1e-5
    return result

def unit_slot(prices, dividends, date, horizon, slip=.0005, barrier='conservative'):
    """One stand-alone equal-capital opportunity; delayed exits stay explicit."""
    i = POS[date]
    if i+horizon >= len(CAL): return {'valid': False, 'reason': 'target_after_cutoff'}
    bar = prices.get(date)
    limits = price_limits(prices, dividends, date)
    if not valid(bar) or limits is None: return {'valid': False, 'reason': 'entry_data_missing'}
    if cent(bar['open']) > limits[0]+.005 or cent(bar['open']) < limits[1]-.005:
        return {'valid': False, 'reason': 'entry_outside_screened_limits'}
    if barrier == 'conservative' and cent(bar['open']) >= limits[0]-.005:
        return {'valid': False, 'reason': 'upper_limit_open_unfilled'}
    entry = enter(INITIAL, date, bar, limits, slip, 'preopen_limit_budget')
    if entry is None: return {'valid': False, 'reason': 'no_affordable_board_lot'}
    for j in range(i+horizon, len(CAL)):
        x = CAL[j]
        xb, xl = prices.get(x), price_limits(prices, dividends, x)
        if not valid(xb): continue
        if barrier == 'conservative' and (xl is None or cent(xb['close']) <= xl[1]+.005): continue
        if xl is not None and (cent(xb['close']) > xl[0]+.005 or cent(xb['close']) < xl[1]-.005): continue
        events = cross_dividends(dividends, date, x)
        gross = sum(cent(entry['shares']*v['amount']) for v in events)
        taxes = sum(cent(entry['shares']*v['amount']*.2) for v in events)
        position = dict(entry, net_dividends=gross-taxes)
        exit = close_position(position, x, xb, slip)
        return dict(valid=True, date=date, exit_date=x, delayed_exit=j > i+horizon,
                    unit_account_return=exit['net_pnl']/INITIAL,
                    gross_buy_amount=entry['gross_amount'], shares=entry['shares'])
    return {'valid': False, 'reason': 'exit_not_observed', 'unresolved_position': True}
