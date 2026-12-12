"""Final purchase alternatives: two overall, unless explicitly requested per category."""
import re
from math import isfinite
from purchase_candidate_filter import PURPOSE_GROUPS, classify_request, candidate_pool

LABELS = {'leg_cooling':'다리 냉각 시트','foot_manual_care':'발 수동 케어',
          'leg_manual_care':'종아리 수동 케어','leg_air_care':'전동 공기압 케어',
          'heel_moisturizing':'뒤꿈치 보습','eye_relaxation':'눈 휴식',
          'shoe_friction_prevention':'신발 마찰 예방','manual_pressure_care':'수동 지압 도구'}


from purchase_catalog_data import RAIN_LABELS
LABELS.update(RAIN_LABELS)
LABELS.update({'battery_usb_c':'USB-C 보조배터리','battery_lightning':'Lightning 보조배터리',
              'battery_wireless':'무선 보조배터리','battery_hybrid':'콘센트 겸용 보조배터리',
              'battery_ac_charger':'콘센트 충전기','battery_usb_c_cable':'USB-C 케이블',
              'battery_lightning_cable':'Lightning 케이블'})

LABELS['medicated_patch']='의약품 파스 · 사용 조건 확인'
LABELS.update({'heat_cooling_mist':'바디 청량 미스트','heat_sunscreen':'자외선 차단','heat_wipes':'땀·오염 닦기','heat_water':'음용수 확보'})

def _number(value):
    return isinstance(value,(int,float)) and not isinstance(value,bool) and isfinite(value)


def purpose_for(product):
    group=product.get('comparison_group')
    return next((key for key, groups in PURPOSE_GROUPS.items() if group in groups), group or 'other')


def _identity(product):
    # Different stores offering the same SKU are not two different products.
    if product.get('sku'): return ('sku',str(product['sku']))
    if product.get('model'): return ('model',str(product.get('brand')),str(product['model']))
    name=re.sub(r'\([^)]*\)','',str(product.get('name','')))
    return ('name',re.sub(r'\s+','',name).lower(),product.get('unit_count'))


def _per_category_requested(message):
    text=str(message).lower()
    patterns=[r'(?:각|모든|전체|관련)?\s*카테고리\s*(?:별(?:로)?|마다)',
              r'카테고리.{0,12}(?:따로|각각)',r'(?:각|모든)\s*(?:분류|종류).{0,8}(?:추천|한\s*개|1개)',
              r'(?:each|every|per)\s+categor(?:y|ies)']
    for pattern in patterns:
        for match in re.finditer(pattern,text):
            if re.search(r'말고|아니|제외|하지\s*마|대신',text[match.end():match.end()+12]):continue
            if re.search(r'not\s+(?:for\s+)?$',text[max(0,match.start()-12):match.start()]):continue
            return True
    return False


def select_recommendations(candidates, context, message='', preferred_id=None, ranked_ids=None):
    catalog=(context.get('purchase_data_detail') or {}).get('catalog_products') or context.get('products') or []
    rows=[]
    all_purposes=set()
    for candidate in candidates:
        match=next((p for p in catalog if p.get('name')==candidate.get('name')),{})
        row=dict(match,**candidate)
        purpose=purpose_for(row)
        all_purposes.add(purpose)
        price=row.get('price')
        if not _number(price) or price<0 or row.get('selectable') is False \
                or row.get('within_budget') is False or row.get('previously_rejected') \
                or row.get('is_medicine') or row.get('purchase_blocks'):
            continue
        row['recommendation_purpose']=purpose
        row['recommendation_category']=LABELS.get(purpose,purpose)
        rows.append(row)
    inferred=classify_request(message)
    if inferred['recognized']:
        # Explicit purpose remains a hard boundary even if model ranks unrelated IDs.
        rows=candidate_pool(message,rows)
        all_purposes={purpose_for(row) for row in rows}
        requested={key for key,groups in PURPOSE_GROUPS.items() if groups & inferred['groups']}
        all_purposes.update(requested)
    count=len(all_purposes)
    per_category_mode=_per_category_requested(message)
    priorities=list(dict.fromkeys(str(i) for i in (ranked_ids or context.get('purchase_priority_ids') or [])))
    order_index={product_id:i for i,product_id in enumerate(priorities)}
    currencies={r.get('currency') for r in rows}
    can_compare=len(currencies)<=1 or all(_number(r.get('total_in_trip_currency')) for r in rows)
    def rank(row):
        total=row.get('total_in_trip_currency')
        if not _number(total):total=row.get('total_price')
        if not _number(total):total=row['price']*row.get('quantity',1)
        return (str(row.get('id'))!=str(preferred_id),
                order_index.get(str(row.get('id')),len(priorities)),
                bool(row.get('overbuy')),total if can_compare else 0,str(row.get('id','')))
    rows.sort(key=rank)
    selected=[];seen=set();used_purposes=set()
    for row in rows:
        identity=_identity(row)
        purpose=row['recommendation_purpose']
        if identity in seen or (per_category_mode and purpose in used_purposes):continue
        seen.add(identity);used_purposes.add(purpose);selected.append(row)
        if not per_category_mode and len(selected)==2:break
    shortfalls=[]
    if per_category_mode:
        for purpose in sorted(all_purposes-used_purposes):
            shortfalls.append({'purpose':purpose,'label':LABELS.get(purpose,purpose),'available':0,'requested':1})
    elif len(selected)<2:
        shortfalls.append({'purpose':'overall','label':'전체 추천','available':len(selected),'requested':2})
    return {'items':selected,'category_count':count,'per_category':1 if per_category_mode else None,
            'shortfalls':shortfalls,'mode':'one_per_category' if per_category_mode else 'overall_top_two',
            'limit':None if per_category_mode else 2,'alternatives_not_bundle':True}
