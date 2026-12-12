"""Currency session used by the actual purchase node (Streamlit and CLI)."""
from contextvars import ContextVar
from functools import wraps
from decimal import Decimal
from purchase_fx import PurchaseFX
_SESSION = ContextVar('purchase_currency_session', default=None)

def with_purchase_fx(fn):
    @wraps(fn)
    def run(state):
        # New consultation = new rate lookup; no process-global exchange env mutation.
        token = _SESSION.set(PurchaseFX())
        try:
            return fn(state)
        finally:
            _SESSION.reset(token)
    return run

def converted(amount, base, quote):
    session = _SESSION.get() or PurchaseFX()
    key=f'{base}/{quote}'
    errors=getattr(session,'failed_rates',{})
    if key in errors:return None,errors[key].copy()
    try:
        fx = session.rate(base, quote)
        step = Decimal('1') if quote in {'KRW','JPY'} else Decimal('0.01')
        from decimal import ROUND_HALF_UP
        return float((Decimal(str(amount))*Decimal(fx['rate'])).quantize(step,rounding=ROUND_HALF_UP)),fx
    except Exception as exc:
        failed={'base':base,'quote':quote,'status':'unavailable','error':str(exc)}
        errors[key]=failed;session.failed_rates=errors
        return None,failed

def snapshot(base,quote):
    session = _SESSION.get()
    if session:
        return (session.rates.get(f'{base}/{quote}') or getattr(session,'failed_rates',{}).get(f'{base}/{quote}',{})).copy()
    return {}


def record_fixed_rate(base,quote,rate,reason):
    """Label the existing configured/demo fallback truthfully; never call it live FX."""
    session=_SESSION.get()
    if session is None:return
    value=Decimal(str(rate))
    if not value.is_finite() or value<=0:raise ValueError('Invalid fixed FX rate')
    session.rates[f'{base}/{quote}']={'base':base,'quote':quote,'rate':str(value),
        'status':'configured_fixed','rate_date':None,'source_url':None,'fetched_at_utc':None,
        'note':'환경변수 또는 기존 시연 환율표의 고정값. 최신 시장환율 아님.','reason':reason}
