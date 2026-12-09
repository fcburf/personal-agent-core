"""Purchase-only intent filtering, using the same eight purposes as the product UI.
No UI changes, network calls, model calls, or price-based relevance guesses.
"""
import re
import unicodedata

ALIASES = {'LION': ['라이온'], 'MUJI': ['무인양품', '무지'],
           'DOSHISHA': ['도시샤', '도시사'], 'Hisamitsu': ['히사미츠']}
PURPOSE_GROUPS = {
    'leg_cooling': {'cooling_sheet'},
    'foot_manual_care': {'manual_ball'},
    'leg_manual_care': {'manual_plate'},
    'leg_air_care': {'air_calf', 'air_calf_thigh'},
    'heel_moisturizing': {'heel_moisturizing'},
    'eye_relaxation': {'eye_warming'},
    'shoe_friction_prevention': {'friction_protection'},
    'manual_pressure_care': {'manual_stick'},
}
# Specific object names and paraphrases; spaces/case are normalized on both sides.
TYPE_WORDS = {
    'leg_cooling': ['다리 냉각', '냉각 시트', '냉각 패치', '쿨링', '쿨 패치', '쿨 시트',
                    '차가운 시트', '시원한 시트', '다리 열 식', '다리를 식', '열감',
                    'cooling', 'cold patch', 'cool down', 'cool my legs'],
    'foot_manual_care': ['발 수동 케어', '마사지볼', '마사지 공', '지압볼', '지압 공',
                         '발바닥 마사지', '발바닥 지압', '발로 굴', '발바닥에 굴',
                         '발밑에 굴', '발 아래 굴', '발바닥을 굴', '발바닥 문지',
                         'massage ball', 'foot roller', 'roll under my foot'],
    'leg_manual_care': ['종아리 수동 케어', '마사지 판', '마사지판', '플레이트', '괄사',
                        '종아리 문지', '종아리를 문지', '종아리에 문지',
                        'massage plate', 'gua sha', 'calf scraping'],
    'leg_air_care': ['전동', '공기압', '마사지기', '안마기', '자동 마사지', '자동 안마',
                     '압박 기기', '압박 마사지', '압박해', '압박하는', '조여주', '조여 주',
                     '주물러 주는 기계', 'electric', 'air compression', 'air massager',
                     'compression massager'],
    'heel_moisturizing': ['뒤꿈치 보습', '발 보습', '보습', '촉촉', '건조', '갈라', '각질',
                          'moistur', 'dry feet', 'dry foot', 'dry heel', 'cracked heel'],
    'eye_relaxation': ['눈 휴식', '눈을 쉬', '눈 좀 쉬', '눈 쉬', '눈이 피곤', '눈이 피로',
                       '눈 피로', '눈 피곤', '아이마스크', '눈 찜질', '눈 온찜질',
                       '눈을 따뜻', '스팀 안대', '수면 안대', 'eye mask', 'tired eyes',
                       'rest my eyes', 'warm my eyes', 'steam eye'],
    'shoe_friction_prevention': ['신발 마찰', '마찰', '물집', '쓸리', '쓸림', '쓸려', '쓸려서',
                                  '까져', '까졌', '까지는', '보호 패드', '보호패드',
                                  'blister', 'shoe rub', 'chafing', 'friction'],
    'manual_pressure_care': ['수동 지압 도구', '마사지 스틱', '스틱', '지압봉', '지압 봉',
                              '마사지 봉', '막대', '손으로 누르', '손으로 눌', '꾹꾹 누르',
                              '꾹꾹 눌', '지압 도구', 'massage stick', 'pressure stick'],
}
PURPOSE_GROUPS.update({key:{key} for key in ('rain_umbrella','rain_outerwear','rain_footwear','rain_bag_cover','rain_phone_pouch','rain_umbrella_storage','rain_drying_cloth')})

MANUAL_GROUPS = {'manual_ball', 'manual_plate', 'manual_stick'}
AIR_GROUPS = {'air_calf', 'air_calf_thigh'}
MASSAGE_GROUPS = MANUAL_GROUPS | AIR_GROUPS


def _compact(text):
    return re.sub(r'[^0-9a-z가-힣]', '', unicodedata.normalize('NFKC', str(text)).lower())


def _polarity(term, text):
    """Return positive/negative mentions, recognizing Korean exclusion and denial."""
    word, value = _compact(term), _compact(text)
    if not word:
        return False, False
    positive = negative = False
    for match in re.finditer(re.escape(word), value):
        tail = value[match.end():]
        negated = re.match(
            r'(?:(?:은|는|이|가|을|를|도|제품|용품))*'
            r'(?:말고|제외|빼고|빼줘|빼주세요|싫|필요없|원하지않|안원|아닌|아니라|하지않|하진않|지않|진않|안받|받고싶지않|받기싫|안하고|하고싶지않)',
            tail)
        if negated:
            negative = True
        else:
            positive = True
    return positive, negative


def _mentions(words, text):
    return any(_polarity(word, text)[0] for word in words)


def _classify_care_request(message):
    """Classify all eight UI purposes; explicit aims outrank general walking context."""
    goals, excluded_groups = set(), set()
    for purpose, words in TYPE_WORDS.items():
        if _mentions(words, message):
            goals.add(purpose)
        # Excluding a specific type excludes that type, not all travel-care products.
        if any(_polarity(word, message)[1] for word in words):
            excluded_groups.update(PURPOSE_GROUPS[purpose])
    goals = {p for p in goals if not PURPOSE_GROUPS[p].issubset(excluded_groups)}
    text = _compact(message)
    manual = _mentions(['수동', '직접 마사지', '손으로', '전기 없이', '전기 안 쓰',
                        '콘센트 없이', '전원 없이', 'manual', 'non electric'], message)
    if _mentions(['전기 없이', '전기 안 쓰', '콘센트 없이', '전원 없이', 'non electric'], message):
        excluded_groups.update(AIR_GROUPS)
    groups = set().union(*(PURPOSE_GROUPS[p] for p in goals)) if goals else set()
    massage = _mentions(['마사지', '안마', '주무르', 'massage', '지압'], message)
    if any(_polarity(w,message)[1] for w in ['마사지','massage','안마','지압']) and not massage:
        excluded_groups.update(MASSAGE_GROUPS)
    # A named desired action outranks a symptom-only moisturizing inference.
    if massage and 'heel_moisturizing' in goals and not _mentions(
            ['보습','보습제','촉촉하게','moistur'],message):
        goals.discard('heel_moisturizing');groups.discard('heel_moisturizing')
    # Named manual tools take precedence over the broad word "massage".
    if massage and not (groups & MASSAGE_GROUPS):
        massage_groups = set(MASSAGE_GROUPS)
        if _mentions(['발바닥', '발 수동', 'sole', 'under my foot'], message):
            massage_groups = {'manual_ball'}
        elif _mentions(['종아리', 'calf'], message) and manual:
            massage_groups = {'manual_plate'}
        elif _mentions(['지압'], message):
            massage_groups = set(MANUAL_GROUPS)
        groups |= massage_groups
    broad_care = False
    if not goals and not massage:
        discomfort = _mentions(['아파', '아프', '아픈', '아팠', '아픔', '아퍼', '쑤셔', '쑤시', '통증', '뻐근', '피곤', '피로', '뭉쳐', '뭉친', '힘들'], message)
        if re.search(r'안(?:아파|아프|피곤)|(?:통증|피로)(?:이|가|은|는)?없', text):
            discomfort = False
        leg = _mentions(['다리', '종아리', '허벅지', 'leg', 'calf'], message)
        foot = _mentions(['발이', '발을', '발바닥', '발목', '발아파', '발아프', 'feet', 'foot'], message)
        if discomfort and (leg or foot):
            broad_care = True
            # Compare relevant kinds separately; do not choose one kind just by price.
            groups = ({'cooling_sheet', 'manual_plate', 'manual_stick'} | AIR_GROUPS) if leg else {'cooling_sheet', 'manual_ball', 'manual_stick'}
    if manual:
        if not groups:
            groups = set(MANUAL_GROUPS)
        elif groups & MASSAGE_GROUPS:
            groups -= AIR_GROUPS
    # Avoid treating an eye/face moisturizing request as heel moisturizing.
    if 'heel_moisturizing' in goals and _mentions(['눈', '얼굴', '입술', '손'], message) \
            and not _mentions(['발', '뒤꿈치', 'feet', 'foot', 'heel'], message):
        groups.discard('heel_moisturizing')
        goals.add('unsupported_moisturizing_area')
    return {'purposes': sorted(goals), 'groups': groups - excluded_groups,
            'excluded_groups': excluded_groups, 'manual_only': manual,
            'recognized': bool(goals or massage or manual or excluded_groups or broad_care),
            'broad_care': broad_care, 'explicit_massage': massage}



RAIN_WORDS={
 'rain_outerwear':['우비','비옷','판초','레인코트','raincoat','poncho'],
 'rain_footwear':['신발이젖','신발젖','발이젖','양말이젖','양말젖','레인부츠','레인슈즈','장화','신발에물'],
 'rain_bag_cover':['가방커버','배낭커버','백팩커버','가방이젖','가방젖','가방안물','가방안에물','가방보호','가방방수','짐이젖','짐젖'],
 'rain_phone_pouch':['휴대폰이젖','휴대폰젖','휴대폰보호','폰방수','방수파우치','스마트폰방수','휴대폰방수'],
 'rain_umbrella_storage':['젖은우산','우산케이스','우산수납','우산넣','우산을넣','우산보관','우산을보관'],
 'rain_drying_cloth':['물기닦','물기를닦','손이젖','손젖','손수건','핸드타월','수건'],
}


def _classify_care_rain_request(message):
    care=_classify_care_request(message)
    text=_compact(message)
    rain_goals={key for key,words in RAIN_WORDS.items() if _mentions(words,message)}
    excluded={key for key,words in RAIN_WORDS.items() if any(_polarity(w,message)[1] for w in words)}
    storage='rain_umbrella_storage' in rain_goals
    umbrella=_mentions(['우산','umbrella'],message)
    # A wet umbrella to STORE is not a request to buy another umbrella.
    if umbrella and (not storage or any(w in text for w in ('새우산','우산도','우산이랑','우산하고','우산을구매'))):
        rain_goals.add('rain_umbrella')
    if any(_polarity(w,message)[1] for w in ('우산','umbrella')):excluded.add('rain_umbrella')
    hands_free=_mentions(['양손','손을비','두손','손에들기싫'],message)
    rain_weather=bool(re.search(r'비(?:가|는|도)?(?:많이|계속|또)?(?:오|와|내리|내려|올|온|예보)|우천|빗물|비대비',text) or re.search(r'\brain(?:ing|y)?\b',str(message),re.I))
    rain_specific=bool(rain_goals)
    if hands_free and (rain_weather or umbrella or rain_goals):
        rain_goals.add('rain_outerwear');excluded.add('rain_umbrella')
    if not rain_goals and (rain_weather or excluded):
        rain_goals={'rain_umbrella','rain_outerwear'}
    rain_goals-=excluded
    if not rain_specific and (care['purposes'] or care.get('explicit_massage')):
        # Detailed care request: rain may just be background context.
        return care
    if not rain_goals and not excluded:return care
    goals=set(rain_goals)
    care_explicit=bool(care['purposes'] or _mentions(['마사지','안마','지압','휴족','샤론'],message))
    if care['recognized'] and (care_explicit or not rain_specific):
        groups=set(care['groups'])|goals
        purposes=set(care['purposes'])|goals
    else:
        groups=goals;purposes=goals
    return dict(care,purposes=sorted(purposes),groups=groups,
                excluded_groups=set(care['excluded_groups'])|excluded,recognized=True)

def _title_terms(product):
    title = str(product.get('name') or '')
    ignored = {'마사지', '시트', '용품', '제품', '상품', '일반', '온라인', '레귤러'}
    return [t for t in re.findall(r'[0-9a-z가-힣-]+', title.lower())
            if len(_compact(t)) >= 2 and t not in ignored]


def _name_score(message, product):
    if str(product.get('comparison_group','')).startswith(('rain_','battery_')):
        # Generic words like '가방' must not suppress a compatible backpack cover.
        terms=[str(product.get('model') or ''),str(product.get('name') or '')]
        return sum(len(_compact(t)) for t in terms if t and _compact(t) in _compact(message))
    terms = _title_terms(product)
    if any(_polarity(t, message)[1] for t in terms):
        return -1
    score = sum(len(_compact(t)) for t in set(terms) if _polarity(t, message)[0])
    if _compact(product.get('name')) and _compact(product['name']) in _compact(message):
        score += 2 * len(_compact(product['name']))
    return score



def _qualifiers(message, products):
    """Never replace an explicitly requested scent/pack with a different one."""
    positive_scents = [w for w in ('무향', '캐모마일', 'unscented', 'chamomile') if _polarity(w, message)[0]]
    negative_scents = [w for w in ('무향', '캐모마일', 'unscented', 'chamomile') if _polarity(w, message)[1]]
    scent_aliases = {'unscented': '무향', 'chamomile': '캐모마일'}
    packs = re.findall(r'(?:휴족시간|샤론파스|시트)\s*(\d+)\s*매', str(message))
    packs += re.findall(r'(\d+)\s*매\s*(?:입|짜리)', str(message))
    result = []
    for product in products:
        name = _compact(product.get('name', ''))
        if product.get('comparison_group') == 'eye_warming':
            if positive_scents and not any(_compact(scent_aliases.get(w, w)) in name for w in positive_scents):
                continue
            if any(_compact(scent_aliases.get(w, w)) in name for w in negative_scents):
                continue
        if packs and product.get('comparison_group') in {'cooling_sheet', 'medicated_patch'}:
            if str(product.get('unit_count')) not in packs:
                continue
        result.append(product)
    return result

def candidate_pool(message, products, intent_ids=()):
    products = list(products)
    pool = []
    positive_brands = set()
    for product in products:
        brand = product.get('brand')
        terms = ([brand] + ALIASES.get(brand, [])) if brand else []
        if any(_polarity(term, message)[0] for term in terms):
            positive_brands.add(brand)
        if any(_polarity(term, message)[1] for term in terms):
            continue
        if _name_score(message, product) < 0:
            continue
        pool.append(product)
    if positive_brands:
        pool = [p for p in pool if p.get('brand') in positive_brands]
    pool = _qualifiers(message, pool)
    info = classify_request(message)
    structured = any(p.get('comparison_group') for p in products)
    if structured and info['recognized'] and (info['groups'] or info['purposes']):
        pool = [p for p in pool if p.get('comparison_group') in info['groups']]
        # Keep scent/model/pack preferences within EACH requested purpose.
        result = []
        for group in sorted({p.get('comparison_group') for p in pool}):
            group_rows = [p for p in pool if p.get('comparison_group') == group]
            best = max((_name_score(message, p) for p in group_rows), default=0)
            result.extend(p for p in group_rows if best == 0 or _name_score(message, p) == best)
        return result
    if structured:
        pool = [p for p in pool if p.get('comparison_group') not in info['excluded_groups']]
    scored = [(_name_score(message, p), p) for p in pool]
    best = max((score for score, _ in scored), default=0)
    if best > 0:
        return [p for score, p in scored if score == best]
    if positive_brands:
        return pool
    # No explicit product/purpose constraint: preserve the original model-based
    # relevance path instead of treating an unfamiliar phrasing as missing data.
    ids = {str(i) for i in intent_ids or []}
    return [p for p in pool if str(p.get('id')) in ids] or pool


def per_product_quantity(product, needed, planner):
    if product.get('purchase_quantity_mode')=='one_package' or product.get('reusable'):
        return {'quantity': 1, 'total_units': product.get('unit_count') or 1, 'overbuy': False}
    return planner(needed, product.get('unit_count') or 1)


BATTERY_GROUPS={'battery_usb_c','battery_lightning','battery_wireless','battery_hybrid',
                'battery_ac_charger','battery_usb_c_cable','battery_lightning_cable'}
PURPOSE_GROUPS.update({key:{key} for key in BATTERY_GROUPS})


def classify_request(message):
    base=_classify_care_rain_request(message)
    text=_compact(message)
    portable=_mentions(['보조배터리','배터리가없','배터리없','배터리가부족','배터리부족',
                        '배터리가다됐','배터리다됐','배터리다닳','배터리가다닳','배터리얼마안',
                        '배터리가얼마안','방전','휴대폰충전해야','폰충전해야','충전해야해','power bank','low battery','battery is low'],message)
    cable=_mentions(['케이블추천','케이블만','충전선추천','충전선을잃','케이블을잃',
                     '케이블잃','케이블이없','케이블없','충전선이없','충전선없','charging cable'],message)
    if '배터리' in text and re.search(r'\d+%',str(message)):portable=True
    if cable and any(w in text for w in ['보조배터리는있','보조배터리있','보조배터리가있']):portable=False
    cable_free=_mentions(['케이블없이','케이블이없어도','선없이','cable free'],message)
    charger=_mentions(['충전기','wall charger'],message)
    wireless=_mentions(['무선충전','무선보조배터리','자석식충전','맥세이프','maggo','qi2'],message)
    hybrid=_mentions(['겸용보조배터리','콘센트겸용','퓨전','fusion','하이브리드충전'],message)
    # Recognize the domain even when the user does not use a fixed shortage phrase.
    battery_domain=_mentions(['배터리','밧데리','밧테리','베터리','battery','충전용품'],message)
    phone_power=bool(re.search(r'(?:휴대폰|핸드폰|스마트폰|폰).{0,12}(?:꺼질|꺼지|충전|방전)',text))
    if (battery_domain or phone_power) and not (cable or charger or wireless or hybrid):portable=True
    if battery_domain and charger and not cable and any(w in text for w in ['떨어','부족','없','방전','꺼질','남았','남아']):portable=True
    if not (portable or cable or charger or wireless or hybrid):return base
    explicit_care=bool(base.get('purposes') or base.get('explicit_massage'))
    also_battery=any(w in text for w in ['보조배터리도','충전기도','케이블도','배터리도추천'])
    if explicit_care and not also_battery and not any(str(g).startswith('rain_') for g in base['groups']):return base
    lightning=_mentions(['라이트닝','lightning'],message)
    if hybrid:groups={'battery_hybrid'}
    elif wireless:groups={'battery_wireless'}
    elif cable and not cable_free and not portable:groups={'battery_usb_c_cable','battery_lightning_cable'}
    elif portable or cable_free:groups={'battery_usb_c','battery_lightning'}
    else:groups={'battery_ac_charger'}
    # Background rain alone must not dilute a specific battery request.
    explicit_rain=any(_mentions(words,message) for words in RAIN_WORDS.values()) or _mentions(['우산'],message)
    if explicit_rain or (explicit_care and also_battery):groups |= base['groups']
    return dict(base,groups=groups,purposes=sorted(groups),recognized=True,broad_care=False)

# Bangkok heat scenario extends the existing classifier; Osaka branches stay intact.
HEAT_WORDS={
 'heat_cooling_mist':['쿨링 미스트','쿨링 스프레이','바디 미스트','스네이크','snake brand','cooling mist','몸을 시원하게','몸이 시원'],
 'heat_sunscreen':['선크림','썬크림','자외선','햇빛 차단','햇볕 차단','sunscreen','srichand'],
 'heat_wipes':['물티슈','젖은 티슈','땀을 닦','땀 닦','땀닦','땀을닦','끈적','바비마일드','babi mild','wet wipes'],
 'heat_water':['생수','식수','마실 물','마실물','물 마시','목말','목이 말','목이말','갈증','남팁','namthip','drinking water','thirsty'],
}
PURPOSE_GROUPS.update({k:{k} for k in HEAT_WORDS})
ALIASES.update({'Snake Brand':['스네이크','스네이크브랜드','스네이크 브랜드'],
                'SRICHAND':['시찬','스리찬','스리찬드'],'Babi Mild':['바비마일드','바비 마일드'],
                'Namthip':['남팁','남티프']})
_classify_existing_request=classify_request

def classify_request(message):
    base=_classify_existing_request(message)
    goals={g for g,words in HEAT_WORDS.items() if _mentions(words,message)}
    excluded={g for g,words in HEAT_WORDS.items() if any(_polarity(w,message)[1] for w in words)}
    text=_compact(message)
    heat=_mentions(['더워','덥다','더운','덥고','더위','무더','햇볕','햇빛','땀이','땀이나','hot weather','sweating','heat protection'],message)
    if not goals and not heat and not excluded:return base
    # "다리 냉각" or battery problems should not become Bangkok heat by one background word.
    if not goals and base.get('recognized') and not base.get('broad_care'):return base
    groups=goals or set(HEAT_WORDS)
    # A broad "더워 땀이 나" leaves several alternatives; concrete "닦고 싶다" narrows it.
    if heat and goals=={'heat_wipes'} and not _mentions(['물티슈','땀을닦','땀닦','wet wipes'],message):groups=set(HEAT_WORDS)
    groups-=excluded
    return dict(base,groups=groups,purposes=sorted(groups),excluded_groups=set(base['excluded_groups'])|excluded,
                recognized=True,broad_care=False,heat_scenario=True)
