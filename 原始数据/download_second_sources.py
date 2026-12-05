"""Public read-only downloads, retained separately from the frozen study."""
import datetime as dt
import hashlib
import json
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

OUT = Path(__file__).parent.parent / '稳健性验证数据/来源'
OUT.mkdir(parents=True, exist_ok=True)
specs = [
    ('eia_brent_daily.html', 'https://www.eia.gov/dnav/pet/hist/RBRTEd.htm'),
    ('eia_wti_daily.html', 'https://www.eia.gov/dnav/pet/hist/RWTCd.htm'),
]
for code in ['sh600988', 'sh601857']:
    for start, end in [('2021-10-01', '2022-12-31'), ('2023-01-01', '2024-12-31'), ('2025-01-01', '2026-11-30')]:
        name = f'{code}_raw_{start[:4]}_{end[:4]}.json'
        specs.append((name, f'https://web.ifzq.gtimg.cn/appstock/app/fqkline/get?param={code},day,{start},{end},640,'))

def fetch(spec):
    name, url = spec
    item = {'file': name, 'url': url, 'retrieved_at_utc': dt.datetime.now(dt.timezone.utc).isoformat()}
    try:
        body = urllib.request.urlopen(urllib.request.Request(url, headers={'User-Agent': 'Mozilla/5.0'}), timeout=45).read()
        if name.endswith('.json'):
            decoded = json.loads(body)
            assert decoded.get('code') == 0, str(decoded)[:100]
        (OUT/name).write_bytes(body)
        item.update({'bytes': len(body), 'sha256': hashlib.sha256(body).hexdigest(), 'ok': True})
    except Exception as exc:
        item.update({'ok': False, 'error': f'{type(exc).__name__}: {exc}'})
    return item

if (OUT/'manifest.json').exists():
    (OUT/'manifest_previous_attempt.json').write_bytes((OUT/'manifest.json').read_bytes())
with ThreadPoolExecutor(max_workers=8) as pool:
    results = list(pool.map(fetch, specs))
(OUT/'manifest.json').write_text(json.dumps(results, ensure_ascii=False, indent=2))
print(json.dumps(results, ensure_ascii=False, indent=2))
