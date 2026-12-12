"""팀 화면용 구매 상품 패널. render_purchase_panel(payload, key)를 호출한다."""
from copy import deepcopy
from datetime import datetime,timezone
import streamlit as st
from osaka_purchase_data import get_products,get_fx
from osaka_context_products import PURPOSES,shortlist_for_context
from purchase_view import image_source,https_url


def _image(p):
    src=image_source(p)
    if src:
        try:st.image(src,width=160)
        except Exception:st.caption('이미지를 불러오지 못했어요. 아래 출처에서 확인해 주세요.')
    else:st.caption('상품 이미지 없음')


def _links(*args, **kwargs):
    # 판매·공식·이미지 출처 URL은 데이터에만 보존. 화면에는 링크를 표시하지 않는다.
    return None


def _pack_description(product):
    """Return verified pack contents; omit unknown or invalid counts."""
    from math import isfinite
    count=product.get('unit_count')
    if isinstance(count,bool) or not isinstance(count,(int,float)) or not isfinite(count) or count<=0:
        return None
    unit=str(product.get('unit') or '').strip()
    return f"{count:g}"+(f" {unit}" if unit else '')


def _quantity_caption(product,quantity):
    if product.get('reusable'):
        return f"수량 {quantity}개"
    contents=_pack_description(product)
    return f"수량 {quantity}포장"+(f" · 포장당 {contents}" if contents else '')


def render_purchase_panel(payload,key='purchase'):
    ctx=payload['context'];proposal=payload['proposal']
    st.markdown('**추천 상품**')
    selection=payload.get('selection') or {}
    if selection.get('mode')=='one_per_category':
        st.caption('관련 카테고리마다 1개씩 추천해요.')
    else:
        st.caption('관련 카테고리 전체에서 우선순위가 높은 상품 최대 2개를 추천해요.')
    st.caption('추천 상품들은 비교 대안이며, 전부 함께 구매하라는 의미는 아니에요. 승인은 기존 상담의 대표 추천에 적용돼요.')
    if proposal.get('decision')!='hold':
        for missing in selection.get('shortfalls',[]):
            st.caption(f"{missing['label']}: 가격·예산·중복 상품 조건을 통과한 후보 {missing['available']}개만 표시해요.")
    detail=ctx.get('purchase_data_detail') or {};fx=detail.get('fx')
    if fx:
        if not fx.get('ok'):st.warning('환율 조회 실패로 원화 예산 비교를 보류했어요.')
        elif fx.get('status')=='configured_fixed':st.caption(f"설정/시연 고정 환율: 1 {fx['base']} = {fx['rate']} {fx['quote']} · 최신 시장환율 아님")
        elif fx.get('source')=='demo_fixture':st.caption('시연용 가상 환율: 1엔 = 9.5원. 실제 결제 환율이 아니에요.')
        elif fx.get('rate') is not None:st.caption(f"적용 기준환율: 1 {fx.get('base','JPY')} = {fx['rate']} {fx.get('quote','KRW')} · 기준일 {fx.get('rate_date')} (카드 청구액과 다를 수 있어요)")
    from purchase_view import purchase_evidence
    ev = payload.get('comparison_evidence') or purchase_evidence(ctx, proposal)
    display_cards=payload.get('final_cards',payload['cards'])
    for row in display_cards:
        p=row['product']
        with st.container(border=True):
            a,b=st.columns([1,3])
            with a:_image(p)
            with b:
                primary=p.get('name')==(proposal.get('recommended') or {}).get('name')
                category=str(p.get('recommendation_category') or '추천 상품')
                st.caption(('가장 추천 · ' if primary else '')+category)
                st.markdown(('### ' if primary else '**')+str(p.get('name',''))+('' if primary else '**'))
                quantity=p.get('quantity',1)
                price=p.get('price')
                total=p.get('total_price')
                if not isinstance(total,(int,float)) and isinstance(price,(int,float)):
                    total=price*quantity
                if isinstance(total,(int,float)):
                    st.markdown(f"**{total:,.0f} {p.get('currency','')}**")
                else:
                    st.caption('가격 확인 필요')
                converted=p.get('total_in_trip_currency')
                budget_cur=(proposal.get('budget_check') or {}).get('currency')
                if isinstance(converted,(int,float)) and budget_cur and budget_cur!=p.get('currency'):
                    st.caption(f"약 {converted:,.0f} {budget_cur}")
                unit=p.get('unit') or ('개' if p.get('reusable') else '매')
                st.caption(_quantity_caption(p,quantity))
                if p.get('note'):
                    st.write(str(p['note']))
                quantity_row=next((q for q in ev['quantities'] if q['name']==p.get('name')),None)
                if isinstance(price,(int,float)):
                    st.write(f"개당/포장 가격: {price:,.0f} {p.get('currency','')}")
                if quantity_row:
                    st.write(f"단위당 가격: {quantity_row['unit_price']:,.2f} {p.get('currency','')}")
                    if quantity_row['leftover'] is not None:
                        st.write(f"예상 남는 수량: {quantity_row['leftover']:g} {unit}")
                st.caption('온라인 조사 가격이며 현재 매장 가격·재고와 다를 수 있어요.')
                _links(p,row['purchase_url'],row['info_url'])
    if not display_cards:st.info('현재 추천을 확정할 수 없어요. 상담의 보류 이유나 가격·예산 조건을 확인해 주세요.')
    if ev['facts']:
        for fact in ev['facts']:st.write('• '+fact)
        st.caption(ev['note'])
    render_browser(ctx,key+'_browser')


def render_browser(context,key='purchase_browser'):
    """대화에서 받은 맥락에 현재 사용자가 선택한 구매 조건을 대조한다. 승인 대상을 바꾸지 않음."""
    with st.expander('다른 용품도 살펴보기 — 목적·휴대·구매 조건'):
        st.caption('여기서 둘러보는 후보는 현재 승인할 추천을 바꾸지 않아요. 다른 목적의 후보는 별도 검토용이며 현재 상담의 승인 대상에는 반영되지 않아요.')
        with st.form(key+'_form'):
            from purchase_destination_data import destination
            from purchase_recommendations import LABELS
            city,_=destination(context)
            from purchase_recommendations import purpose_for
            rows=(context.get('purchase_data_detail') or {}).get('catalog_products') or context.get('products') or []
            available=list(dict.fromkeys(purpose_for(p) for p in rows))
            choices={key:LABELS.get(key,key) for key in available} or {'other':'상품 없음'}
            purpose=st.selectbox('찾는 용도',list(choices),format_func=lambda x:choices[x],key=key+'_purpose')
            channel=st.selectbox('구매 방법',['store','online'],format_func=lambda x:'매장에서 구매' if x=='store' else '온라인 배송',key=key+'_channel')
            place=st.selectbox('사용할 장소',['unknown','outdoors','hotel'],format_func=lambda x:{'unknown':'아직 정하지 않음','outdoors':'밖에서 바로 사용','hotel':'숙소에서 사용'}[x],key=key+'_place')
            power=st.selectbox('사용 장소에 콘센트가 있나요?',['unknown','yes','no'],format_func=lambda x:{'unknown':'미확인','yes':'있음','no':'없음'}[x],key=key+'_power')
            after=st.checkbox('귀국 후에도 사용할 목적이에요',key=key+'_return')
            fit=st.checkbox('가방에 들어가는 포장 크기를 확인하고 싶어요',key=key+'_bag')
            weight=st.number_input('허용할 제품 무게(g, 0은 한도 미설정)',min_value=0,value=0,step=50,key=key+'_weight')
            submitted=st.form_submit_button('현재 일정·컨디션과 비교')
        if submitted:
            ctx=deepcopy(context)
            if 'fx' not in ctx:
                ctx['fx']=(ctx.get('purchase_data_detail') or {}).get('fx') or {'ok':False,'rate':None}
            ctx['checked_at']=datetime.now(timezone.utc).isoformat()
            prefs={'purchase_channel':channel,'use_place':place,'ac_available':{'unknown':None,'yes':True,'no':False}[power],
                   'use_after_return':after,'must_fit_bag':fit,'max_device_weight_g':weight or None}
            st.session_state[key+'_result']=shortlist_for_context(ctx,purpose,prefs)
        report=st.session_state.get(key+'_result')
        if report:
            st.caption(report['note'])
            for r in report['candidates']:
                p=r['product']
                with st.container(border=True):
                    c1,c2=st.columns([1,3])
                    with c1:_image(p)
                    with c2:
                        st.markdown('**'+p['name']+'**')
                        price=p.get('price')
                        contents=_pack_description(p)
                        st.write('가격 미확인' if price is None else f"{price:,} {p['currency']}"+(f" / {contents}" if contents else ''))
                        st.write('제품 무게 미확인' if p.get('weight_g') is None else f"제품 무게 {p['weight_g']}g ({p.get('weight_scope')})")
                        if p.get('dimensions_mm'):st.caption('치수(mm): '+str(p['dimensions_mm'])+' · '+str(p.get('dimensions_scope')))
                        st.caption('전원: '+p['power_type'])
                        if r['status']=='excluded':st.warning('선택한 구매 조건과 맞지 않는 항목이 있어요.')
                        else:st.info('구매 전에 아래 조건을 확인해 주세요.')
                        for text in r['blocks']:st.write('• '+text)
                        for text in r['checks']:st.write('• '+text)
                        for text in r['context_notes']:st.caption(text)
                        _links(p)

        if st.checkbox('현재 여행지 전체 상품 사진 보기', key=key+'_all'):
            for p in (context.get('purchase_data_detail') or {}).get('catalog_products', context.get('products') or []):
                with st.container(border=True):
                    a,b=st.columns([1,3])
                    with a:_image(p)
                    with b:
                        st.markdown('**'+p['name']+'**')
                        if p.get('is_medicine'):st.caption('의약품: 가격·사진 참고 자료이며 자동 사용량 추천 대상이 아닙니다.')
                        _links(p)


def demo_payload():
    """API 키 없이 화면 확인용. 팀 데모의 구매 장면을 축약한 가상 맥락이다."""
    from datetime import date,timedelta
    from osaka_purchase_data import build_comparison
    from purchase_view import purchase_view_data
    today=date.today().isoformat();tomorrow=(date.today()+timedelta(days=1)).isoformat()
    comparison=build_comparison(4)
    ctx={'today':today,'trip':{'currency':'KRW','budget':800000,'end_date':tomorrow},
         'spending':{'trip_spent':121600,'records':[]},
         'biometrics':{'recent':[{'date':today,'fatigue_level':5}]},
         'trip_schedule':[{'date':today,'events':[{'walking_level':'많음'}]},
                          {'date':tomorrow,'events':[{'walking_level':'많음'}]}],
         'purchase_data_detail':{'fx':get_fx('demo'),'catalog_products':get_products('all')}}
    candidates=[]
    for p in comparison['products']:
        candidates.append(dict(p,total_price=p['total_jpy']))
    proposal={'quantity_detail': {'needed_units':4,'daily_usage':2},
              'quantity_basis':'도보 많은 날 2일 × 하루 2매(시연 가정) = 4매. 의학적 권장 사용량이 아님',
              'candidates':candidates,'recommended':{'name':next(p['name'] for p in candidates if p['id']=='A')}}
    return purchase_view_data({'request_type':'purchase_consultation','context_data':ctx,'draft_proposal':proposal})
