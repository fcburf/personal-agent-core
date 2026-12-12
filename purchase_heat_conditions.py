"""Apply only user-stated possessions and use needs; no invented weather/stock."""
from copy import deepcopy
import re

def apply_heat_conditions(products,message,context):
    text=re.sub(r'\s+','',str(message)).lower()
    result=[]
    owned_words={'heat_sunscreen':['선크림','썬크림'],'heat_water':['물','생수','식수'],
                 'heat_wipes':['물티슈'],'heat_cooling_mist':['미스트','쿨링스프레이']}
    for original in products:
        p=deepcopy(original);g=p.get('comparison_group','')
        if not g.startswith('heat_'):
            result.append(p);continue
        checks=list(p.get('confirmation_checks') or [])
        blocks=list(p.get('purchase_blocks') or [])
        for word in owned_words[g]:
            if re.search(re.escape(word)+r'(?:은|는|이|가|도)?(?:이미)?(?:충분히)?(?:있어|있고|있음|있다|챙겼|챙겨왔|가지고있)',text):
                blocks.append('사용자가 같은 목적 물품을 이미 보유한다고 말함')
        if g in ((context.get('purchase_preferences') or {}).get('already_owned_groups') or []):
            blocks.append('동일 목적 물품 보유')
        p['purchase_checks']=checks;p['purchase_blocks']=blocks
        result.append(p)
    return result
