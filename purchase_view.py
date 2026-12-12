"""Streamlit 구매 카드용 데이터 변환. LLM 호출·DB 변경 없음."""
from copy import deepcopy
import json
import re
from pathlib import Path
from urllib.parse import urlparse

ROOT=Path(__file__).resolve().parent


def https_url(value):
    if not isinstance(value,str):return None
    u=urlparse(value)
    return value if u.scheme=='https' and u.netloc else None


def image_source(product):
    """이 모듈과 함께 배포한 images 폴더만 읽고, 없으면 검증된 원격 URL로 전환."""
    name=product.get('image_local_path')
    if isinstance(name,str):
        p=(ROOT/name).resolve()
        if p.is_relative_to((ROOT/'images').resolve()) and p.is_file():return str(p)
    return https_url(product.get('image_url'))


def purchase_view_data(values):
    if values.get('request_type')!='purchase_consultation':return None
    ctx=deepcopy(values.get('context_data') or {})
    proposal=deepcopy(values.get('draft_proposal') or {})
    catalog=(ctx.get('purchase_data_detail') or {}).get('catalog_products') or ctx.get('products') or []
    # Older conversations may contain only id/name/price, without image metadata.
    for filename in (() if catalog else ('osaka_care_products.json','rain_products.json','battery_products.json','bangkok_products.json')):
        local_catalog_path = ROOT / filename
        if local_catalog_path.is_file():
            local_catalog = json.loads(local_catalog_path.read_text(encoding='utf-8'))
            catalog = list(catalog) + local_catalog
    candidates=proposal.get('candidates') or []
    recommended=proposal.get('recommended') or {}
    # Render the approved proposal's representative even for older nodes/fake LLMs
    # that return recommended without a candidate table. Do not invent an image.
    if proposal.get('decision')=='recommend' and recommended.get('name') and not any(c.get('name')==recommended['name'] for c in candidates):
        candidates=[dict(recommended),*candidates]
    cards=[]
    for c in candidates:
        # 상품명이 일치할 때만 사진을 연결해 같은 id를 쓰는 다른 상품과 혼동하지 않는다.
        matches=[p for p in catalog if p.get('name')==c.get('name') and (p.get('image_local_path') or p.get('image_url'))]
        match=next(iter(matches),None)
        if match is None:
            def normalized(name):
                name = re.sub(r'\([^)]*\)', '', str(name))
                return re.sub(r'\s+', '', name).replace('냉각시트','').replace('매입','매')
            matches=[p for p in catalog if normalized(p.get('name'))==normalized(c.get('name'))
                     and (p.get('image_local_path') or p.get('image_url'))]
            if matches:
                match=matches[0]
        product=dict(match or {},**c)
        if match:
            for field in ('image_url','image_local_path'):
                if not product.get(field): product[field]=match.get(field)
        else:
            product.update(image_url=None,image_local_path=None)
        cards.append({'product':product,'recommended':c.get('name')==recommended.get('name'),
                      'purchase_url':https_url((match or {}).get('purchase_url')),
                      'info_url':https_url((match or {}).get('product_info_url')),
                      'source_url':https_url(c.get('source_url'))})
    from purchase_recommendations import select_recommendations
    message = ''
    for msg in reversed(values.get('messages') or []):
        if getattr(msg,'type',None)=='human':
            message = str(msg.content)
            break
    selection=select_recommendations([row['product'] for row in cards],ctx,message,
                                     (proposal.get('considered') or {}).get('id'))
    final_items=proposal.get('final_recommendations')
    if final_items is None:
        final_items=[] if proposal.get('decision')=='hold' else selection['items']
        if proposal.get('decision')=='recommend' and recommended.get('name'):
            primary=next((row['product'] for row in cards if row['product'].get('name')==recommended['name']),dict(recommended))
            final_items=[dict(primary,**recommended),*[p for p in final_items if p.get('name')!=recommended['name']]][:2]
            selection['items']=final_items
            selection['shortfalls']=[] if len(final_items)>=2 else [{'purpose':'overall','label':'전체 추천','available':len(final_items),'requested':2}]
    final_names={p.get('name') for p in final_items}
    final_cards=[]
    for row in cards:
        if row['product'].get('name') in final_names:
            selected=next(p for p in final_items if p.get('name')==row['product'].get('name'))
            final_cards.append(dict(row,product=dict(row['product'],**selected),recommended=True))
    final_order={p.get('name'):i for i,p in enumerate(final_items)}
    final_cards.sort(key=lambda row:final_order.get(row['product'].get('name'),len(final_order)))
    return {'context':ctx,'proposal':proposal,'cards':cards,'final_cards':final_cards,
            'selection':proposal.get('recommendation_selection') or {k:v for k,v in selection.items() if k!='items'},
            'comparison_evidence':purchase_evidence(ctx,proposal)}


def purchase_evidence(context, proposal):
    """코드에 있는 일정·수량·예산만 설명한다. 무게·효능·재고를 추정하지 않는다."""
    from datetime import date
    facts=[]
    trip=context.get('trip') or {};spending=context.get('spending') or {};currency=trip.get('currency')
    budget=trip.get('budget');spent=spending.get('trip_spent')
    if isinstance(budget,(int,float)) and isinstance(spent,(int,float)):
        facts.append(f"여행 예산 {budget:,.0f} {currency} − 현재 여행 사용액 {spent:,.0f} {currency} = 남은 예산 {budget-spent:,.0f} {currency}")
    heavy=set();unknown=set();today=context.get('today')
    for d in context.get('trip_schedule') or []:
        try:
            dt=date.fromisoformat(d['date'])
            if not today or dt<date.fromisoformat(today):continue
        except (ValueError,TypeError,KeyError):continue
        levels=[e.get('walking_level') for e in d.get('events',[])]
        if '많음' in levels:heavy.add(d['date'])
        elif not levels or any(x not in ('많음','보통','적음') for x in levels):unknown.add(d['date'])
    if context.get('trip_schedule'):
        facts.append('오늘 밤을 포함해 도보량이 많은 날짜: '+(', '.join(sorted(heavy)) or '없음'))
        if unknown:facts.append('도보량을 확인하지 못한 날짜: '+', '.join(sorted(unknown)))
    recent=[r for r in (context.get('biometrics') or {}).get('recent',[]) if r.get('date')==today]
    if recent:
        row=recent[-1];parts=[]
        if row.get('fatigue_level') is not None:parts.append(f"피로도 {row['fatigue_level']}/5")
        if row.get('sleep_hours') is not None:parts.append(f"수면 {row['sleep_hours']}시간")
        if parts:facts.append('현재 컨디션: '+', '.join(parts)+' — 사용 맥락이며 상품 효과의 우열을 증명하는 근거는 아닙니다.')
    detail=proposal.get('quantity_detail') or {};need=detail.get('needed_units')
    if proposal.get('quantity_basis'):facts.append('필요량 계산: '+proposal['quantity_basis'])
    numeric_need=isinstance(need,(int,float)) and not isinstance(need,bool) and need>=0
    rows=[]
    for c in proposal.get('candidates') or []:
        price=c.get('price');units=c.get('unit_count');quantity=c.get('quantity',1)
        if not isinstance(price,(int,float)) or not isinstance(units,(int,float)) or units<=0:continue
        total_units=units*quantity;total_price=price*quantity
        rows.append({'name':c.get('name'),'currency':c.get('currency'),
                     'group':c.get('comparison_group'),'reusable':c.get('reusable',False),
                     'total':total_price,'unit_price':price/units,'total_units':total_units,
                     'leftover':max(total_units-need,0) if numeric_need else None,
                     'selectable':c.get('selectable',True) and c.get('within_budget') is not False})
    # 비교 표는 같은 종류·단위인 후보만 노드가 전달했다고 전제. 통화가 다르면 원금으로 정렬하지 않는다.
    possible=[r for r in rows if r['selectable']]
    if possible and len({r['currency'] for r in possible})==1 and len({r['group'] for r in possible})==1:
        low_total=min(possible,key=lambda r:r['total']);low_unit=min(possible,key=lambda r:r['unit_price'])
        facts.append(f"필요 포장 수 기준 최소 총액: {low_total['name']} {low_total['total']:,.0f} {low_total['currency']}")
        facts.append(f"단위당 최소 가격: {low_unit['name']} {low_unit['unit_price']:,.2f} {low_unit['currency']} — 단위당 최저가와 구매 총액 최저가는 다를 수 있습니다.")
    return {'facts':facts,'quantities':rows,'note':'무게·포장 크기·현재 매장 재고 자료가 없는 후보는 휴대성·즉시 구매 가능 여부를 판단 근거로 사용하지 않았습니다.'}
