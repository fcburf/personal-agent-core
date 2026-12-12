"""Destination is not intent; preserve legacy approved proposal and display consistency."""
import sys,os
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parent.parent))
from copy import deepcopy
from unittest.mock import patch
from purchase_destination_data import attach_destination_catalog,catalog_for
from purchase_view import purchase_view_data


def test_bangkok_keyring_does_not_inject_heat_catalog():
    ctx={'trip':{'destination':'방콕','currency':'THB'},'products':catalog_for('bangkok'),
         '_purchase_request_text':'코끼리 키링 하나 살까?'}
    out=attach_destination_catalog(ctx,force=True)
    assert out['products']==[]
    assert out['purchase_data_detail']['catalog_scope']=='outside_heat_scenario'


def test_bangkok_keyring_preserves_supplied_product():
    keyring={'id':'elephant','name':'코끼리 키링','price':80,'currency':'THB','category':'기념품'}
    ctx={'trip':{'destination':'방콕','currency':'THB'},'products':[keyring],
         '_purchase_request_text':'코끼리 키링 하나 살까?'}
    assert attach_destination_catalog(ctx,force=True)['products']==[keyring]


def test_bangkok_heat_still_uses_four_products():
    out=attach_destination_catalog({'trip':{'destination':'방콕','currency':'THB'},
        '_purchase_request_text':'너무 더워 땀이 나. 뭘 사면 좋을까?'},force=True)
    assert len(out['products'])==4
    assert all(p['comparison_group'].startswith('heat_') for p in out['products'])


def test_legacy_recommended_without_candidates_is_not_empty_panel():
    rec={'name':'휴족시간 18매입','price':932,'currency':'JPY','quantity':1}
    state={'request_type':'purchase_consultation','context_data':{'products':[]},
           'draft_proposal':{'decision':'recommend','recommended':rec}}
    before=deepcopy(state);payload=purchase_view_data(state)
    assert len(payload['final_cards'])==1
    assert payload['final_cards'][0]['product']['name']==rec['name']
    assert state==before
    # Do not use the 6-sheet photo to illustrate an old 18-sheet item.
    assert payload['final_cards'][0]['product'].get('image_local_path') is None


def test_hold_still_has_no_recommendation_card():
    state={'request_type':'purchase_consultation','context_data':{},
           'draft_proposal':{'decision':'hold','recommended':None,'candidates':[]}}
    assert purchase_view_data(state)['final_cards']==[]


def test_fixed_fx_is_labelled_not_live():
    import types
    from purchase_fx_runtime import _SESSION,snapshot
    session=types.SimpleNamespace(rates={})
    token=_SESSION.set(session)
    try:
        from purchase_fx_runtime import record_fixed_rate
        record_fixed_rate('THB','KRW',40,'live_disabled')
        fx=snapshot('THB','KRW')
        assert fx['status']=='configured_fixed' and fx['rate']=='40'
        assert fx['rate_date'] is None
    finally:_SESSION.reset(token)


def test_direct_supplied_heat_catalog_is_removed_for_keyring():
    ctx={'trip':{'destination':'방콕','currency':'THB'},'products':catalog_for('bangkok'),
         '_purchase_request_text':'코끼리 키링 하나 살까?'}
    assert attach_destination_catalog(ctx)['products']==[]


def test_named_and_broad_purchase_have_different_alternatives():
    from langchain_core.messages import HumanMessage
    import test_purchase_advisor as pa
    named=pa.advise()
    assert {c['name'] for c in named['candidates']}=={'휴족시간 18매입'}
    broad=pa.advise(messages=[HumanMessage(content='다리 케어 용품을 비교해서 추천해줘')])
    assert {c['name'] for c in broad['candidates']}=={'휴족시간 18매입','샤론파스 40매입'}


def test_legacy_primary_shortfall_matches_display():
    payload=purchase_view_data({'request_type':'purchase_consultation','context_data':{},
        'draft_proposal':{'decision':'recommend','recommended':{'name':'휴족시간 18매입','price':932,'currency':'JPY','quantity':1}}})
    assert payload['selection']['shortfalls'][0]['available']==1


def test_actual_node_keyring_cannot_be_heat_recommendation():
    from langchain_core.messages import HumanMessage
    import test_purchase_advisor as pa
    ctx=pa.demo_context()
    ctx['trip'].update(destination='태국 방콕',currency='THB',budget=20000)
    ctx['spending']['trip_spent']=3500
    ctx['products']=catalog_for('bangkok')
    intent=dict(pa.INTENT,item='코끼리 키링',category='기념품',relevant_product_ids=[],usage_driver='one_time')
    proposal=pa.advise(ctx,intent=intent,messages=[HumanMessage(content='코끼리 키링 하나 살까?')])
    assert proposal['candidates']==[]
    assert proposal['recommended'] is None


def test_over_budget_mist_does_not_fall_back_to_unrelated_wipes():
    from langchain_core.messages import HumanMessage
    import test_purchase_advisor as pa
    ctx=pa.demo_context();ctx['trip'].update(destination='방콕',currency='THB',budget=50)
    ctx['spending']['trip_spent']=0;ctx['products']=catalog_for('bangkok')
    intent=dict(pa.INTENT,item='쿨링 미스트',relevant_product_ids=[p['id'] for p in ctx['products']],usage_driver='one_time')
    proposal=pa.advise(ctx,intent=intent,messages=[HumanMessage(content='쿨링 미스트 추천해줘')])
    assert proposal['decision']=='hold'
    assert {p['comparison_group'] for p in proposal['candidates']}=={'heat_cooling_mist'}
