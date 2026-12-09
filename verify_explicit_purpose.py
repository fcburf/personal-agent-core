"""Run in existing project. No API calls."""
from pathlib import Path
import json
from purchase_candidate_filter import candidate_pool,MASSAGE_GROUPS
from purchase_recommendations import select_recommendations
ROOT=Path(__file__).resolve().parent
care=json.loads((ROOT/'osaka_care_products.json').read_text(encoding='utf-8'))
rain=json.loads((ROOT/'rain_products.json').read_text(encoding='utf-8'))
products=care+rain
cases=[
 ('마사지를 받고 싶어',MASSAGE_GROUPS),
 ('다리가 아파서 마사지를 받고 싶어',MASSAGE_GROUPS),
 ('비가 오는데 마사지를 받고 싶어',MASSAGE_GROUPS),
 ('다리가 건조하지만 마사지를 받고 싶어',MASSAGE_GROUPS),
 ('마사지 말고 보습하고 싶어',{'heel_moisturizing'}),
 ('전동 말고 마사지만 추천해줘',{'manual_ball','manual_plate','manual_stick'}),
 ('마사지볼로 마사지하고 싶어',{'manual_ball'}),
 ('눈을 쉬게 하고 싶어 아이마스크 추천',{'eye_warming'}),
 ('보습하고 싶어',{'heel_moisturizing'}),
 ('냉각 시트 추천해줘',{'cooling_sheet'}),
 ('마사지를 받고 싶어 우산도 추천해줘',MASSAGE_GROUPS|{'rain_umbrella'}),
 ('마사지랑 보습도 추천해줘',MASSAGE_GROUPS|{'heel_moisturizing'}),
]
for message,expected in cases:
 pool=candidate_pool(message,products,['A','B'])
 actual={p['comparison_group'] for p in pool}
 assert actual==expected,(message,actual,expected)
 rows=[dict(p,selectable=True,within_budget=True) for p in products]
 # Even an unrelated model preference cannot escape explicit purpose filtering.
 selected=select_recommendations(rows,{'products':products},message,preferred_id='A',ranked_ids=['A','OSAKA_RAIN_R01','G1','M1'])['items']
 assert len(selected)<=2
 assert all(p['comparison_group'] in expected for p in selected),(message,selected)
print('PASS: 12 explicit-purpose filter + final recommendation boundary cases. No API calls.')
