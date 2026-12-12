# 구매 통합 브랜치 검토 수정

기준: 전달받은 personal-agent-core-feat-purchase-integrated.zip. 팀원의 후보 확장 조건과 THB 고정 환율 대체 정책은 유지했습니다. 이 묶음은 변경 파일만 포함합니다.

## 수정 내용

- 방콕이라는 위치만으로 더위 상품 4개를 강제로 주입하지 않습니다. '코끼리 키링 하나 살까?'는 더위 목록을 사용하지 않고, 실제로 전달된 키링 데이터가 있으면 보존합니다. 데이터가 없으면 그 상품 정보가 없다고 보류하며 더위 용도 확인으로 바꾸지 않습니다.
- 특정 상품을 집은 평소 요청은 그대로 그 상품만 비교합니다. 예산 초과·거절 시에만 대안 범위를 넓히고, 명시적 용도·단자·보유 조건은 유지합니다. 넓은 요청과 특정 상품 요청의 대안 문구 테스트를 구분했습니다. Critic·커뮤니케이터 본문은 수정하지 않았습니다.
- 구형 승인 데이터에 환산 총액이 없더라도 가격과 예산이 같은 통화면 원가격×수량으로 정확히 복구하여 저장합니다. 다른 통화의 환산값을 추정해서 기록하지 않습니다. 중복 차감 방지는 유지합니다.
- recommended만 있고 candidates가 없는 구형/모의 제안도 대표 추천 카드에 표시합니다. 패널이 추천 문구와 반대로 후보 0개라고 표시하지 않도록 수량 안내도 맞췄습니다. 18매 제품에 6매 사진을 빌려 붙이지 않습니다.
- 팀원의 PURCHASE_FX_LIVE=off 및 조회 실패 시 고정 환율 대체를 유지하고, 해당 값은 '설정/시연 고정 환율'로 표시·저장합니다. 최신 환율로 오인시키지 않습니다.
- 화면 테스트에서 SHOW_DEMO_BUTTONS=on을 설정하고, 모의 그래프 간 캐시를 격리했습니다. 구매 답변의 강조 스타일을 유지하면서 '결론:' 문구도 보존합니다.

## 검증 결과

| 요청한 검사 | 결과 |
|---|---|
| tests/test_action_executor.py | 7/7 passed |
| tests/test_critic.py | 42/42 passed |
| tests/test_ui.py | 27/27 passed |
| tests/test_purchase_streamlit.py | 7 passed |

전체 tests/ pytest: 197 passed. 방콕 키링·넓은/명시적 요청·목적을 벗어난 저가 대안 방지·레거시 추천 카드·고정 환율 표기 회귀 검사를 포함합니다.

검증은 Python으로 같은 검사 파일을 실행했습니다. 테스트 초기화에만 무효한 테스트 키를 넣고 외부 네트워크를 차단하여 실제 Gemini 호출이나 계정 사용이 없도록 했습니다. 실제 Gemini로 ③ 장면을 호출한 결과는 확인하지 않았습니다. 첨부된 저장소에는 실제 인증정보가 없었습니다.

## 보존 범위

streamlit_app.py는 바이트 단위로 동일합니다. graph_core.py, state.py, critic_nodes.py, critic_rules.py, ui_helpers.py, config.py, DB 초기화·일정·캘린더 코드도 변경하지 않았습니다. 개인 설정·DB·상품 데이터·사진은 패치에 포함하지 않았습니다.

수정 소스: purchase_nodes.py, purchase_filter_bridge.py, purchase_destination_data.py, purchase_budget_ledger.py, purchase_view.py, purchase_result_layout.py, purchase_fx_runtime.py, purchase_streamlit.py.

수정 테스트: tests/test_critic.py, tests/test_ui.py, tests/test_purchase_streamlit.py. 새 회귀 검사: tests/test_purchase_scope_regression.py.
