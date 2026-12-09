import json
from pathlib import Path
from purchase_candidate_filter import candidate_pool
ROOT=Path(__file__).resolve().parent
products=json.loads((ROOT/'osaka_care_products.json').read_text(encoding='utf-8'))
def ids(message,intent=()):return {p['id'] for p in candidate_pool(message,products,intent)}
# General phrases retain the normal model relevance path, without blanking catalog data.
assert ids('오늘 상태를 보고 괜찮은 물건 추천해줘')=={p['id'] for p in products}
assert ids('오늘 상태를 보고 괜찮은 물건 추천해줘',['M1','M3'])=={'M1','M3'}
assert ids('여행에 도움이 될 만한 것 추천해줘',['A','B'])=={'A','B'}
assert ids('많이 돌아다녔어. 구매 상담해줘',['G1','M2'])=={'G1','M2'}
assert ids('다리가 아파. 구매 상품을 추천해줘')=={'A','B','C','G1','G2','M2','M3'}
assert ids('다리 아픈데 뭐 살까')=={'A','B','C','G1','G2','M2','M3'}
assert ids('발이 아파 추천해줘')=={'A','B','C','M1','M2'}
assert ids('종아리가 뻐근해')=={'A','B','C','G1','G2','M2','M3'}
# Details refine, rather than replace, the general flow.
assert ids('다리가 아파서 마사지볼 추천해줘',['A'])=={'M1'}
assert ids('다리가 아파 전동 마사지기 추천해줘',['A'])=={'G1','G2'}
assert ids('다리가 아파 냉각 시트 추천',['G1'])=={'A','B','C'}
assert ids('많이 걸었더니 발이 건조해졌어. 구매 추천해줘',['A'])=={'H1'}
assert ids('마사지 스틱 그리고 아이마스크',['A'])=={'M2','E1','E2'}
assert ids('마사지볼 말고 스틱',['M1'])=={'M2'}
assert ids('전동 말고 추천해줘',['M1','G1'])=={'M1'}
assert ids('눈이 피곤해서 쉬고 싶어',['A'])=={'E1','E2'}
assert ids('신발에 쓸려 물집 예방',['A'])=={'P1'}
assert ids('마사지류 추천',['A'])=={'G1','G2','M1','M2','M3'}
assert ids('휴족시간 18매',['A'])=={'B','C'}
assert ids('캐모마일향 아이마스크',['E1'])=={'E2'}
print('PASS: 20 broad-request and detailed-constraint checks.')
