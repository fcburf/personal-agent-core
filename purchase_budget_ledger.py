"""Purchase-only approval ledger. Keeps lead spending as baseline and adds confirmed purchases."""
from copy import deepcopy
from decimal import Decimal,InvalidOperation
from contextlib import closing
import hashlib,json,uuid


def number(value):
    if isinstance(value,bool) or value is None:raise ValueError('금액 미확인')
    try:n=Decimal(str(value))
    except InvalidOperation as exc:raise ValueError('잘못된 금액') from exc
    if not n.is_finite() or n<0:raise ValueError('금액은 0 이상이어야 합니다.')
    return n


def scope_key(context):
    trip=context.get('trip') or {}
    if not trip.get('trip_id') or not trip.get('currency'):return None
    key=[trip['trip_id'],trip.get('start_date'),trip.get('end_date'),trip['currency']]
    return hashlib.sha256(json.dumps(key,ensure_ascii=False).encode()).hexdigest()


def ensure_table(conn):
    conn.execute('''CREATE TABLE IF NOT EXISTS purchase_budget_ledger (
        approval_key TEXT PRIMARY KEY, trip_scope TEXT NOT NULL, currency TEXT NOT NULL,
        amount TEXT NOT NULL, item_name TEXT NOT NULL, quantity INTEGER NOT NULL,
        decision_id INTEGER NOT NULL, confirmed_at TEXT DEFAULT CURRENT_TIMESTAMP)''')


def entries(conn,scope):
    if conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='purchase_budget_ledger'").fetchone() is None:return []
    return conn.execute('SELECT approval_key,amount FROM purchase_budget_ledger WHERE trip_scope=? ORDER BY confirmed_at,approval_key',(scope,)).fetchall()


def apply_rows(context,rows):
    ctx=deepcopy(context);scope=scope_key(ctx)
    if not rows or scope is None:return ctx
    spending=ctx.get('spending') or {}
    if spending.get('trip_spent') is None:return ctx
    meta=spending.get('_purchase_budget_overlay') or {}
    base=number(meta['base_trip_spent']) if meta.get('scope')==scope else number(spending['trip_spent'])
    # Explicit upstream approval IDs prevent counting the same purchase again.
    upstream=set(spending.get('included_purchase_approval_ids') or [])
    added=sum((number(amount) for key,amount in rows if key not in upstream),Decimal(0))
    spending['trip_spent']=float(base+added)
    spending['_purchase_budget_overlay']={'scope':scope,'base_trip_spent':float(base),'approval_keys':[key for key,amount in rows],'added_amount':float(added)}
    ctx['spending']=spending
    detail=ctx.get('purchase_data_detail')
    if detail is not None:detail['ledger_total']=spending['trip_spent']
    return ctx


def sync_purchase_budget(context):
    """Read-only overlay; missing trip/spending is never replaced with an invented baseline."""
    from db_init import DB_PATH,get_connection
    scope=scope_key(context)
    if scope is None or not DB_PATH.exists():return deepcopy(context)
    with closing(get_connection()) as conn:return apply_rows(context,entries(conn,scope))


def save_decision(state,user_response='approved'):
    from db_init import get_connection,init_db
    proposal=state.get('draft_proposal') or {};decision=state.get('user_decision') or {}
    ctx=state.get('context_data') or {};trip=ctx.get('trip') or {}
    if user_response not in {'approved','rejected','modify'}:raise ValueError('잘못된 구매 응답')
    confirmed=user_response=='approved' and proposal.get('decision')=='recommend'
    # The API keeps returning a purchase_decisions row id for the existing executor.
    key=proposal.get('purchase_approval_key')
    if confirmed:
        if decision.get('status') not in {None,'approved'}:raise ValueError('승인되지 않은 구매입니다.')
        if not key:
            key=uuid.uuid4().hex;proposal['purchase_approval_key']=key
        scope=scope_key(ctx)
        if scope is None:raise ValueError('여행 ID·예산 통화를 확인해야 합니다.')
        rec=proposal.get('recommended') or {}
        if rec.get('total_in_trip_currency') is None:
            # Legacy proposals can omit converted total when price already uses the
            # trip currency. Recover only exact same-currency arithmetic, never FX.
            if str(rec.get('currency','')).upper()!=str(trip['currency']).upper():
                raise ValueError('승인 금액의 예산 통화 환산값이 없습니다. 다시 상담해 주세요.')
            qty=rec.get('quantity')
            if isinstance(qty,bool) or not isinstance(qty,int) or qty<1:raise ValueError('구매 수량 확인 필요')
            rec['total_in_trip_currency']=float(number(rec.get('price'))*qty)
            rec.setdefault('fx_snapshot',{'status':'same_currency','base':trip['currency'],'quote':trip['currency'],'rate':'1'})
        amount=number(rec.get('total_in_trip_currency'))
        if not rec.get('name') or (isinstance(rec.get('quantity'),bool) or not isinstance(rec.get('quantity'),int)) or rec['quantity']<1:raise ValueError('구매 상품·수량 확인 필요')
        if not (proposal.get('budget_check') or {}).get('currency'):
            check=dict(proposal.get('budget_check') or {})
            check['currency']=trip['currency'];proposal['budget_check']=check
        if (proposal.get('budget_check') or {}).get('currency')!=trip['currency']:raise ValueError('승인 금액의 예산 통화 불일치')
    init_db()
    with closing(get_connection()) as conn,conn:
        conn.execute('BEGIN IMMEDIATE')
        if confirmed:
            ensure_table(conn)
            previous=conn.execute('SELECT decision_id,trip_scope,amount,item_name,quantity FROM purchase_budget_ledger WHERE approval_key=?',(key,)).fetchone()
            if previous:
                if previous[1]!=scope or number(previous[2])!=amount or previous[3:]!=(rec['name'],rec['quantity']):raise ValueError('같은 승인 키의 구매 정보가 달라졌습니다.')
                return previous[0]
            current=apply_rows(ctx,entries(conn,scope))
            budget=number(trip.get('budget'));spent=number((current.get('spending') or {}).get('trip_spent'))
            if spent+amount>budget:raise ValueError('승인 직전 남은 여행 예산을 초과했습니다. 다시 비교해 주세요.')
        cur=conn.execute('''INSERT INTO purchase_decisions
            (trip_id,item,category,decision,recommended,user_response,reject_reason_tags,purchase_context,evidence,revisit_at)
            VALUES (?,?,?,?,?,?,?,?,?,?)''',(
            trip.get('trip_id'),proposal.get('item') or '미상',proposal.get('category'),proposal.get('decision'),
            json.dumps(proposal.get('recommended'),ensure_ascii=False),user_response,
            json.dumps(decision.get('reason_tags') or [],ensure_ascii=False),proposal.get('purchase_context'),
            json.dumps(proposal.get('evidence') or [],ensure_ascii=False),proposal.get('revisit_at')))
        row_id=cur.lastrowid
        if confirmed:
            conn.execute('INSERT INTO purchase_budget_ledger (approval_key,trip_scope,currency,amount,item_name,quantity,decision_id) VALUES (?,?,?,?,?,?,?)',
                (key,scope,trip['currency'],str(amount),rec['name'],rec['quantity'],row_id))
        return row_id
