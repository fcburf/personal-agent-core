"""Purchase-only currency quotes. Standard library; no API key required."""
import argparse
import json
import re
from datetime import date, datetime, timezone
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path
from urllib.request import Request, urlopen

API = 'https://api.frankfurter.dev/v2/rate'

def number(value):
    if isinstance(value, bool):
        raise ValueError('Invalid number')
    n = Decimal(str(value))
    if not n.is_finite() or n < 0:
        raise ValueError('Expected finite nonnegative amount')
    return n

def currency(value):
    value = str(value).upper().strip()
    if not re.fullmatch('[A-Z]{3}', value):
        raise ValueError('Expected ISO currency code')
    return value

class PurchaseFX:
    """Create once per consultation; reuse the object for all candidate quotes."""
    def __init__(self, cache_file=None, allow_cached=False, fetch=None):
        self.cache_file = Path(cache_file) if cache_file else None
        self.allow_cached = allow_cached
        self.fetch = fetch or self._fetch
        self.rates = {}

    @staticmethod
    def _fetch(base, quote):
        url = f'{API}/{base.lower()}/{quote.lower()}'
        with urlopen(Request(url, headers={'User-Agent':'PurchaseAssistant/1.0'}), timeout=10) as response:
            return json.load(response)

    @staticmethod
    def _validate(data, base, quote):
        if data['base'].upper() != base or data['quote'].upper() != quote:
            raise ValueError('Currency pair mismatch')
        rate = number(data['rate'])
        if rate == 0:
            raise ValueError('Zero rate')
        day = date.fromisoformat(data['date'])
        if day > datetime.now(timezone.utc).date():
            raise ValueError('Future rate date')
        return {'base':base,'quote':quote,'rate':str(rate),'rate_date':day.isoformat(),
                'source_url':f'{API}/{base.lower()}/{quote.lower()}'}

    def rate(self, base, quote):
        base, quote = currency(base), currency(quote)
        key = f'{base}/{quote}'
        if key in self.rates:
            return self.rates[key].copy()
        if base == quote:
            result = dict(base=base,quote=quote,rate='1',rate_date=None,source_url=None,
                          status='same_currency',fetched_at_utc=None)
        else:
            cache = {}
            if self.cache_file and self.cache_file.exists():
                try:
                    cache = json.loads(self.cache_file.read_text(encoding='utf-8'))
                except (ValueError,OSError):
                    pass
            try:
                result = self._validate(self.fetch(base,quote),base,quote)
                result.update(status='latest_reference',fetched_at_utc=datetime.now(timezone.utc).isoformat())
                if self.cache_file:
                    cache[key] = result
                    try:
                        self.cache_file.parent.mkdir(parents=True, exist_ok=True)
                        tmp = self.cache_file.with_suffix('.tmp')
                        tmp.write_text(json.dumps(cache,ensure_ascii=False,indent=2),encoding='utf-8')
                        tmp.replace(self.cache_file)
                    except OSError:
                        result['cache_warning'] = 'Could not persist FX cache'
            except Exception as exc:
                if not self.allow_cached or key not in cache:
                    raise RuntimeError(f'FX unavailable for {key}; no invented rate: {exc}') from exc
                saved = cache[key]
                checked = self._validate({'base':saved['base'],'quote':saved['quote'],
                                          'rate':saved['rate'],'date':saved['rate_date']},base,quote)
                result = {**checked,'status':'cached_reference','fetched_at_utc':saved.get('fetched_at_utc'),
                          'warning':'Latest lookup failed. Cached reference rate; verify before approval.'}
        self.rates[key] = result
        return result.copy()

    def quote(self, product, budget, spent, budget_currency, quantity=1):
        """quantity counts packages; unit_count is never a price multiplier."""
        quantity = number(quantity)
        if quantity == 0 or quantity != quantity.to_integral_value():
            raise ValueError('Purchase quantity must be a positive integer package count')
        budget,spent = number(budget),number(spent)
        cur = currency(budget_currency)
        fx = self.rate(product['currency'],cur)
        original = number(product['price']) * quantity
        exact = original * Decimal(fx['rate'])
        decimals = Decimal('1') if cur in {'KRW','JPY'} else Decimal('0.01')
        rounded = exact.quantize(decimals,rounding=ROUND_HALF_UP)
        remaining = budget-spent
        return {'product_id':product.get('id'),'name':product['name'],'package_quantity':int(quantity),
                'original_total':str(original),'original_currency':currency(product['currency']),
                'total_in_trip_currency':str(rounded),'unrounded_total':str(exact),
                'budget_currency':cur,'budget':str(budget),'spent_before':str(spent),
                'remaining_before':str(remaining),'remaining_if_approved':str(remaining-rounded),
                'within_budget':rounded<=remaining,'fx':fx,
                'note':'Reference-rate estimate; fees/card billing excluded. No purchase or DB write performed.'}

if __name__ == '__main__':
    p=argparse.ArgumentParser(description='THB purchase prices → trip budget currency')
    p.add_argument('--products',type=Path,default=Path(__file__).with_name('products.json'))
    p.add_argument('--currency',default='KRW')
    p.add_argument('--budget',default='800000')
    p.add_argument('--spent',default='121600')
    p.add_argument('--allow-cached',action='store_true')
    p.add_argument('--cache',type=Path,default=Path(__file__).with_name('fx_cache.json'))
    a=p.parse_args()
    try:
        products=json.loads(a.products.read_text(encoding='utf-8'))
        session=PurchaseFX(a.cache,a.allow_cached)
        output={'ok':True,'quotes':[session.quote(x,a.budget,a.spent,a.currency) for x in products]}
        out=Path(__file__).with_name('fx_result.json')
        out.write_text(json.dumps(output,ensure_ascii=False,indent=2),encoding='utf-8')
        for x in output['quotes']:
            print(f"{x['name']} | {x['original_total']} {x['original_currency']} → {x['total_in_trip_currency']} {x['budget_currency']} | {x['fx']['status']} | {x['fx']['rate_date']}")
        print('Saved:',out)
    except Exception as exc:
        print(json.dumps({'ok':False,'error':str(exc)},ensure_ascii=False));raise SystemExit(1)
