"""Purchase-only compatibility checks. No changes to trip/spending/calendar data."""
from copy import deepcopy
import re


def battery_preferences(message,context):
    prefs=dict(context.get('purchase_preferences') or {})
    raw=str(message);text=re.sub(r'\s+','',raw).lower()
    mentions=[]
    for m in re.finditer(r'usb[\s-]*c|c\s*타입|타입\s*c|type[\s-]*c|라이트닝|lightning',raw,re.I):
        value='Lightning' if re.search(r'라이트닝|lightning',m.group(),re.I) else 'USB-C'
        mentions.append((m.start(),value))
    for model in re.finditer(r'(?:아이폰|iphone)\s*(\d+)',raw,re.I):
        n=int(model.group(1))
        if n in (15,16,17):mentions.append((model.start(),'USB-C'))
        elif 8<=n<=14:mentions.append((model.start(),'Lightning'))
    if mentions:prefs['phone_connector']=max(mentions)[1]
    for m in re.finditer(r'콘센트(?:가|는|도)?(?:없|있|사용가능)|콘센트없이|전원이없|nooutlet',text):
        prefs['outlet_available']=not any(w in m.group() for w in ['없','nooutlet'])
    for m in re.finditer(r'케이블(?:은|이|도)?(?:없|있)|케이블없이|충전선(?:이)?(?:없|있)',text):
        prefs['matching_cable_owned']='있' in m.group()
    if any(w in text for w in ['충전된보조배터리있','충전된보조배터리가있','충전된보조배터리는있']):prefs['charged_source_available']=True
    if any(w in text for w in ['qi2지원','qi2호환','맥세이프지원','맥세이프호환']):prefs['qi2_compatible']=True
    if any(w in text for w in ['보조배터리의usb-c','보조배터리usb-c','전원측usb-c','usb-c출력포트']):prefs['source_connector']='USB-C'
    weight=re.search(r'(\d+(?:\.\d+)?)\s*(?:g|그램)\s*(?:이하|이내|미만)',raw,re.I)
    if weight:prefs['max_weight_g']=float(weight.group(1))
    return prefs


def apply_battery_conditions(products,message,context):
    prefs=battery_preferences(message,context)
    result=[]
    for product in products:
        p=deepcopy(product);group=str(p.get('comparison_group',''))
        if not group.startswith('battery_'):result.append(p);continue
        blocks=list(p.get('purchase_blocks') or []);checks=list(p.get('confirmation_checks') or [])
        connector=prefs.get('phone_connector')
        if group=='battery_wireless':
            if prefs.get('qi2_compatible') is not True:blocks.append('휴대폰·케이스의 Qi2/자석식 무선 충전 호환 확인 필요')
        elif connector not in {'USB-C','Lightning'}:
            blocks.append('휴대폰 충전 단자(USB-C/Lightning)를 먼저 확인해야 함')
        elif group in {'battery_usb_c','battery_lightning','battery_usb_c_cable','battery_lightning_cable'} and p.get('output_connector')!=connector:
            blocks.append('휴대폰 충전 단자와 상품 연결 단자가 다름')
        if group=='battery_ac_charger' and prefs.get('outlet_available') is not True:
            blocks.append('사용 가능한 콘센트 확인 필요; 이동 중 단독 충전 불가')
        if p.get('requires_matching_cable') and prefs.get('matching_cable_owned') is not True:
            blocks.append('이 상품에 연결할 별도 호환 케이블 확인 필요')
        if group=='battery_hybrid' and connector=='Lightning' and prefs.get('matching_cable_owned') is not True:
            blocks.append('Lightning 연결 케이블 필요')
        if group.endswith('_cable') and prefs.get('charged_source_available') is not True:
            blocks.append('케이블에 연결할 충전된 전원을 먼저 확인해야 함')
        if group.endswith('_cable'):
            source=prefs.get('source_connector')
            if source!='USB-C':blocks.append('전원 측 USB-C 포트 확인 필요')
        limit=prefs.get('max_weight_g')
        if limit is not None and (p.get('weight_g') is None or p['weight_g']>limit):blocks.append('지정한 무게 한도 충족 여부가 미확인 또는 초과')
        if p['id'].endswith(('B02','B03')):
            if prefs.get('case_bottom_mm',0)>5 or prefs.get('case_opening_mm',13)<13:blocks.append('직결 단자와 케이스 치수가 맞지 않음')
            if p['id'].endswith('B02') and prefs.get('case_brand')=='iFace':blocks.append('공식 iFace 케이스 비호환')
        if p['id'].endswith('B12') and prefs.get('device_count',1)>1 and prefs.get('source_output_w',0)<45:
            blocks.append('2대 동시 충전을 위한 45W 이상 전원 확인 필요')
        if p.get('has_battery'):checks.append('구입 직후 실제 잔량 미확인: 즉시 충전 가능하다고 단정하지 않음')
        p['purchase_blocks']=list(dict.fromkeys(blocks));p['purchase_checks']=list(dict.fromkeys(checks));result.append(p)
    return result
