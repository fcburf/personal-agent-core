"""Run in the existing project after copying the patch. No API calls."""
from purchase_recommendations import select_recommendations
rows=[{'id':'A','name':'Cooling','price':10,'currency':'JPY','comparison_group':'cooling_sheet'},
      {'id':'M1','name':'Ball','price':790,'currency':'JPY','comparison_group':'manual_ball'},
      {'id':'M2','name':'Stick','price':790,'currency':'JPY','comparison_group':'manual_stick'},
      {'id':'G1','name':'Air','price':5500,'currency':'JPY','comparison_group':'air_calf'}]
ctx={'products':rows}
def choose(message='',**kw):return select_recommendations(rows,ctx,message,**kw)
def ids(r):return [x['id'] for x in r['items']]
assert len(choose()['items'])==2
assert ids(choose(preferred_id='G1',ranked_ids=['G1','M2','A']))==['G1','M2']
assert len(choose('카테고리마다 하나씩 추천해줘')['items'])==4
assert len(choose('카테고리별로 추천해줘')['items'])==4
assert len(choose('카테고리마다 하나씩 말고 전체 2개')['items'])==2
assert len(choose('카테고리 상관없이 2개')['items'])==2
assert len(choose('one per category')['items'])==4
assert len(choose('not each category, just two overall')['items'])==2
assert len(select_recommendations(rows[:1],ctx)['items'])==1
assert select_recommendations([],ctx)['items']==[]
blocked=[dict(r,selectable=False) for r in rows]
assert select_recommendations(blocked,ctx)['items']==[]
assert len(select_recommendations([dict(rows[0],purchase_blocks=['incompatible'])]+rows[1:],ctx)['items'])==2
# Same SKU is not a second product from another store.
a=dict(rows[0],sku='same');b=dict(rows[0],id='store2',sku='same')
assert len(select_recommendations([a,b],{'products':[a,b]})['items'])==1
# Two from one category are allowed even when several categories are relevant.
a=dict(rows[0],sku='one');b=dict(rows[0],id='B',name='Other cooling',sku='two')
r=select_recommendations([a,b]+rows[1:],{'products':[a,b]+rows[1:]},ranked_ids=['A','B'])
assert ids(r)==['A','B']
print('PASS: 14 global-top-two / explicit-category / ordering / eligibility / dedup checks. No API calls.')
