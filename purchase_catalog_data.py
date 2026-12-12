"""Purchase-only rain catalog integration. Does not change trip/calendar/weather data."""
from copy import deepcopy
from pathlib import Path
import json,re
ROOT=Path(__file__).resolve().parent
RAIN_LABELS={'rain_umbrella':'우산','rain_outerwear':'입는 비옷','rain_footwear':'발·신발 보호',
             'rain_bag_cover':'가방 보호','rain_phone_pouch':'휴대폰·소지품 보호',
             'rain_umbrella_storage':'젖은 우산 수납','rain_drying_cloth':'가벼운 물기 닦기'}


def attach_purchase_catalog(context, force=False):
    from purchase_destination_data import attach_destination_catalog
    return attach_destination_catalog(context,force=force)


def apply_rain_conditions(products, message, context):
    """Apply only stated purchase constraints; keep non-rain products unchanged."""
    prefs=dict(context.get('purchase_preferences') or {})
    text=str(message)
    compact=re.sub(r'\s+','',text)
    weight=re.search(r'(\d+(?:\.\d+)?)\s*(?:g|그램)\s*(?:이하|이내|미만)',text,re.I)
    if weight:prefs['max_weight_g']=float(weight.group(1))
    capacity=re.search(r'(\d+)\s*(?:L|리터)',text,re.I)
    if capacity and any(w in compact for w in ('배낭','백팩')):
        prefs['bag_type']='backpack';prefs['backpack_l']=int(capacity.group(1))
    elif any(w in compact for w in ('토트백','손가방')):prefs['bag_type']='tote_or_handbag'
    length=re.search(r'접(?:으면|은|었을때)?\s*(\d+)\s*cm',text,re.I)
    if length:prefs['umbrella_folded_height_mm']=int(length.group(1))*10
    if any(w in compact for w in ('실내일정만','야외일정없','밖에안나','이제실내만')):
        prefs['remaining_outdoor_minutes']=0
    results=[]
    for product in products:
        p=deepcopy(product)
        group=str(p.get('comparison_group',''))
        if not group.startswith('rain_'):
            results.append(p);continue
        blocks=[];checks=list(p.get('confirmation_checks') or [])
        maximum=prefs.get('max_weight_g')
        if maximum is not None:
            if p.get('weight_g') is None:blocks.append('지정한 무게 한도 충족 여부가 미확인')
            elif p['weight_g']>maximum:blocks.append('지정한 휴대 무게 한도 초과')
        if group in prefs.get('already_owned_groups',[]):blocks.append('이미 같은 목적의 적합한 용품을 보유')
        if group=='rain_bag_cover' and prefs.get('bag_type'):
            if p.get('bag_type')!=prefs['bag_type']:blocks.append('보호하려는 가방 형태와 다름')
            if p.get('backpack_capacity_l_range') and prefs.get('backpack_l') is not None:
                low,high=p['backpack_capacity_l_range']
                if not low<=prefs['backpack_l']<=high:blocks.append('배낭 대응 용량 범위 밖')
        if group=='rain_umbrella_storage' and prefs.get('umbrella_folded_height_mm') is not None:
            if prefs['umbrella_folded_height_mm']>p['fits_umbrella_max_height_mm']:blocks.append('접은 우산이 케이스 대응 길이를 초과')
        if prefs.get('remaining_outdoor_minutes')==0 and group not in {'rain_umbrella_storage','rain_drying_cloth'}:
            blocks.append('남은 야외 일정이 없음')
        p['purchase_blocks']=blocks;p['purchase_checks']=checks;results.append(p)
    return results
