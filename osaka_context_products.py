"""상품 속성을 현재 여행 맥락과 대조. 질환·효과·재고·거리를 추정하지 않는다."""
from copy import deepcopy
from datetime import datetime, timezone
from osaka_purchase_data import get_products

PURPOSES={
 'leg_cooling':'다리 냉각 시트', 'foot_manual_care':'발 수동 케어',
 'leg_manual_care':'종아리 수동 케어','leg_air_care':'전동 공기압 케어',
 'heel_moisturizing':'뒤꿈치 보습','eye_relaxation':'눈 휴식',
 'shoe_friction_prevention':'신발 마찰 예방', 'manual_pressure_care':'수동 지압 도구'}


def _recent_observation(obs, context):
    """현재 위치 기반 동선·재고 등은 외부에서 확인한 관측값만 받는다. 기본 유효시간 60분."""
    try:
        now=datetime.fromisoformat(context['checked_at'].replace('Z','+00:00'))
        stamp=datetime.fromisoformat(obs['checked_at'].replace('Z','+00:00'))
        if now.tzinfo is None or stamp.tzinfo is None:return False
        age=(now-stamp).total_seconds()
        return bool(obs.get('evidence_url')) and 0<=age<=3600
    except (ValueError,KeyError,TypeError):return False


def evaluate_product(product, context, preferences=None, observation=None):
    """preferences는 현재 사용자가 밝힌 조건. context_data에 자동 확정해 넣지 않는다.
    준비 가능 상태는 가격·물류 조건만 의미하며 의학적 적합성 판단이 아니다.
    observation: 특정 지점의 현재 stock/open/detour/closing 값과 확인 시각·근거.
    """
    p=deepcopy(product);prefs=preferences or {};obs=observation or {}
    blocks=[];checks=[];notes=[]
    if p.get('is_medicine'):
        checks.append('의약품 사용 가능 여부·용도는 약사/제품 설명 확인 필요')
    if p.get('price') is None:checks.append('가격 미확인')
    place=prefs.get('use_place')
    if p.get('power_type')=='ac_adapter':
        if place=='outdoors':blocks.append('콘센트가 필요한 제품으로 야외 즉시 사용 조건과 맞지 않음')
        elif prefs.get('ac_available') is False:blocks.append('사용 장소에 전원 없음')
        elif prefs.get('ac_available') is not True:checks.append('사용 장소의 전원 확인 필요')
    if prefs.get('use_after_return') is True and p.get('overseas_use')=='japan_only_per_manual':
        blocks.append('설명서상 일본 국내 전용: 귀국 후 사용 목적과 맞지 않음')
    # 제품 무게와 포장/총 휴대 무게를 구분한다. 숫자를 모르면 통과시키지 않는다.
    maximum=prefs.get('max_device_weight_g')
    if maximum is not None:
        if not isinstance(maximum,(int,float)) or isinstance(maximum,bool) or maximum<0:raise ValueError('무게 한도는 0 이상 숫자입니다.')
        if p.get('weight_g') is None:checks.append('제품 무게 미확인: 사용자의 무게 한도 충족 여부 미확인')
        elif p['weight_g']>maximum:blocks.append('제품 무게가 사용자가 정한 한도를 넘음')
    if prefs.get('must_fit_bag'):
        checks.append('포장/접은 크기와 가방 여유 공간을 대조해야 함 (전개 크기로 판단하지 않음)')
    remaining_heavy=[]
    for day in context.get('trip_schedule') or []:
        if day.get('date','')>=context.get('today','9999') and any(e.get('walking_level')=='많음' for e in day.get('events',[])):
            remaining_heavy.append(day['date'])
    recent=[r for r in (context.get('biometrics') or {}).get('recent',[]) if r.get('date')==context.get('today')]
    fatigue=recent[-1].get('fatigue_level') if recent else None
    if remaining_heavy and fatigue is not None and fatigue>=4:
        notes.append('현재 피로도와 남은 도보 일정을 고려해 추가 휴대 부담·우회 이동을 확인')
    if p.get('weight_g') is not None:
        notes.append(f"제품 무게 {p['weight_g']}g ({p.get('weight_scope')}); 포장 포함 무게는 별도")
    channel=prefs.get('purchase_channel','store')
    if channel not in ('store','online'):raise ValueError('구매 경로는 store 또는 online입니다.')
    if channel=='store':
        if not _recent_observation(obs,context):
            checks.append('특정 매장의 현재 재고·영업·동선 확인 필요. 온라인 판매 사실만으로 방문 권유하지 않음')
        else:
            if obs.get('in_stock') is False:blocks.append('확인한 매장에 재고 없음')
            elif obs.get('in_stock') is not True:checks.append('매장 재고 미확인')
            if obs.get('is_open') is False:blocks.append('확인한 매장 영업 종료')
            elif obs.get('is_open') is not True:checks.append('영업 여부 미확인')
            minutes=obs.get('detour_minutes');free=context.get('available_minutes')
            if isinstance(minutes,(int,float)) and not isinstance(minutes,bool) and minutes>=0:
                if isinstance(free,(int,float)) and not isinstance(free,bool) and minutes>free:blocks.append('다음 일정 전 여유 시간보다 우회 소요 시간이 큼')
                if prefs.get('max_detour_minutes') is not None and minutes>prefs['max_detour_minutes']:blocks.append('사용자가 정한 우회 시간 한도 초과')
                shopping=obs.get('shopping_minutes')
                if shopping is None:checks.append('매장에서 필요한 쇼핑 시간 미확인')
                elif isinstance(free,(int,float)) and minutes+shopping>free:blocks.append('우회 이동과 쇼핑 시간을 합치면 다음 일정에 늦음')
                arrival=obs.get('arrival_minutes');closing=obs.get('minutes_until_close')
                if isinstance(closing,(int,float)) and isinstance(arrival,(int,float)) and arrival>=closing:blocks.append('도착 전 영업 종료 가능: 시간 조건 불충족')
                elif arrival is None or closing is None:checks.append('도착 시각과 폐점 시각 대조 필요')
            else:checks.append('현재 위치에서의 실제 우회 소요 시간 미확인')
    else:
        status=p.get('online_order_status')
        if status=='service_unavailable_at_check':blocks.append('조사 시 온라인 주문 기능 이용 불가')
        end=(context.get('trip') or {}).get('end_date')
        earliest=p.get('shipping_earliest_date')
        if end and earliest and earliest>end:blocks.append('최초 발송 예정일이 여행 종료일 이후')
        arrival=obs.get('delivery_by_date') if _recent_observation(obs,context) else None
        if not arrival:checks.append('숙소 배송 가능 여부·확정 도착일 미확인')
        elif end and arrival>end:blocks.append('확인한 배송 예정일이 여행 종료일 이후')
        if not p.get('purchase_url'):checks.append('직접 구매 링크 없음. 공식 정보 링크만 제공')
    if p.get('price_kind')=='official_staff_article_historical':checks.append('소개글의 과거 가격이므로 현재 판매가 확인 필요')
    trip=context.get('trip') or {};spent=(context.get('spending') or {}).get('trip_spent')
    rate=context.get('fx') or {};price=p.get('price');converted=None
    target=trip.get('currency');base=p.get('currency')
    if price is not None and target:
        if base==target:converted=price
        elif rate.get('ok') is True and rate.get('base',base)==base and rate.get('quote',target)==target and isinstance(rate.get('rate'),(int,float)):
            converted=round(price*rate['rate'],2)
        else:checks.append('현재 상담의 환율 미확인: 예산 비교 보류')
        if converted is not None and trip.get('budget') is not None and spent is not None and converted>trip['budget']-spent:
            blocks.append('한 포장 비용이 남은 여행 예산을 넘음')
    if trip.get('budget') is None or spent is None:checks.append('잔여 예산 미확인')
    return {'product':p,'status':'excluded' if blocks else 'needs_confirmation' if checks else 'logistics_checked',
            'blocks':blocks,'checks':checks,'context_notes':notes,'remaining_heavy_dates':sorted(set(remaining_heavy)),
            'pack_price_krw':converted,
            'links':{'purchase':p.get('purchase_url'),'official_info':p.get('product_info_url'),
                     'image':p.get('image_url'),'store_observation':obs.get('evidence_url') if _recent_observation(obs,context) else None}}


def shortlist_for_context(context, purpose, preferences=None, observations=None):
    """사용자가 현재 밝힌 목적과 물류 조건별 후보를 제공. 다른 용도의 단가를 하나로 순위 매기지 않는다."""
    from purchase_recommendations import LABELS, purpose_for
    from purchase_destination_data import attach_destination_catalog
    ctx=attach_destination_catalog(context)
    observations=observations or {}
    matches=[p for p in (ctx.get('purchase_data_detail') or {}).get('catalog_products',[]) if purpose_for(p)==purpose]
    return {'purpose':purpose,'purpose_label':LABELS.get(purpose,purpose),
            'personal_history_used':False,
            'candidates':[evaluate_product(p,context,preferences,observations.get(p['id'])) for p in matches],
            'note':'현재 여행지 목록. 가격은 조사 스냅샷이며 현재 재고·거리·물류 조건은 별도 확인합니다.'}
