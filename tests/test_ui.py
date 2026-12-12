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
    assert out["briefing_note"] == "맑음, 파스 챙기세요" and out["table_title"] == "오늘 일정 (원래대로 유지)"   # 12/9: 재배치안 없음
    trip = ui.result_tables({"request_type": "trip_planning", "draft_proposal": {"days": [
        {"date": "2026-12-01", "day_label": "1일 차", "walking_level": "많음",
         "schedule_blocks": [{"title": "후시미 이나리", "start_time": "09:00", "end_time": "11:00"}]}]}})
    assert trip["table"][0] == {"날짜": "2026-12-01 1일 차", "시간": "09:00–11:00", "일정": "후시미 이나리", "도보": "많음"}


def test_critic_round_for_details_view():
    r = ui.critic_round({"critic_verdict": "pass", "rework_count": 1, "critic_result": {
        "severity": "low", "llm_check": "checked", "details": [
            {"rule": "PA5_최소포장_남는양", "severity": "low", "message": "[PA5] 14매가 남습니다."}]}}, 2)
    assert r["round"] == 2 and r["verdict_label"] == "통과" and r["details"][0]["조건"] == "PA5_최소포장_남는양"


# ---------- 판단 근거 그래프 (12/1 튜토리얼 피드백) ----------
DEMO_EV_CTX = {
    "today": "2026-12-07",
    "biometrics": {"recent": [{"date": "2026-12-05", "sleep_hours": 7.3, "fatigue_level": 2},
                              {"date": "2026-12-06", "sleep_hours": 5.5, "fatigue_level": 4},
                              {"date": "2026-12-07", "sleep_hours": 5.2, "fatigue_level": 5}],
                   "steps_today": 24000},
    "weather": [{"date": "2026-12-07", "condition": "흐림", "temp_min_c": 9, "temp_max_c": 15}],
    "calendar_events": [{"id": "a", "start_time": "09:30", "end_time": "12:30", "walking_level": "많음"},
                        {"id": "b", "start_time": "12:30", "end_time": "13:30", "walking_level": "적음"}],
    "trip_schedule": [
        {"date": "2026-12-06", "events": [{"start_time": "10:00", "end_time": "12:00", "walking_level": "많음"}]},
        {"date": "2026-12-07", "events": [{"start_time": "09:30", "end_time": "12:30", "walking_level": "많음"}]},
        {"date": "2026-12-08", "events": [{"start_time": "10:00", "end_time": "12:00", "walking_level": "많음"},
                                          {"start_time": "12:00", "end_time": "13:00", "walking_level": "적음"}]}],
}


def test_estimate_steps_from_walking_level_and_hours():
    assert ui.estimate_steps([{"start_time": "10:00", "end_time": "12:00", "walking_level": "많음"},
                              {"start_time": "12:00", "end_time": "13:00", "walking_level": "적음"}]) == 6500


def test_sleep_rows_mark_short_sleep_under_6_hours():
    rows = ui.sleep_rows(DEMO_EV_CTX["biometrics"])
    assert [r["상태"] for r in rows] == ["충분", "수면 부족", "수면 부족"] and rows[0]["날짜"] == "12-05"


def test_purchase_evidence_compares_today_actual_and_tomorrow_estimate():
    ev = ui.evidence({"request_type": "purchase_consultation", "context_data": DEMO_EV_CTX})
    days = next(c for c in ev["charts"] if c["type"] == "days")["rows"]
    assert days[0] == {"날짜": "오늘 12-07", "걸음 수": 24000, "구분": "오늘 실제", "도보 많음": "예", "날씨": "흐림"}
    assert days[1]["걸음 수"] == 6500 and days[1]["구분"] == "일정 기반 예상" and len(days) == 2   # 지난 날 제외
    labels = [m[0] for m in ev["metrics"]]
    assert labels == ["오늘 날씨", "오늘 걸음 수", "내일 예상 걸음 수"]


def test_hourly_steps_use_real_data_when_present():
    est = ui.hourly_steps_rows(DEMO_EV_CTX)
    assert est[0] == {"시각": "09시", "걸음 수": 3000, "구분": "일정 기반 예상"} and len(est) == 5
    real = ui.hourly_steps_rows({"biometrics": {"hourly_steps": [{"hour": 9, "steps": 1234}]}})
    assert real == [{"시각": "09시", "걸음 수": 1234, "구분": "실제"}]


def test_morning_evidence_has_sleep_and_energy_without_changing_state():
    values = {"request_type": "morning_briefing", "context_data": DEMO_EV_CTX,
              "condition_score": {"morning": 80, "afternoon": 40, "evening": 30}}
    ev = ui.evidence(values)
    assert [c["type"] for c in ev["charts"]] == ["sleep", "energy"]
    assert ev["metrics"][1][0] == "어젯밤 수면" and ev["metrics"][2] == ("피로도", "5 / 5", None)
    days = [{"date": "2026-12-06", "walking_level": "많음", "schedule_blocks": [{"start_time": "10:00", "end_time": "11:00"}]}]
    rows = ui.trip_walk_rows(days, [])
    assert rows[0]["예상 걸음 수"] == 3000 and "walking_level" not in days[0]["schedule_blocks"][0]


# ---------- 꾸미기 시안: 얼굴 캐릭터·날씨 아이콘 (12/5) ----------
def test_mood_follows_sleep_and_fatigue():
    bio = lambda h, f: {"recent": [{"date": "2026-12-07", "sleep_hours": h, "fatigue_level": f}]}
    assert ui.mood_of(bio(7.5, 2)) == "good" and ui.mood_of(bio(6.5, 3)) == "okay"
    assert ui.mood_of(bio(5.2, 2)) == "tired" and ui.mood_of(bio(8.0, 4)) == "tired" and ui.mood_of({}) is None


def test_weather_kind_and_svgs_render():
    kinds = [ui.weather_kind(c) for c in ["맑음", "구름 조금", "흐림", "비", "소나기", "천둥번개", "눈", "알 수 없음"]]
    assert kinds == ["sun", "partly", "cloud", "rain", "rain", "thunder", "snow", "partly"]
    for m in ("good", "okay", "tired"):
        assert ui.face_svg(m).startswith("<svg") and ui.MOOD_TEXT[m][0] in ui.face_svg(m)
    assert "<svg" in ui.weather_svg("눈") and "E8685A" in ui.weather_svg("눈")     # 눈사람 목도리


def test_condition_card_for_purchase_shows_steps_and_weather():
    card = ui.condition_card({"request_type": "purchase_consultation", "context_data": DEMO_EV_CTX})
    assert card["mood"] == "tired" and card["weather"]["condition"] == "흐림"
    assert any("24,000보" in ln and "6,500보" in ln for ln in card["lines"])
    out = ui.result_tables({"request_type": "purchase_consultation", "context_data": DEMO_EV_CTX, "draft_proposal": {}})
    assert out["card"]["title"] == "많이 피곤해 보여요" and out["weather_strip"] == []


# ---------- 저녁 회고 화면: 오늘 하루 표정 카드 + 걸음 그래프 (12/6 회의) ----------
def test_day_mood_uses_whole_day_steps_sleep_and_fatigue():
    ctx = lambda steps, h, f: {"biometrics": {"steps_today": steps,
                                              "recent": [{"date": "2026-12-07", "sleep_hours": h, "fatigue_level": f}]}}
    assert ui.day_mood(ctx(24000, 7.5, 2)) == "tired"         # 2만 보 이상
    assert ui.day_mood(ctx(13000, 5.0, 2)) == "tired"         # 수면 부족 + 1만 2천 보 이상
    assert ui.day_mood(ctx(8000, 7.5, 2)) == "good"
    assert ui.day_mood(ctx(15000, 7.0, 3)) == "okay"
    assert ui.day_mood({}) is None
    hourly_only = {"biometrics": {"hourly_steps": [{"hour": 9, "steps": 5000}, {"hour": 10, "steps": 3000}]}}
    assert ui._today_steps(hourly_only) == 8000                # steps_today 없으면 시간대별 합


def test_day_review_card_shows_today_and_tomorrow_preview():
    ctx = dict(DEMO_EV_CTX, spending={"records": [
        {"item_name": "휴족시간", "price": 598, "currency": "JPY", "purchase_date": "2026-12-07"},
        {"item_name": "물", "price": 120, "currency": "JPY", "purchase_date": "2026-12-07"},
        {"item_name": "타코야키", "price": 800, "currency": "JPY", "purchase_date": "2026-12-06"}]},
        meals_today=[{"time": "12:30", "food": "라멘"}, "말차 아이스크림"])
    card = ui.day_review_card({"request_type": "retrospective", "context_data": ctx})
    assert card["mood"] == "tired" and card["title"] == "고생 많은 하루였어요"
    text = " ".join(card["lines"])
    assert "24,000보" in text and "5.2시간" in text and "일정 <b>2개</b>" in text
    assert "718" in text and "800" not in text                  # 오늘 지출만 합침
    assert "라멘, 말차 아이스크림" in text
    t = card["tomorrow"]
    assert t["steps"] == 6500 and t["gap"] == -17500 and "많이 걷는" in t["tip"]   # 내일도 도보 많음 일정


def test_retrospective_result_tables_have_card_charts_and_today_table():
    out = ui.result_tables({"request_type": "retrospective", "context_data": DEMO_EV_CTX, "draft_proposal": {}})
    assert out["card"]["title"] == "고생 많은 하루였어요" and out["table_title"] == "오늘 일정 돌아보기"
    assert [c["type"] for c in out["evidence"]["charts"]] == ["hourly", "days"]
    assert out["table"][0] == {"시간": "09:30~12:30", "일정": "", "도보량": "많음", "예상 걸음 수": "9,000보"}
    no_tomorrow = dict(DEMO_EV_CTX, trip_schedule=[])            # 여행 마지막 날 등 → 미리보기 없음
    assert ui.day_review_card({"context_data": no_tomorrow})["tomorrow"] is None


def test_demo_retrospective_uses_day2_evening_scene():
    from helpers import load_graph
    g = load_graph(name="g_ui_demo_scene")
    assert g.DEMO_SCENE_BY_REQUEST["retrospective"] == "day2_evening"


# ---------- 12/7 리드 확정 필드: transport_mode, meals_today, recent[].steps·distance_km ----------
FIELDS_CTX = dict(DEMO_EV_CTX,
    biometrics={"recent": [{"date": "2026-12-06", "sleep_hours": 5.5, "fatigue_level": 4, "steps": 21000, "distance_km": 15.2},
                           {"date": "2026-12-07", "sleep_hours": 5.2, "fatigue_level": 5, "steps": 24000, "distance_km": 17.46}],
                "steps_today": 24000, "hourly_steps": [{"hour": 9, "steps": 1234}, {"hour": 10, "steps": 3000}]},
    calendar_events=[{"id": "a", "title": "USJ", "start_time": "09:30", "end_time": "12:30", "walking_level": "많음",
                      "transport_mode": "도보"},
                     {"id": "b", "title": "점심", "start_time": "12:30", "end_time": "13:30", "walking_level": "적음"}],
    trip_schedule=[{"date": "2026-12-07", "events": []},
                   {"date": "2026-12-08", "events": [{"start_time": "10:00", "end_time": "12:00", "walking_level": "많음",
                                                       "transport_mode": "대중교통"},
                                                      {"start_time": "13:00", "end_time": "14:00", "transport_mode": "도보"},
                                                      {"start_time": "15:00", "end_time": "16:00"}]}],
    meals_today=[{"time": "12:30", "food": "라멘", "place": "도톤보리"}, {"time": "15:00", "food": "말차 아이스크림"}])


def test_transport_summary_counts_known_modes_and_skips_missing():
    assert ui.transport_summary(FIELDS_CTX["trip_schedule"][1]["events"]) == "🚶 도보 1 · 🚃 대중교통 1"
    assert ui.transport_summary([{"walking_level": "많음"}]) is None          # 모르면 칸 없음 → 표시 안 함


def test_recent_activity_rows_and_today_distance():
    rows = ui.recent_activity_rows(FIELDS_CTX["biometrics"], "2026-12-07")
    assert rows == [{"날짜": "12-06", "걸음 수": 21000, "구분": "지난 기록", "이동 거리(km)": 15.2},
                    {"날짜": "12-07", "걸음 수": 24000, "구분": "오늘", "이동 거리(km)": 17.5}]
    morning = ui.evidence({"request_type": "morning_briefing", "context_data": FIELDS_CTX})["charts"][-1]["rows"]
    assert morning[-1]["구분"] == "오늘(지금까지)"
    assert ui.today_distance(FIELDS_CTX) == 17.5 and ui.today_distance(DEMO_EV_CTX) is None
    assert ui.recent_activity_rows(DEMO_EV_CTX["biometrics"]) == []              # steps 없으면 그래프 없음


def test_purchase_screen_shows_distance_tomorrow_transport_and_cautions():
    p = {"cautions": ["두리안을 먹은 날은 술을 피하는 게 좋다고 알려져 있어요.", {"text": "길거리 얼음은 주의하세요."}]}
    out = ui.result_tables({"request_type": "purchase_consultation", "context_data": FIELDS_CTX, "draft_proposal": p})
    text = " ".join(out["card"]["lines"])
    assert "17.5km" in text and "내일 이동: 🚶 도보 1 · 🚃 대중교통 1" in text
    assert [c["text"] for c in out["cautions"]] == ["두리안을 먹은 날은 술을 피하는 게 좋다고 알려져 있어요.", "길거리 얼음은 주의하세요."]
    assert [c["type"] for c in out["evidence"]["charts"]] == ["days", "hourly", "activity"]
    assert out["evidence"]["charts"][1]["rows"][0] == {"시각": "09시", "걸음 수": 1234, "구분": "실제"}


def test_morning_evidence_adds_recent_activity_chart():
    ev = ui.evidence({"request_type": "morning_briefing", "context_data": FIELDS_CTX})
    assert [c["type"] for c in ev["charts"]] == ["sleep", "activity"]


def test_review_screen_uses_distance_meal_place_and_transport_column():
    out = ui.result_tables({"request_type": "retrospective", "context_data": FIELDS_CTX, "draft_proposal": {}})
    text = " ".join(out["card"]["lines"])
    assert "24,000보</b> · 📏 <b>17.5km" in text and "라멘(도톤보리), 말차 아이스크림" in text
    assert out["card"]["tomorrow"]["transport"] == "🚶 도보 1 · 🚃 대중교통 1"
    assert out["table"][0]["이동 수단"] == "도보" and out["table"][1]["이동 수단"] == ""
    assert "이동 수단" not in ui.today_review_rows(DEMO_EV_CTX["calendar_events"])[0]   # 하나도 없으면 칸 자체를 안 만듦


def test_transport_distance_km_shows_in_table_card_and_tomorrow():
    import copy
    ctx = copy.deepcopy(FIELDS_CTX)
    ctx["calendar_events"][0]["transport_distance_km"] = 2.5
    for e, km in zip(ctx["trip_schedule"][1]["events"], (6.0, 1.2, None)):
        if km is not None:
            e["transport_distance_km"] = km
    assert ui.events_distance_km(ctx["trip_schedule"][1]["events"]) == 7.2
    assert ui.events_distance_km([{"title": "x"}]) is None
    rows = ui.today_review_rows(ctx["calendar_events"])
    assert rows[0]["예상 거리"] == "2.5km" and rows[1]["예상 거리"] == ""
    card = ui.condition_card({"request_type": "purchase_consultation", "context_data": ctx})
    assert "내일 이동: 🚶 도보 1 · 🚃 대중교통 1 · 예상 7.2km" in " ".join(card["lines"])
    assert ui.tomorrow_preview(ctx)["transport"] == "🚶 도보 1 · 🚃 대중교통 1 · 예상 7.2km"


# ---------- 12/9 리드 피드백 ----------
def test_keep_original_shows_original_schedule_as_kept():
    events = DEMO_EV_CTX["calendar_events"]
    base = {"request_type": "morning_briefing", "context_data": DEMO_EV_CTX,
            "draft_proposal": {"schedule_blocks": [{"id": "a", "start_time": "11:00", "end_time": "12:00"}]}}
    out = ui.result_tables(dict(base, critic_verdict="keep_original"))
    assert out["table_title"] == "오늘 일정 (원래대로 유지)" and len(out["table"]) == len(events)
    assert {r["변경"] for r in out["table"]} == {"유지"} and out["table"][0]["원래"] == out["table"][0]["새 일정"]
    passed = ui.result_tables(dict(base, critic_verdict="pass"))
    assert passed["table_title"] == "일정 전후 비교" and "빠짐" in {r["변경"] for r in passed["table"]}
    empty = ui.result_tables(dict(base, draft_proposal={}, critic_verdict="pass"))
    assert {r["변경"] for r in empty["table"]} == {"유지"}            # 제안이 비어도 '빠짐' 대신 '유지'


def test_activity_title_names_data_source():
    rec = lambda kind: {"date": "2026-12-01", "steps": 5000, "sleep_type": kind}
    mixed = {"data_sources": {"biometrics": "demo+samsung_health"},
             "biometrics": {"recent": [rec("samsung_health"), dict(rec("manual"), date="2026-12-02")]}}
    assert ui.activity_title(mixed).endswith("(여행 전: 삼성 헬스 · 여행 중: 시연 값)")
    demo = {"data_sources": {"biometrics": "demo"}, "biometrics": {"recent": [rec("manual")]}}
    assert ui.activity_title(demo).endswith("(시연 값)")
    live = {"data_sources": {"biometrics": "live", "samsung_health": "live"}, "biometrics": {"recent": [rec("manual")]}}
    assert ui.activity_title(live).endswith("(삼성 헬스)")
    ev = ui.evidence({"request_type": "morning_briefing", "context_data": dict(FIELDS_CTX, **mixed)})
    assert ev["charts"][-1]["title"].endswith("여행 중: 시연 값)")


# ---------- 12/11 구매 에이전트 연결: 주의 안내 근거 분리, advice_only ----------
def test_caution_items_split_text_and_basis():
    p = {"cautions": ["두리안을 먹은 날에는 술을 피하는 게 좋다고 알려져 있어요. (근거: 오늘 먹은 것 12:30 두리안)",
                      "그냥 문장"]}
    assert ui.caution_items(p) == [{"text": "두리안을 먹은 날에는 술을 피하는 게 좋다고 알려져 있어요.",
                                    "basis": "오늘 먹은 것 12:30 두리안"},
                                   {"text": "그냥 문장", "basis": ""}]
    d = {"cautions": ["x (근거: y)"], "caution_details": [{"signal": "음식", "text": "안내", "basis": "근거"}]}
    assert ui.caution_items(d) == [{"text": "안내", "basis": "근거"}]        # details가 있으면 우선
    assert ui.caution_texts(p)[0].endswith("알려져 있어요.")
    out = ui.result_tables({"request_type": "purchase_consultation", "context_data": {},
                            "draft_proposal": dict(p, advice_only=True, decision="hold")})
    assert out["advice_only"] is True and out["cautions"][0]["basis"] == "오늘 먹은 것 12:30 두리안"


def test_tomorrow_without_times_is_not_shown_as_zero_steps():
    import copy
    ctx = copy.deepcopy(FIELDS_CTX)
    ctx["trip_schedule"][1]["events"] = [{"title": "도톤보리", "walking_level": "많음"}]     # 시간 없음
    card = ui.condition_card({"request_type": "purchase_consultation", "context_data": ctx})
    assert "내일 예상" not in " ".join(card["lines"]) and ui.tomorrow_preview(ctx) is None


# ---------- streamlit_app (AppTest + 가짜 그래프) ----------
class _FakeSmall:
    """supervisor의 llm_small 대신: prompt | structured_router 체인에 들어갈 수 있게 Runnable을 돌려줌"""
    def __init__(self, request_type):
        self.rt = request_type

    def with_structured_output(self, schema):
        from langchain_core.runnables import RunnableLambda
        return RunnableLambda(lambda _x: schema(request_type=self.rt, reasoning="test"))


def _install_fake_graph(request_type="purchase_consultation"):
    import streamlit as st
    st.cache_resource.clear()  # Each fake graph test needs its own cached app instance.
    from helpers import load_graph
    g = load_graph(name=f"g_ui_{request_type}")
    g.llm_small = _FakeSmall(request_type)          # supervisor가 Gemini 대신 사용
    mod = types.ModuleType("graph_core")
    mod.app = g.app
    sys.modules["graph_core"] = mod
    return g


def _apptest():
    os.environ["SHOW_DEMO_BUTTONS"] = "on"     # 화면 테스트는 시연 버튼으로 문장을 넣는다 (기본은 숨김)
    try:
        from streamlit.testing.v1 import AppTest
    except ImportError:
        return None
    return AppTest.from_file(str(ROOT / "streamlit_app.py"), default_timeout=180)   # 첫 실행은 그래프 도구(Altair) 불러오느라 느릴 수 있음 (WSL D 드라이브 등)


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


def test_app_retrospective_shows_day_review_card():
    at = _apptest()
    if at is None:
        print("  (streamlit 없음 → 건너뜀)")
        return
    saved = sys.modules.get("graph_core")
    try:
        import streamlit as st
        st.cache_resource.clear()        # 앞 테스트의 가짜 그래프(구매 상담)가 load_graph 캐시에 남지 않게
        _install_fake_graph("retrospective")
        with contextlib.redirect_stdout(io.StringIO()):
            at.run()
            next(b for b in at.button if b.label.startswith("④")).click().run()
        assert not at.exception, at.exception
        texts = " ".join(m.value for m in at.markdown)
        assert "오늘 하루를 돌아볼게요" in texts                         # 커뮤니케이터 문구
        assert "오늘 일정 돌아보기" in texts or at.dataframe              # 표
        assert any(t in texts for t in ("가뿐한 하루", "알찬 하루", "고생 많은 하루"))   # 하루 표정 카드
    finally:
        if saved is not None:
            sys.modules["graph_core"] = saved
        else:
            sys.modules.pop("graph_core", None)


def test_demo_buttons_hidden_by_default_and_shown_with_toggle():
    at = _apptest()
    if at is None:
        print("  (streamlit 없음 → 건너뜀)")
        return
    os.environ["SHOW_DEMO_BUTTONS"] = "off"
    saved = sys.modules.get("graph_core")
    try:
        _install_fake_graph("retrospective")
        with contextlib.redirect_stdout(io.StringIO()):
            at.run()
        assert not at.exception, at.exception
        assert not any(b.label.startswith("①") for b in at.button)        # 기본: 채팅창만
        toggle = next(t for t in at.toggle if t.label == "시연 문장 버튼 보이기")
        with contextlib.redirect_stdout(io.StringIO()):
            toggle.set_value(True).run()
        assert sum(b.label[:1] in "①②③④" for b in at.button) == 4         # 켜면 버튼 4개
    finally:
        os.environ["SHOW_DEMO_BUTTONS"] = "on"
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
