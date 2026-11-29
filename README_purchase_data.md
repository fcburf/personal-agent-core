# 구매·지출 데이터 — 오사카 2박 3일 시연

담당: 성예정

여행 일정과 연결해 구매 상담에 필요한 구매 이력·예산·상품 후보를 제공한다.
환율을 이용한 가격 비교, 상품의 한정성·출처 조회, 필요 수량에 따른 비용 비교를 지원한다.
최종 구매 권유·반려·추천 문구는 구매 에이전트가 담당한다.

## 1. 파일 구성

아래 파일을 팀 프로젝트의 `config.py`, `categories.py`와 같은 폴더에 둔다.
기존 팀 `README.md`는 유지하고 이 문서를 `README_purchase_data.md`로 추가한다.

| 파일 | 역할 |
|---|---|
| `purchase_data_service.py` | 오사카 더미 구매 이력 9건, 예산, 비교 상품 2개, 지출 집계 생성 |
| `price_compare_tool.py` | 최신 제공 환율 조회 및 통화가 다른 상품의 가격 비교 |
| `shopping_demo.py` | 상품 후보 조회·비교와 Gemini 검색 시연 |
| `products.json` | 비교에 사용하는 상품 후보 38개 및 출처·가격·한정성 메타데이터 |
| `purchase_examples.csv` | 같은 38개 후보를 Excel에서 확인하기 위한 목록 |
| `categories.py` | 팀 공용 카테고리·정규화 함수. 기존 파일 사용 |
| `config.py` | 팀에서 사용하는 Gemini 객체와 모델 설정. 기존 파일 사용 |

`purchase_examples.csv`는 Excel에서 열 수 있는 UTF-8 BOM CSV이며 `.xlsx` 파일은 아니다.
실행 코드는 CSV가 아닌 `products.json`을 읽는다. CSV만 수정하면 실행 데이터에 반영되지 않는다.

## 2. 실행 환경

- Python 3.9 이상. 전체 팀 프로젝트는 기존 README의 Python 버전을 우선한다.
- 구매 더미 생성과 오프라인 상품 비교는 Python 표준 라이브러리만 사용한다.
- 환율 비교는 인터넷 연결이 필요하며 별도 환율 API 키는 필요하지 않다.
- Gemini 연동은 팀의 `requirements.txt`, API 키와 사용 가능한 모델이 필요하다.

팀 프로젝트 폴더에서 Anaconda Prompt로 실행한다.

```bat
cd /d "실제 프로젝트 폴더 경로"
```

Gemini 기능을 실행할 환경에는 팀의 기존 의존성을 설치한다.

```bat
python -m pip install -r requirements.txt
```

## 3. 오사카 구매·지출 더미 생성

```bat
python purchase_data_service.py
```

기본 기준일은 `2026-11-30`, 여행 2일차다. 여행 기간은 11월 29일~12월 1일로 가정한다.

| 항목 | 시연 값 |
|---|---:|
| 현지 지출 예산 | 60,000 JPY |
| 여행 중 사용액 | 12,800 JPY |
| 남은 현지 예산 | 47,200 JPY |
| 구매 이력 | 9건 |
| 비교 상품 | A: 6매 400엔 / B: 18매 932엔 |

항공·숙박은 위 현지 예산에서 제외한다. 가격·상품 구성은 이 모듈의 시연 가정이다.
여행 전 구매도 모두 JPY로 가정했으며 실제 원화 구매를 환산한 기록이 아니다.
과거 휴족시간 구매 이력이 있지만 현재 잔여량은 미확인이므로 보유 수량을 추정하지 않는다.

기준일 변경:

```bat
python purchase_data_service.py --today 2026-12-01
```

이 옵션은 기준일을 항상 여행 2일차로 잡아 여행 전체를 이동한다.
고정된 여행에서 날짜만 하루 진행하는 기능은 아니다.

결과:

- `output/osaka_demo/purchase_context.json`
- `output/osaka_demo/purchase_history.csv`

집계 기준:

- `weekly_total`: 기준일 포함 최근 7일
- `monthly_total`, `by_category`: 기준일이 속한 달
- `trip_spent`: 이번 여행 시작일부터 기준일까지

### 맥락 수집 함수 연결

```python
from purchase_data_service import build_purchase_data

data = build_purchase_data(context_data['today'])
context_data['trip'].update(data['trip_budget'])
context_data['spending'] = data['spending']
context_data['products'] = data['products']
```

`trip_budget`은 함수 반환값의 묶음이며 새로운 State 필드가 아니다.
공유 State에는 기존 형식대로 `context_data.trip.budget`, `context_data.trip.currency`를 사용한다.
위 예시는 오사카 더미 연결용이며 실제 여행 정보에 무조건 덮어쓰지 않는다.

기존에 제공한 `osaka_purchase_demo.zip`의 `graph_core.py`는
`build_dummy_context()`에서 `apply_purchase_data()`를 호출하도록 연결돼 있다.
팀 최신 그래프에 반영할 때는 해당 연결 부분만 검토하고 최신 파일 전체를 예전 사본으로 교체하지 않는다.
단독 데이터 스크립트는 일정을 생성하지 않는다. 일정·날씨·컨디션은 다른 담당의 맥락을 사용한다.

## 4. 환율을 적용한 가격 비교

```bat
python price_compare_tool.py
```

위 명령은 가상 상품 가격과 실제 조회 환율로 비교한다.
가격 자체를 웹에서 찾는 기능은 아니므로 상품 가격·통화·포장 개수를 입력해야 한다.

```python
from price_compare_tool import compare_prices

products = [
    {'name': '한국 판매처 6매', 'price': 4500, 'currency': 'KRW', 'unit_count': 6},
    {'name': '일본 판매처 18매', 'price': 932, 'currency': 'JPY', 'unit_count': 18},
]
result = compare_prices(products, target_currency='KRW', needed_units=4)
```

두 판매 가격은 사용법 설명을 위한 가상 값이다.

| 입력·출력 | 의미 |
|---|---|
| `price` | 한 포장 판매 가격 |
| `currency` | `KRW`, `JPY` 등 원래 통화 |
| `unit_count` | 한 포장의 개수·매수 |
| `needed_units` | 실제 필요한 개수·매수 |
| `extra_cost` | 선택 입력. 필요한 전체 포장 주문의 추가 비용 합계. 해당 상품과 같은 통화 |
| `rates` | 적용 환율, 환율 기준일, 출처 URL |
| `retrieved_at_utc` | 조회 시각. 환율 발표 시각과 구분 |
| `cheapest_per_unit` | 상품 가격 기준 개당 최저가 후보. 동률이면 여러 개 |
| `cheapest_for_needed_units` | 필요 포장 수와 입력한 추가 비용을 반영한 최저 총액 후보 |

필요 포장 수는 `올림(필요 개수 / 포장 개수)`로 계산한다.
개당 저렴한 대용량 상품이 실제 필요한 수량 구매 시에는 더 비쌀 수 있으므로 두 결과를 구분한다.
JPY끼리만 비교하면 환율 변환 없이 비용 비교가 가능하다.

환율 출처는 [Frankfurter API](https://frankfurter.dev/)다.
매 함수 호출 시 최신 제공 기준환율을 조회하며 같은 비교 안에서는 통화별로 동일 환율을 사용한다.
초 단위 실시간 시세나 실제 카드 결제 환율은 아니다. 기준일과 조회 시각을 함께 표시한다.
조회 실패 시 `ok=False`를 반환하고 임의의 고정 환율로 대체하지 않는다.
추가 비용을 입력하지 않으면 배송비·세금·결제 수수료는 비교에 반영되지 않는다.
기존 구매 내역의 실제 결제 금액은 수정하지 않는다.

### Gemini가 함수를 실행하도록 연결

`config.py`가 있는 폴더에서 실행:

```bat
python price_compare_tool.py --gemini
```

팀 코드에서 호출:

```python
from config import llm_large
from price_compare_tool import ask_gemini

answer = ask_gemini(
    llm_large,
    '한국 상품은 6매 4500원, 일본 상품은 18매 932엔이다. 4매가 필요할 때 원화로 비교해줘.'
)
```

`ask_gemini()`가 도구 등록, 모델의 도구 호출 요청, Python 함수 실행,
`ToolMessage` 결과 전달, 최종 답변 생성을 처리한다.
`bind_tools()`만 호출하는 경우에는 실행 처리를 별도로 연결해야 한다.

## 5. 구매 후보 목록과 비교 시연

```bat
python shopping_demo.py
```

결과는 `output/demo_result.json`에 저장된다.

| 시연 | 내용 |
|---|---|
| `walking` | 휴족시간 6매·18매를 4매 필요 기준으로 비교 |
| `souvenir_real` | 일반 파워업 밴드와 5주년 한정 디자인 비교. 한정 디자인 가격은 미확인 |
| `souvenir_fictional` | 가상 한정 키링 2,200엔과 가상 일반 키링 900엔 비교 |

38개 후보는 출처 기반 실제 후보 6개, 가상 시연 2개, 추가 조사 아이디어 30개로 구성한다.
냉각 시트·마사지볼·다리 케어 기기·휴식용품·우산·우비·캐릭터 굿즈·지역 기념품·과자·뷰티 용품 등을 포함한다.
출처 기반 후보 중에도 가격을 확인하지 못한 항목이 있다.

### 데이터 구분

| 필드·값 | 해석 |
|---|---|
| `source=source_snapshot` | 출처를 조사해 기록한 후보. 모든 정보가 확인됐다는 의미는 아님 |
| `source=dummy` | 가상 상품·가격. 실제 판매 정보로 안내하지 않음 |
| `source=research_candidate` | 추가 조사 아이디어. 특정 SKU·가격·판매처 미확인 |
| `price=null` | 가격 미확인. 가격 비교·예산 계산에서 제외 |
| `checked_on` | 조사일. 판매자 가격 갱신일과 다름 |
| `limited_status=confirmed` | `limited_scope`에 적힌 범위의 한정 근거가 있음 |
| `limited_status=unknown` | 한정 여부 미확인. 일반 유통이라고도 단정하지 않음 |
| `limited_status=demo_only` | 가상 상품의 시연 설정 |
| `japan_exclusive=unknown` | 일본 독점 판매 여부 미확인 |
| `local_stock=unknown` | 현장 재고 미확인 |

일본 브랜드, 일본 내 판매, 파크 한정, 디자인 한정, 기간 한정을 서로 구분한다.
공식 온라인에서 판매하는 상품을 현장에서만 구매할 수 있다고 설명하지 않는다.
행사 기간을 상품 판매 기간으로 간주하지 않는다.
온라인 관측 가격은 오사카 매장 가격·현재 재고를 보장하지 않는다.

### 팀 구매 에이전트 연결

```python
from shopping_demo import get_purchase_candidates, compare_candidates

candidates = get_purchase_candidates('cooling_sheet')['products']
comparison = compare_candidates('cooling_sheet', needed_units=4, budget_jpy=47200)
context_data['products'] = [p for p in candidates if p['price'] is not None]
```

`compare_candidates()`는 JPY 전용 비교 함수다. 서로 다른 통화는 `compare_prices()`를 사용한다.
기능·개수 단위가 같은 후보끼리 `comparison_group`을 맞춘다.
다리 케어 기기와 냉각 시트는 다른 목적의 대안이므로 매당 단가로 동등 비교하지 않는다.
구매 에이전트는 한정 선호·보유 수량·남은 일정·예산을 종합해 판단한다.

`purchase_data_service.py`의 A/B는 전부 가상 가격이며,
`products.json`의 휴족시간 관측 가격과 서로 다른 데이터 세트다.
한 번의 시연에서는 사용할 상품 세트를 하나 선택하고, 같은 상품처럼 섞어 설명하지 않는다.

## 6. Gemini 검색으로 상품 추가 조사

```bat
python shopping_demo.py --search "USJ 한정 기념품과 저렴한 일반 디자인 대안" --model 실제팀모델명
```

`실제팀모델명`을 팀에서 사용 가능한 모델명으로 바꾼다.
검색은 `config.py`의 모델 객체를 사용하지 않고 Gemini REST API에 직접 요청한다.
Google Search grounding을 지원하는 모델과 해당 API 권한이 필요하다.
키는 환경변수 또는 같은 폴더의 `.env`에 설정한다. `.env` 로드에는 `python-dotenv`가 필요하다.

```dotenv
GEMINI_API_KEY=본인의_API_키
```

`GOOGLE_API_KEY`도 지원한다. 키를 코드에 직접 작성하거나 커밋하지 않는다.

검색 결과는 `output/search_result.json`에 저장된다.
상품명·가격·포장 수·판매처·한정 근거 조사를 요청하고, 응답의 grounding 정보를 함께 보존한다.
`search_evidence_present=False`이면 검색 출처가 확인되지 않은 응답이다.
검색 결과는 `verification_status=needs_review`인 조사 자료이며,
`products.json`·CSV·DB에 자동 반영되거나 검증된 상품으로 자동 승격되지 않는다.
출처 원문과 정확한 SKU를 확인한 후 카탈로그를 갱신한다.

## 7. 저장·역할 범위

- JSON·CSV 파일 출력 및 읽기만 수행한다. 기존 DB 행을 추가·수정·삭제하지 않는다.
- 여행 구매 이력, 상품 후보, 예산 및 가격 비교 결과를 구매 에이전트에 전달한다.
- 일정 생성·일정 조정·최종 구매 결정·만족도 입력·거절 이력 저장은 이 모듈의 구현 범위에 포함되지 않는다.
- Selenium 크롤링과 자동 구매는 포함하지 않는다.

공용 `purchase_history`에는 통화·여행 ID 열이 없으므로,
JPY 더미를 원화 이력과 섞어 저장하지 않도록 현재는 context_data와 파일로 전달한다.
DB 연동이 필요하면 팀과 통화·여행 구분 형식을 먼저 맞춘다.

## 8. 검증 현황

| 항목 | 결과 |
|---|---|
| 구매 데이터 실행, JSON·CSV 생성 | 확인 |
| 여행 지출 합계·월 경계 집계·더미 일정 유지 | 확인 |
| 기존 DB 테스트 | 4개 통과. 이전 오사카 데이터 작업 기준 |
| 실제 환율 API 조회 | 확인 |
| 환율 비교 계산·필요 포장 올림·동률·입력 검증·조회 실패 처리 | 확인 |
| 상품 시연 실행·공용 카테고리 일치·가격 미확인 제외·예산 초과 처리 | 확인 |
| 팀 API 키로 Gemini 도구 호출·검색 | 미검증 |
| 최신 팀 그래프 전체 통합 실행 | 미검증 |

팀 환경에서 Gemini 호출과 전체 기존 테스트를 추가 실행한 뒤 통합한다.
위 검증 기록은 제공한 파일 버전에 대한 것이며 최신 팀 브랜치 전체의 통과를 의미하지 않는다.

## 9. 브랜치 업로드

추가할 파일:

- `README_purchase_data.md`
- `purchase_data_service.py`
- `price_compare_tool.py`
- `shopping_demo.py`
- `products.json`
- `purchase_examples.csv`

`categories.py`는 팀 기존 파일을 그대로 사용한다.
`graph_core.py` 연결은 리드의 최신 변경분과 맞춰 필요한 부분만 반영한다.
키·토큰·개인 DB·개인 구매 내역은 업로드하지 않는다.

## 10. 자료 출처

상품 출처 URL은 `products.json`, `purchase_examples.csv`에 항목별로 기록했다.

- [Frankfurter 환율 API](https://frankfurter.dev/)
- [Gemini 함수 호출](https://ai.google.dev/gemini-api/docs/function-calling)
- [Gemini Google 검색 연결](https://ai.google.dev/gemini-api/docs/google-search)

상품 후보의 가격·한정 정보는 2026-11-29 조사 스냅샷이며 실행할 때 자동 갱신되지 않는다.
최신 조사는 Gemini 검색 기능으로 별도 수행한다.
