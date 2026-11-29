"""화면 테스트 (Gemini 호출 없음). 실행: python tests/test_ui.py  또는  pytest tests

- ui_helpers: 진행 단계 이름, 전후 비교 표(id 맞대기), 상품 표, Critic 회차
- streamlit_app: Streamlit AppTest로 가짜 그래프를 끼워 '문장 보내기 → 진행 단계 → 승인 버튼 → 거절 이유 태그'까지
  (streamlit이 설치되어 있지 않으면 화면 테스트는 건너뜀)
"""
import contextlib
import io
import os
import sys
import types
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TESTS = Path(__file__).resolve().parent
for p in (str(ROOT), str(TESTS)):
    if p not in sys.path:
        sys.path.insert(0, p)

import ui_helpers as ui   # noqa: E402


# ---------- ui_helpers ----------
def test_step_labels_show_request_type_and_critic_verdict():
    assert ui.step_label("supervisor", {"request_type": "purchase_consultation"}) == "요청 종류 판별 → 구매 상담"
    lab = ui.step_label("critic", {"critic_verdict": "rework",
                                   "critic_result": {"violated_rules": ["B1_없는_데이터"]}})
    assert lab == "검토 (Critic) → 반려 → 재작업 (B1)"


def test_compare_rows_match_by_id():
    cal = [{"id": "e1", "title": "USJ", "start_time": "09:30", "end_time": "19:00", "walking_level": "많음"},
           {"id": "e2", "title": "저녁", "start_time": "20:00", "end_time": "21:00"}]
    blocks = [{"id": "e1", "title": "USJ", "start_time": "09:30", "end_time": "19:00", "status": "kept"},
              {"id": "e2", "title": "저녁", "start_time": "19:00", "end_time": "20:00", "status": "proposed"},
              {"id": "break_1", "title": "휴식", "start_time": "13:00", "end_time": "13:30", "status": "added"}]
    rows = {r["일정"]: r for r in ui.compare_rows(cal, blocks)}
    assert rows["USJ"]["변경"] == "유지" and rows["USJ"]["도보"] == "많음"
    assert rows["저녁"]["원래"] == "20:00–21:00" and rows["저녁"]["새 일정"] == "19:00–20:00" and rows["저녁"]["변경"] == "이동 제안"
    assert rows["휴식"]["원래"] == "-" and rows["휴식"]["변경"] == "추가"


def test_missing_block_shows_as_dropped():
    rows = ui.compare_rows([{"id": "e1", "title": "USJ", "start_time": "09:30", "end_time": "19:00"}], [])
    assert rows[0]["변경"] == "빠짐"


def test_candidate_rows_mark_recommended_and_budget():
    p = {"recommended": {"name": "휴족시간 18매입"}, "candidates": [
        {"name": "휴족시간 18매입", "price": 932, "currency": "JPY", "quantity": 1, "total_units": 18,
         "total_in_trip_currency": 8854, "within_budget": True, "overbuy": False},
        {"name": "샤론파스 40매입", "price": 1180, "currency": "JPY", "quantity": 1, "total_units": 40,
         "total_in_trip_currency": 11210, "within_budget": True, "overbuy": True}]}
    rows = ui.candidate_rows(p, "KRW")
    assert rows[0]["추천"] == "✅" and rows[0]["예산 기준 금액"] == "8,854원" and rows[0]["가격"] == "932엔"
    assert rows[1]["메모"] == "필요량보다 많음"


def test_result_tables_by_scenario():
    v = {"request_type": "morning_briefing", "draft_proposal": {"briefing_note": "맑음, 파스 챙기세요",
                                                                "schedule_blocks": []},
         "context_data": {"calendar_events": [], "data_sources": {"weather": "live"}}}
    out = ui.result_tables(v)
    assert out["briefing_note"] == "맑음, 파스 챙기세요" and out["table_title"] == "일정 전후 비교"
    trip = ui.result_tables({"request_type": "trip_planning", "draft_proposal": {"days": [
        {"date": "2026-12-01", "day_label": "1일 차", "walking_level": "많음",
         "schedule_blocks": [{"title": "후시미 이나리", "start_time": "09:00", "end_time": "11:00"}]}]}})
    assert trip["table"][0] == {"날짜": "2026-12-01 1일 차", "시간": "09:00–11:00", "일정": "후시미 이나리", "도보": "많음"}


def test_critic_round_for_details_view():
    r = ui.critic_round({"critic_verdict": "pass", "rework_count": 1, "critic_result": {
        "severity": "low", "llm_check": "checked", "details": [
            {"rule": "PA5_최소포장_남는양", "severity": "low", "message": "[PA5] 14매가 남습니다."}]}}, 2)
    assert r["round"] == 2 and r["verdict_label"] == "통과" and r["details"][0]["조건"] == "PA5_최소포장_남는양"


# ---------- streamlit_app (AppTest + 가짜 그래프) ----------
class _FakeSmall:
    """supervisor의 llm_small 대신: prompt | structured_router 체인에 들어갈 수 있게 Runnable을 돌려줌"""
    def __init__(self, request_type):
        self.rt = request_type

    def with_structured_output(self, schema):
        from langchain_core.runnables import RunnableLambda
        return RunnableLambda(lambda _x: schema(request_type=self.rt, reasoning="test"))


def _install_fake_graph(request_type="purchase_consultation"):
    from helpers import load_graph
    g = load_graph(name=f"g_ui_{request_type}")
    g.llm_small = _FakeSmall(request_type)          # supervisor가 Gemini 대신 사용
    mod = types.ModuleType("graph_core")
    mod.app = g.app
    sys.modules["graph_core"] = mod
    return g


def _apptest():
    try:
        from streamlit.testing.v1 import AppTest
    except ImportError:
        return None
    return AppTest.from_file(str(ROOT / "streamlit_app.py"), default_timeout=30)


def test_app_send_message_shows_steps_and_approval_then_reject_with_tags():
    at = _apptest()
    if at is None:
        print("  (streamlit 없음 → 건너뜀)")
        return
    saved = sys.modules.get("graph_core")
    os.environ["CRITIC_MODE"] = "real"
    os.environ["CRITIC_LLM"] = "off"
    try:
        _install_fake_graph("purchase_consultation")
        with contextlib.redirect_stdout(io.StringIO()):
            at.run()
            assert not at.exception
            next(b for b in at.button if b.label.startswith("③")).click().run()
        assert not at.exception, at.exception
        texts = " ".join(m.value for m in at.markdown)
        assert "결론: 휴족시간 18매입 1개" in texts                     # 커뮤니케이터 문구
        assert "요청 종류 판별 → 구매 상담" in texts                      # 자세히 보기 진행 단계
        assert any(b.label == "✅ 승인" for b in at.button)               # awaiting_approval → 승인 버튼
        assert at.multiselect and at.multiselect[0].options == ui.REASON_TAGS
        with contextlib.redirect_stdout(io.StringIO()):
            at.multiselect[0].select("수량").run()
            next(b for b in at.button if b.label == "거절하기").click().run()
        assert not at.exception, at.exception
        texts = " ".join(m.value for m in at.markdown)
        assert "거절 (수량)" in texts and "넣어 둘게요" in texts
        assert not any(b.label == "✅ 승인" for b in at.button)           # 거절 후에는 승인 단계 없음
    finally:
        os.environ["CRITIC_MODE"] = "dummy"
        if saved is not None:
            sys.modules["graph_core"] = saved
        else:
            sys.modules.pop("graph_core", None)


if __name__ == "__main__":
    import helpers  # noqa: F401  (CONTEXT_SOURCE=dummy, CRITIC_MODE=dummy 설정)
    tests = [(k, v) for k, v in dict(globals()).items() if k.startswith("test_") and callable(v)]
    failed = 0
    for name, fn in tests:
        try:
            fn(); print("PASS", name)
        except Exception as e:
            failed += 1; print("FAIL", name, "->", repr(e)[:300])
    print(f"\n{len(tests) - failed}/{len(tests)} passed")
    raise SystemExit(1 if failed else 0)
