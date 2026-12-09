import json
from pathlib import Path
from purchase_recommendations import select_recommendations
from purchase_candidate_filter import candidate_pool

ROOT=Path(__file__).resolve().parent
catalog=json.loads((ROOT/'osaka_care_products.json').read_text(encoding='utf-8'))
ctx={'products':catalog,'purchase_data_detail':{'catalog_products':catalog}}
def rows(message):
    return [dict(p,selectable=True,within_budget=True,quantity=1,total_price=p['price'],
                 total_in_trip_currency=None) for p in candidate_pool(message,catalog)]

def run(message):return select_recommendations(rows(message),ctx,message)
a=run('冷却') # unrecognized query must not fabricate a recommendation
assert not a['items']
a=run('냉각 시트 추천')
assert a['category_count']==1 and len(a['items'])==2
assert {p['id'] for p in a['items']}=={'A','B'} # B and C are same product, different vendors
assert a['per_category']==2
b=run('마사지류 추천')
assert b['category_count']==4 and len(b['items'])==4
assert len({p['recommendation_purpose'] for p in b['items']})==4
assert len([p for p in b['items'] if p['recommendation_purpose']=='leg_air_care'])==1
c=run('전동 마사지기 추천')
assert c['category_count']==1 and len(c['items'])==2
assert {p['id'] for p in c['items']}=={'G1','G2'}
d=run('발이 건조해 보습 추천')
assert len(d['items'])==1 and d['shortfalls'][0]['available']==1
assert d['items'][0]['id']=='H1'
e=run('마사지볼 그리고 아이마스크 추천')
assert e['category_count']==2 and len(e['items'])==1 and e['items'][0]['id']=='M1'
assert any(s['purpose']=='eye_relaxation' and s['available']==0 for s in e['shortfalls'])
f=select_recommendations([dict(p,within_budget=False) for p in rows('냉각 시트')],ctx,'냉각 시트')
assert not f['items']
g=select_recommendations(rows('냉각 시트'),ctx,'냉각 시트',preferred_id='B')
assert g['items'][0]['id']=='B' and len(g['items'])==2
h=run('스틱과 마사지 플레이트 추천')
assert len(h['items'])==2 and h['category_count']==2
print('PASS: 9 selection cases: single/multiple purposes, deduplication, preference, price/budget exclusion and shortages.')
