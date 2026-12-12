"""Purchase catalog selection from saved current-day location, then trip destination."""
from copy import deepcopy
from pathlib import Path
import json,re
ROOT=Path(__file__).resolve().parent


def _city(value):
    text=str(value).lower()
    jp=bool(re.search(r'오사카|교토|일본|osaka|kyoto|japan|大阪|京都',text))
    th=bool(re.search(r'방콕|태국|bangkok|thailand|กรุงเทพ',text))
    return 'bangkok' if th and not jp else 'japan' if jp and not th else None


def destination(context):
    trip=context.get('trip') or {}
    for key in ('current_city','current_destination','current_country'):
        for obj in (context,trip):
            found=_city(obj.get(key,''))
            if found:return found, key
    today=str(context.get('today') or '')[:10]
    events=[]
    for event in context.get('calendar_events') or []:
        stamp=event.get('date') or event.get('start') or event.get('start_time') or ''
        if isinstance(stamp,dict):stamp=stamp.get('dateTime') or stamp.get('date') or ''
        if stamp and today and str(stamp)[:10]!=today:continue
        events.append(event)
    for day in context.get('trip_schedule') or []:
        if today and str(day.get('date',''))[:10]==today:
            events.append(day)
            events.extend(day.get('events') or day.get('schedule_blocks') or [])
    cities={c for e in events for c in [_city(' '.join(str(e.get(k,'')) for k in ('city','destination','country','location','title','summary')))] if c}
    if len(cities)==1:return cities.pop(),'current_day_schedule'
    if len(cities)>1:return None,'ambiguous_current_day'
    for key in ('destination','city','country'):
        c=_city(trip.get(key,''))
        if c:return c,'trip.'+key
    return None,'unresolved'


def catalog_for(city):
    names=['bangkok_products.json'] if city=='bangkok' else ['osaka_care_products.json','rain_products.json','battery_products.json'] if city=='japan' else []
    return [p for name in names for p in json.loads((ROOT/name).read_text(encoding='utf-8'))]


def attach_destination_catalog(context, force=False):
    ctx=deepcopy(context);city,basis=destination(ctx)
    detail=dict(ctx.get('purchase_data_detail') or {})
    detail.setdefault('personal_history_used',False)
    detail['ledger_total']=(ctx.get('spending') or {}).get('trip_spent')
    message=ctx.get('_purchase_request_text')
    if city=='bangkok' and message is not None:
        from purchase_candidate_filter import classify_request
        if not any(str(g).startswith('heat_') for g in classify_request(message)['groups']):
            ctx['products']=[p for p in ctx.get('products') or []
                             if not str(p.get('comparison_group','')).startswith('heat_')
                             and str(p.get('currency','THB')).upper()!='JPY']
            detail['catalog_scope']='outside_heat_scenario'
    # Direct API callers may provide their own complete catalog. The app bridge
    # explicitly opts into destination replacement; do not silently replace fixtures
    # or upstream product-search results outside that bridge.
    if not force and 'products' in ctx and not detail.get('catalog_destination') and not ctx.get('demo_scene'):
        detail['catalog_products']=deepcopy(ctx.get('products') or [])
        detail['destination_basis']='provided_catalog'
        ctx['purchase_data_detail']=detail
        return ctx
    if city:
        rows=catalog_for(city)
        message=ctx.get('_purchase_request_text')
        if city=='bangkok' and message is not None:
            from purchase_candidate_filter import classify_request, _compact
            info=classify_request(message)
            heat=any(str(g).startswith('heat_') for g in info['groups'])
            named=any(_compact(p.get('name')) in _compact(message) for p in rows if p.get('name'))
            if not heat and not named:
                # Bangkok is a location, not a request for heat products. Keep genuine
                # supplied non-heat products; never replace a keyring with sunscreen.
                rows=[p for p in ctx.get('products') or []
                      if not str(p.get('comparison_group','')).startswith('heat_')
                      and str(p.get('currency','THB')).upper()!='JPY']
                detail['catalog_scope']='outside_heat_scenario'
            else:detail['catalog_scope']='bangkok_heat'
        detail.update(catalog_products=rows,catalog_destination=city,destination_basis=basis,
                      rain_catalog_count=5 if city=='japan' else 0,battery_catalog_count=5 if city=='japan' else 0,
                      personal_history_used=False)
        if city=='bangkok':
            # Remove the old JPY fixture; it must never label THB cards as yen.
            detail['fx']={'ok':True,'base':'THB','quote':(ctx.get('trip') or {}).get('currency'),'rate':1 if (ctx.get('trip') or {}).get('currency')=='THB' else None,'source':'purchase_node_pending'}
        ctx['products']=deepcopy(rows)
    elif basis=='ambiguous_current_day':
        detail.update(catalog_products=[],catalog_destination=None,destination_basis=basis,
                      destination_check='현재 일정에 일본·방콕이 함께 있어 구매할 도시 확인 필요')
        ctx['products']=[]
    else:
        # Other destinations retain their own supplied catalog; never inject Osaka.
        detail.update(catalog_products=deepcopy(ctx.get('products') or []),catalog_destination=None,destination_basis=basis)
    ctx['purchase_data_detail']=detail
    return ctx
