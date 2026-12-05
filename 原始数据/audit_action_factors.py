"""Check whole-archive adjustment-factor changes against saved corporate actions."""
import datetime as dt
from zoneinfo import ZoneInfo
from audit_trade_inputs import OUT, yahoo, dump

def main():
    result={}
    for symbol in ['600988.SS','601857.SS']:
        prices,div,obj=yahoo(symbol)
        dates=[dt.datetime.fromtimestamp(t,ZoneInfo('Asia/Shanghai')).strftime('%Y-%m-%d') for t in obj['timestamp']]
        close=obj['indicators']['quote'][0]['close']
        adj=obj['indicators']['adjclose'][0]['adjclose']
        factors=[a/c if a and c else None for a,c in zip(adj,close)]
        changes=[]
        for i in range(1,len(dates)):
            if factors[i] and factors[i-1]:
                change=factors[i]/factors[i-1]-1
                if abs(change)>1e-5: changes.append({'date':dates[i],'relative_factor_change':change,'matches_recorded_exdate':dates[i] in {d['date'] for d in div}})
        unexplained=[r for r in changes if not r['matches_recorded_exdate']]
        assert not unexplained
        result[symbol]={'material_change_threshold':1e-5,'changes':changes,'unexplained_material_changes':unexplained,'vendor_split_events':obj.get('events',{}).get('splits',{}),'limitation':'vendor-archive internal consistency only; not a complete exchange corporate-action certification'}
    dump(OUT/'adjustment_factor_audit.json',result)
    print({s:{'factor_changes':len(r['changes']),'unexplained':len(r['unexplained_material_changes']),'vendor_split_events':len(r['vendor_split_events'])} for s,r in result.items()})

if __name__=='__main__': main()
