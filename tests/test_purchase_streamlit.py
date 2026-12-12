"""API·개인 DB 없이 구매 화면 및 팀 화면 연결 확인."""
import sys
from pathlib import Path
from copy import deepcopy
ROOT=Path(__file__).resolve().parent.parent
sys.path.insert(0,str(ROOT))
from streamlit.testing.v1 import AppTest
from purchase_view import purchase_view_data,https_url,image_source


def _request_demo(city='bangkok',text='선크림 추천해줘'):
    at=AppTest.from_file(str(ROOT/'streamlit_purchase_demo.py'),default_timeout=30).run()
    at.selectbox[0].select(city).run()
    at.text_input[0].input(text).run()
    next(b for b in at.button if b.label=='구매 화면 테스트').click().run()
    assert not at.exception
    return at


def test_purchase_demo_images_without_links():
    at=_request_demo()
    assert len(at.get('image'))==1
    assert len(at.get('link_button'))==0
    assert any('SRICHAND' in x.value for x in at.markdown)


def test_context_form_filters_and_shows_reasons():
    at=_request_demo('japan','전동 마사지기 추천해줘')
    next(s for s in at.selectbox if s.label=='찾는 용도').select('leg_air_care')
    next(s for s in at.selectbox if s.label=='사용할 장소').select('outdoors')
    next(b for b in at.button if b.label=='현재 일정·컨디션과 비교').click().run()
    assert not at.exception
    assert at.warning
    assert any('콘센트' in x.value for x in at.markdown)


def test_all_images_can_be_rendered():
    at=_request_demo()
    next(c for c in at.checkbox if c.label=='현재 여행지 전체 상품 사진 보기').check().run()
    assert not at.exception
    assert len(at.get('image'))==5  # 선크림 카드 1개 + 방콕 목록 4개


def test_metadata_matches_by_name_not_reused_id():
    values={'request_type':'purchase_consultation','context_data':{'products':[
        {'id':'A','name':'one','image_url':'https://example.test/one.jpg'}]},
        'draft_proposal':{'candidates':[{'id':'A','name':'different','price':100}]}}
    original=deepcopy(values);view=purchase_view_data(values)
    assert view['cards'][0]['product']['image_url'] is None
    assert values==original


def test_links_and_image_paths_are_safe():
    assert https_url('javascript:alert(1)') is None
    assert https_url('http://example.test') is None
    assert image_source({'image_local_path':'../config.py'}) is None
    assert https_url('https://example.test/product')=='https://example.test/product'


def test_main_app_purchase_cards_and_approval_flow():
    import os,types
    from langchain_core.runnables import RunnableLambda
    import helpers
    saved_config=sys.modules.get('config');saved_graph=sys.modules.get('graph_core')
    old_factory=helpers.fake_purchase_module
    old_env={k:os.environ.get(k) for k in ['CONTEXT_SOURCE','OSAKA_PURCHASE_V3','OSAKA_FX_MODE','FX_JPY_KRW','SHOW_DEMO_BUTTONS']}
    class Router:
        def with_structured_output(self,schema):
            return RunnableLambda(lambda _: schema(request_type='purchase_consultation',reasoning='test'))
    config=types.ModuleType('config');config.llm_small=Router();config.llm_large=Router()
    sys.modules['config']=config
    def factory():
        m=old_factory()
        def advise(state):
            from osaka_purchase_data import build_comparison
            comparison=build_comparison(4)
            candidates=[dict(p,total_price=p['total_jpy'],total_in_trip_currency=p['total_krw']) for p in comparison['products']]
            selected=candidates[0]
            ctx=deepcopy(state.get('context_data') or {})
            ctx['products']=candidates
            ctx['purchase_data_detail']={'catalog_products':candidates}
            return {'context_data':ctx,'draft_proposal':{'decision':'recommend','item':'다리 냉각 시트','category':'건강·위생',
                     'recommended':dict(selected),'quantity_basis':'남은 일정 도보량 기준 4매',
                     'purchase_context':'많이 걸음','candidates':candidates,'criteria':[],
                     'evidence':[],'impulse_signals':[]}}
        m.purchase_advisor_node=advise
        return m
    helpers.fake_purchase_module=factory
    try:
        g=helpers.load_graph(name='purchase_main_ui_test')
        sys.modules['graph_core']=g
        os.environ.update(CONTEXT_SOURCE='demo',OSAKA_PURCHASE_V3='on',OSAKA_FX_MODE='demo',SHOW_DEMO_BUTTONS='on')
        import streamlit as st
        st.cache_resource.clear()
        at=AppTest.from_file(str(ROOT/'streamlit_app.py'),default_timeout=30).run()
        assert not at.exception
        next(b for b in at.button if b.label=='③ 2일 차 저녁 구매 상담').click().run()
        assert not at.exception
        assert len(at.get('image'))==1
        assert len(at.get('link_button'))==0
        assert any(b.label=='✅ 승인' for b in at.button)
        next(b for b in at.button if b.label=='거절하기').click().run()
        assert not at.exception
        assert not any(b.label=='✅ 승인' for b in at.button)
    finally:
        helpers.fake_purchase_module=old_factory
        for name,value in [('config',saved_config),('graph_core',saved_graph)]:
            if value is None:sys.modules.pop(name,None)
            else:sys.modules[name]=value
        for k,v in old_env.items():
            if v is None:os.environ.pop(k,None)
            else:os.environ[k]=v


def test_comparison_evidence_uses_actual_quantity_and_budget():
    from purchase_streamlit import demo_payload
    payload=demo_payload();ev=payload['comparison_evidence']
    assert any('678,400' in fact for fact in ev['facts'])
    assert next(q for q in ev['quantities'] if '6매' in q['name'])['leftover']==2
    assert not any('18매' in q['name'] for q in ev['quantities'])
    assert any('최소 총액' in fact and '6매' in fact for fact in ev['facts'])
    assert any('단위당 최소' in fact and '6매' in fact for fact in ev['facts'])


if __name__=='__main__':
    tests=[(name,fn) for name,fn in list(globals().items()) if name.startswith('test_') and callable(fn)]
    for name,fn in tests:fn();print('PASS',name)
    print(f'{len(tests)}/{len(tests)} passed')
