"""구매·지출 담당: 최신 제공 환율로 상품 가격을 비교하는 Gemini 도구.

직접 테스트 (표준 라이브러리만 필요):
    python price_compare_tool.py
팀의 config.py / requirements.txt가 있는 폴더에서 Gemini 호출:
    python price_compare_tool.py --gemini

팀 코드 연결:
    from price_compare_tool import compare_prices
    model = llm_large.bind_tools([compare_prices])

bind_tools만으로 함수가 실행되지는 않습니다. 아래 ask_gemini()는
도구 호출 → Python 실행 → ToolMessage 전달 → Gemini 답변까지 처리합니다.

상품 price는 한 포장 가격, unit_count는 한 포장 매수/개수입니다.
같은 종류·품질·단위인 상품을 비교하세요. 상품 가격은 별도 입력이며 검색하지 않습니다.
API 환율은 초 단위 실시간 시세가 아닌 최신 제공 기준환율입니다.
"""
import argparse
from datetime import date, datetime, timezone
from decimal import Decimal, InvalidOperation, ROUND_CEILING, ROUND_HALF_UP
import json
import re
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

API_ROOT = 'https://api.frankfurter.dev/v2/rate'


def _currency(value):
    value = str(value).strip().upper()
    if not re.fullmatch(r'[A-Z]{3}', value):
        raise ValueError('통화는 KRW, JPY, USD 같은 3자리 코드를 입력하세요.')
    return value


def _number(value, label, positive=False, integer=False):
    if isinstance(value, bool):
        raise ValueError(f'{label}: 숫자를 입력하세요.')
    try:
        n = Decimal(str(value))
    except (InvalidOperation, TypeError, ValueError):
        raise ValueError(f'{label}: 숫자를 입력하세요.') from None
    if not n.is_finite() or n < 0 or (positive and n == 0):
        raise ValueError(f'{label}: 유효한 양수를 입력하세요 (비용은 0 허용).')
    if integer and n != n.to_integral_value():
        raise ValueError(f'{label}: 정수를 입력하세요.')
    return n


def _latest_rate(base, quote):
    if base == quote:
        return {'rate': Decimal(1), 'rate_date': None, 'source_url': None}
    url = f'{API_ROOT}/{base.lower()}/{quote.lower()}'
    request = Request(url, headers={'Accept': 'application/json', 'User-Agent': 'PurchaseAssistant/1.0'})
    with urlopen(request, timeout=10) as response:
        data = json.load(response, parse_float=Decimal)
    if str(data['base']).upper() != base or str(data['quote']).upper() != quote:
        raise ValueError('환율 API의 응답 통화가 요청과 다릅니다.')
    rate_date = date.fromisoformat(data['date']).isoformat()
    return {'rate': _number(data['rate'], '환율', positive=True),
            'rate_date': rate_date, 'source_url': url}


def _display(n):
    return float(n.quantize(Decimal('0.01'), rounding=ROUND_HALF_UP))


def compare_prices(products: list[dict], target_currency: str = 'KRW', needed_units: int = 1) -> dict:
    """최신 제공 환율로 같은 종류 상품의 가격을 비교한다. 환율은 호출마다 조회한다.

    Args:
        products: 비교할 상품 2개 이상. 각 dict에는 name(상품·판매처명), price(포장 가격),
            currency(KRW/JPY 등), unit_count(포장 개수)가 필요하다.
            선택값 extra_cost는 배송비·세금 등 추가 비용 합계(상품과 같은 통화,
            해당 상품 필요 포장 수 전체의 주문 비용). 생략하면 0이며 미반영으로 표시한다.
        target_currency: 비교 기준 통화. 원화는 KRW, 여행 예산 비교는 JPY 등.
        needed_units: 실제 필요한 개수/매수. 포장을 올림 계산해 필요량 구매 비용도 비교한다.

    Returns:
        ok, 환율·기준일, 환산 가격표, 개당/필요량 기준 최저가 상품.
        조회 실패 시 ok=False와 오류를 반환하며 가상 환율로 대체하지 않는다.
    """
    try:
        target = _currency(target_currency)
        needed = _number(needed_units, '필요 개수', positive=True, integer=True)
        if not isinstance(products, list) or not 2 <= len(products) <= 20:
            raise ValueError('비교할 상품을 2~20개 입력하세요.')
        parsed = []
        for index, p in enumerate(products):
            if not isinstance(p, dict) or not str(p.get('name', '')).strip():
                raise ValueError('각 상품의 name을 입력하세요.')
            parsed.append((index, str(p['name']), _number(p['price'], '가격'),
                           _currency(p['currency']), _number(p['unit_count'], '포장 개수', True, True),
                           _number(p.get('extra_cost', 0), '추가 비용'), 'extra_cost' in p))
        # 한 번의 비교에서는 동일 통화 환율을 한 번만 읽어 모든 상품에 적용합니다.
        rates = {cur: _latest_rate(cur, target) for cur in sorted({p[3] for p in parsed})}
        rows, exact = [], []
        for index, name, price, cur, units, extra, extra_known in parsed:
            rate = rates[cur]['rate']
            packs = int((needed / units).to_integral_value(rounding=ROUND_CEILING))
            total = (price * packs + extra) * rate
            unit = price * rate / units
            exact.append((index, unit, total))
            rows.append({'index': index, 'name': name, 'original_price': float(price),
                         'original_currency': cur, 'unit_count': int(units),
                         'converted_pack_price': _display(price * rate),
                         'converted_unit_price': _display(unit),
                         'packs_needed': packs, 'units_purchased': packs * int(units),
                         'converted_purchase_total': _display(total),
                         'extra_cost_included': extra_known})
        min_unit = min(p[1] for p in exact)
        min_total = min(p[2] for p in exact)
        return {'ok': True, 'target_currency': target, 'needed_units': int(needed),
                'retrieved_at_utc': datetime.now(timezone.utc).isoformat(),
                'rate_type': 'latest_reference_rate',
                'rates': {cur: {**r, 'rate': float(r['rate'])} for cur, r in rates.items()},
                'products': rows,
                'cheapest_per_unit': [rows[i]['name'] for i, unit, total in exact if unit == min_unit],
                'cheapest_for_needed_units': [rows[i]['name'] for i, unit, total in exact if total == min_total],
                'notes': ['같은 종류·품질·단위의 상품끼리 비교해야 합니다.',
                          '개당 가격은 상품 가격 기준, 필요량 총액은 입력한 추가 비용까지 포함합니다.',
                          'extra_cost 미입력 시 배송비·세금·결제 수수료는 미반영입니다.',
                          '환율 기준일을 확인하세요. 실제 결제 환율·청구액과 다를 수 있습니다.']}
    except (ValueError, KeyError, TypeError, OSError, HTTPError, URLError, InvalidOperation) as exc:
        return {'ok': False, 'error': f'{type(exc).__name__}: {exc}',
                'message': '가격 비교를 완료하지 못했습니다. 입력값·인터넷 연결을 확인하세요. 환율을 추정하지 않았습니다.'}


def ask_gemini(llm, question: str) -> str:
    """팀의 ChatGoogleGenerativeAI 객체를 받아 도구 실행까지 처리한다. DB 쓰기 없음."""
    from langchain_core.messages import HumanMessage, SystemMessage, ToolMessage
    model = llm.bind_tools([compare_prices])
    messages = [SystemMessage(content=(
        '통화가 다른 상품 가격 비교는 반드시 compare_prices 도구를 사용하세요. '
        '주어진 상품 가격만 사용하고 부족한 가격·매수는 사용자에게 물으세요. '
        '실패하면 환율이나 결과를 만들어 내지 마세요. 최신 기준환율의 기준일과 '
        '총액·개당 최저가를 구분하고 비용 미반영 여부를 한국어로 설명하세요.')), HumanMessage(content=question)]
    for _ in range(4):
        response = model.invoke(messages)
        messages.append(response)
        if not response.tool_calls:
            return response.content
        for call in response.tool_calls:
            result = (compare_prices(**call['args']) if call['name'] == 'compare_prices'
                      else {'ok': False, 'error': '지원하지 않는 도구입니다.'})
            messages.append(ToolMessage(content=json.dumps(result, ensure_ascii=False), tool_call_id=call['id']))
    raise RuntimeError('도구 호출 횟수를 초과했습니다.')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description='환율 가격 비교 / --gemini로 팀 Gemini 연결')
    parser.add_argument('--gemini', action='store_true')
    args = parser.parse_args()
    # 아래 상품 가격은 실행 확인용 가상 값입니다.
    demo = [{'name': '한국 판매처 6매 (더미)', 'price': 4500, 'currency': 'KRW', 'unit_count': 6},
            {'name': '일본 판매처 18매 (더미)', 'price': 932, 'currency': 'JPY', 'unit_count': 18}]
    if args.gemini:
        from config import llm_large
        print(ask_gemini(llm_large, f'다음 상품 중 4매가 필요할 때 어디가 더 싸? 원화로 비교해줘. {json.dumps(demo, ensure_ascii=False)}'))
    else:
        result = compare_prices(demo, 'KRW', 4)
        print(json.dumps(result, ensure_ascii=False, indent=2))
        raise SystemExit(0 if result['ok'] else 1)
