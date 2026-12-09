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
