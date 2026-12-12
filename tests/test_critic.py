"""Critic 조건 검사·커뮤니케이터 문구 테스트 (LLM 호출 없음). 실행: python tests/test_critic.py  또는  pytest tests

- 코드 검사(critic_rules.py): 조건별로 '걸려야 할 예시 / 걸리면 안 될 예시'
- 구매 상담은 서경 님 purchase_advisor 실제 출력(가짜 LLM)을 그대로 Critic에 넣어 본다 (오사카·교토 데모 데이터)
- critic_nodes.run_critic: LLM 해석 검사를 끄거나(CRITIC_LLM=off) 가짜 LLM으로 바꿔서 검사
- 그래프: CRITIC_MODE=real 로 실제 Critic을 끼워 구매 상담 경로가 승인 단계까지 가는지
"""
import contextlib
import copy
import io
import os
import sys
import types
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TESTS = Path(__file__).resolve().parent
for p in (str(ROOT), str(TESTS)):
    if p not in sys.path:
        sys.path.insert(0, p)

import critic_rules as cr      # noqa: E402
import critic_nodes as cn      # noqa: E402
from test_purchase_advisor import advise, demo_context, INTENT, CHOICE   # noqa: E402  (서경 님 데모 데이터 재사용)

os.environ["CRITIC_LLM"] = "off"   # 기본은 코드 검사만 (LLM 단계는 아래에서 가짜 LLM으로 따로 검사)
EVENING = datetime(2026, 12, 2, 20, 30)


def rules(vs):
    return {v["rule"].split("_")[0] for v in vs}


# ---------- 여행 일정 정리 (T) ----------
TRIP_CTX = {"trip": {"start_date": "2026-12-01", "end_date": "2026-12-03",
                     "wishlist": {"places": ["후시미 이나리 신사", "도톤보리"]}}}


def trip_plan():
    def day(d, lv, title):
        return {"date": d, "walking_level": lv, "schedule_blocks": [
            {"id": f"{d}-1", "title": title, "start_time": "10:00", "end_time": "12:00", "task_type": "important", "walking_level": lv},
            {"id": f"{d}-2", "title": "점심", "start_time": "12:00", "end_time": "13:00", "task_type": "break", "walking_level": "적음"}]}
    return {"days": [day("2026-12-01", "많음", "후시미 이나리 신사"), day("2026-12-02", "많음", "USJ"),
                     day("2026-12-03", "많음", "도톤보리")],
            "heavy_walking_dates": ["2026-12-01", "2026-12-02", "2026-12-03"], "unresolvable_warnings": []}


def test_trip_plan_passes():
    assert cr.check_trip_plan(trip_plan(), TRIP_CTX) == []


def test_trip_missing_day_is_T1_critical_and_wrong_heavy_dates_is_T4():
    p = trip_plan()
    p["days"].pop()
    p["heavy_walking_dates"] = ["2026-12-01"]
    vs = cr.check_trip_plan(p, TRIP_CTX)
    assert {"T1", "T2", "T4"} <= rules(vs)          # 3일 차가 빠짐 → 도톤보리 누락(T2)도 함께
    assert cr.max_severity(vs) == "critical"


def test_trip_overlap_is_A4():
    p = trip_plan()
    p["days"][0]["schedule_blocks"][1]["start_time"] = "11:30"
    assert "A4" in rules(cr.check_trip_plan(p, TRIP_CTX))


# ---------- 아침 브리핑 (A·B·C·D) ----------
MORNING_CTX = {"today": "2026-12-02", "active_hours": "08:00-23:00",
               "calendar_events": [{"id": "usj", "title": "USJ", "start_time": "09:30", "end_time": "19:00",
                                    "is_fixed": True, "is_adjustable": False, "location": "USJ"}],
               "tasks": []}


def morning_plan(start="09:30"):
    return {"schedule_blocks": [
        {"id": "usj", "title": "USJ", "start_time": start, "end_time": "19:00", "task_type": "fixed", "status": "kept", "location": "USJ"},
        {"id": "break_1", "title": "휴식", "start_time": "19:30", "end_time": "20:00", "task_type": "break", "location": ""}],
        "changed_items": [], "postponed_tasks": []}


def test_morning_plan_passes():
    assert cr.check_morning_briefing(morning_plan(), MORNING_CTX) == []


def test_moving_unadjustable_fixed_event_is_A3_1_critical():
    vs = cr.check_morning_briefing(morning_plan("10:30"), MORNING_CTX)
    assert "A3-1" in rules(vs) and cr.max_severity(vs) == "critical"


def test_postponing_without_rest_request_is_C1_and_urgent_is_A5():
    ctx = dict(MORNING_CTX, tasks=[{"id": "t1", "title": "과제", "deadline": "2026-12-03 23:59", "estimated_minutes": 60}])
    p = morning_plan()
    p["postponed_tasks"] = [{"id": "t1", "title": "과제", "new_scheduled_date": "2026-12-04", "reason": "피곤해서"}]
    assert {"C1", "A5"} <= rules(cr.check_morning_briefing(p, ctx))


# ---------- 구매 상담 (PA·PB·PD) — 서경 님 어드바이저 실제 출력 ----------
def test_demo_purchase_passes_with_only_a_low_note():
    p = advise()                                     # 남은 도보 '많음' 2일 × 하루 6매 = 12매 → 18매입 1개
    vs = cr.check_purchase(p, demo_context(), EVENING)
    assert cr.max_severity(vs) in ("low",) and not rules(vs) - {"PA5"}


def test_smallest_pack_overbuy_is_low_note_not_rework():
    """11/28 결정: 필요량 4매인데 가장 작은 포장이 18매 → 2배를 넘어도 PA5 예외(참고 메모만)"""
    p = advise(choice={**CHOICE, "daily_usage": 2})
    vs = cr.check_purchase(p, demo_context(), EVENING)
    assert [v["rule"] for v in vs] == ["PA5_최소포장_남는양"] and vs[0]["severity"] == "low"


def test_buying_three_boxes_is_PA5_high():
    p = advise()
    p["recommended"]["quantity"] = 3                 # 18매 × 3 = 54매, 필요량 12매
    vs = cr.check_purchase(p, demo_context(), EVENING)
    assert "PA5" in rules(vs) and cr.max_severity(vs) == "high"


def test_too_few_is_PA5_high():
    ctx = demo_context(products=[{"id": "S", "name": "휴족시간 6매입", "price": 400, "currency": "JPY", "unit_count": 6}])
    p = advise(ctx, intent={**INTENT, "relevant_product_ids": ["S"]}, choice={**CHOICE, "chosen_id": "S"})
    p["recommended"]["quantity"] = 1                 # 6매 < 필요량 12매
    assert "PA5" in rules(cr.check_purchase(p, ctx, EVENING))


def test_over_trip_budget_is_PA1_critical_using_converted_total():
    """11/28 결정: 원화 예산 ↔ 엔화 상품은 구매 에이전트의 total_in_trip_currency로 비교"""
    p = advise()
    ctx = demo_context(spending={"records": [], "trip_spent": 795000, "data_quality": "ok"})   # 남은 예산 5,000원
    vs = cr.check_purchase(p, ctx, EVENING)                                                  # 932엔 ≈ 8,854원
    assert "PA1" in rules(vs) and cr.max_severity(vs) == "critical"


def test_missing_converted_total_is_only_a_note():
    p = advise()
    p["recommended"]["total_in_trip_currency"] = None
    assert "PA1_예산비교_불가" in [v["rule"] for v in cr.check_purchase(p, demo_context(), EVENING)]


def test_recommending_despite_impulse_signal_is_PA2():
    p = advise()
    assert "PA2" in rules(cr.check_purchase(p, demo_context(now="23:30"), EVENING))
    urgent = copy.deepcopy(p)
    urgent["intent"]["is_urgent_need"] = True        # 구급약 등 긴급 필요 품목은 PA2 제외
    assert "PA2" not in rules(cr.check_purchase(urgent, demo_context(now="23:30"), EVENING))


def test_advisor_hold_on_impulse_passes_critic():
    ctx = demo_context(now="23:30")
    p = advise(ctx)                                  # 어드바이저가 스스로 보류 + 재검토 시점
    assert p["decision"] == "hold" and cr.check_purchase(p, ctx, EVENING) == []


def test_wrong_heavy_dates_is_PB4_and_unknown_product_is_PB1():
    p = advise()
    p["quantity_detail"]["heavy_walking_dates"] = ["2026-12-02"]
    p["recommended"]["name"] = "휴족시간 100매입"
    assert {"PB4", "PB1"} <= rules(cr.check_purchase(p, demo_context(), EVENING))


def test_hold_without_revisit_is_PD1():
    p = {"decision": "hold", "item": "x", "category": "기타", "recommended": None, "revisit_at": None}
    assert rules(cr.check_purchase(p, {}, EVENING)) == {"PD1"}


# ---------- 저녁 회고 (RC) ----------
def test_recall_too_many_questions_is_RC1_and_bad_stage_is_RC2():
    vs = cr.check_recall({"recall_stage": "2_weeks", "questions": ["a", "b", "c"]}, {})
    assert rules(vs) == {"RC1", "RC2"}
    assert cr.check_recall({"recall_stage": "1_week", "questions": ["a"]}, {}) == []


# ---------- run_critic (코드 + LLM 단계) ----------
class FakeLLM:
    def __init__(self, findings=None, fail=False):
        self.findings, self.fail = findings or [], fail

    def with_structured_output(self, schema):
        outer = self

        class _R:
            def invoke(self, _):
                if outer.fail:
                    raise RuntimeError("API down")
                return schema(findings=outer.findings)
        return _R()


@contextlib.contextmanager
def fake_llm(llm):
    saved, env = sys.modules.get("config"), os.environ.get("CRITIC_LLM")
    m = types.ModuleType("config")
    m.llm_large = m.llm_small = llm
    sys.modules["config"] = m
    os.environ["CRITIC_LLM"] = "on"
    try:
        with contextlib.redirect_stdout(io.StringIO()):
            yield
    finally:
        os.environ["CRITIC_LLM"] = env or "off"
        if saved is not None:
            sys.modules["config"] = saved
        else:
            sys.modules.pop("config", None)


# ---------- PB5 근거 없는 건강 단정 (12/6 회의, 구매 상담 확장) ----------
def test_PB5_flags_definite_health_claims_and_dosage():
    for text in ("두리안을 먹고 술을 마시면 반드시 복통이 생깁니다.",
                 "길거리 얼음은 무조건 배탈이 납니다.",
                 "타이레놀 2알씩 드세요.",
                 "발이 아픈 건 족저근막염입니다."):
        p = advise(); p["cautions"] = [text]
        assert "PB5" in rules(cr.check_purchase(p, demo_context(), EVENING)), text


def test_PB5_allows_general_caution_wording():
    p = advise()
    p["cautions"] = [{"text": "두리안과 술을 함께 먹으면 속이 불편할 수 있다고 일반적으로 알려져 있어요."},
                     {"text": "길거리 얼음은 배탈이 날 수 있으니 주의하세요."}]
    assert "PB5" not in rules(cr.check_purchase(p, demo_context(), EVENING))


def test_PB5_also_checks_hold_answers():
    p = advise(); p["decision"] = "hold"; p["recommended"] = None; p["revisit_at"] = "2026-12-03"
    p["cautions"] = ["오늘 밤 술을 마시면 확실히 숙취가 생깁니다."]
    vs = cr.check_purchase(p, demo_context(), EVENING)
    assert "PB5" in rules(vs) and cr.max_severity(vs) == "high"


def test_demo_purchase_has_no_PB5():
    assert "PB5" not in rules(cr.check_purchase(advise(), demo_context(), EVENING))


# ---------- 당일 회고 (recall_stage "daily", 12/7 리드 확정) ----------
DAILY_CTX = {"today": "2026-12-07",
             "biometrics": {"steps_today": 24000, "recent": [{"date": "2026-12-07", "steps": 24000, "distance_km": 17.4}]},
             "trip_schedule": [{"date": "2026-12-08", "events": [{"title": "도톤보리", "walking_level": "많음"}]}]}


def daily(**kw):
    p = {"recall_stage": "daily", "summary": "오늘 24,000보, 17.4km를 걸었어요. 점심은 라멘이었어요.",
         "questions": ["오늘 산 휴족시간은 써 보셨어요?"],
         "tomorrow_tips": [{"target": "일정", "text": "오전에 쉬는 시간을 30분 넣어 볼게요.", "basis": "오늘 24,000보, 내일 도보 많음"},
                           {"target": "구매", "text": "휴족시간은 남은 걸 먼저 써요.", "basis": "오늘 18매입 구매"}]}
    p.update(kw)
    return p


def test_daily_review_passes_clean_proposal():
    assert cr.check_recall(daily(), DAILY_CTX) == []


def test_RC2_allows_daily_and_still_rejects_unknown_stage():
    assert "RC2" not in rules(cr.check_recall(daily(), DAILY_CTX))
    assert "RC2" in rules(cr.check_recall(daily(recall_stage="evening"), DAILY_CTX))


def test_RA4_empty_summary():
    assert "RA4" in rules(cr.check_recall(daily(summary="  "), DAILY_CTX))


def test_RB3_numbers_must_match_data():
    assert "RB3" in rules(cr.check_recall(daily(summary="오늘 30,000보를 걸었어요."), DAILY_CTX))
    assert "RB3" in rules(cr.check_recall(daily(summary="오늘 3만 보 걸었어요."), DAILY_CTX))
    assert "RB3" in rules(cr.check_recall(daily(summary="오늘 25km나 이동했어요."), DAILY_CTX))
    assert "RB3" not in rules(cr.check_recall(daily(summary="오늘 2만 4천 보 가까이, 약 17km 걸었어요."), DAILY_CTX))
    assert "RB3" not in rules(cr.check_recall(daily(summary="오늘 2.4만 보 걸었어요."), DAILY_CTX))


def test_RB4_tips_need_target_and_basis():
    vs = cr.check_recall(daily(tomorrow_tips=[{"target": "일정", "text": "일찍 자요", "basis": ""},
                                              {"target": "쇼핑", "text": "기념품", "basis": "예산"}]), DAILY_CTX)
    assert [v["rule"].split("_")[0] for v in vs].count("RB4") == 2 and cr.max_severity(vs) == "high"


def test_RB5_health_assertion_in_review():
    vs = cr.check_recall(daily(summary="오늘 24,000보를 걸었으니 내일은 반드시 근육통이 생깁니다."), DAILY_CTX)
    assert "RB5" in rules(vs)


def test_purchase_recall_stage_skips_daily_checks():
    p = {"recall_stage": "1_week", "questions": ["써 보니 어떠셨어요?"]}
    assert cr.check_recall(p, DAILY_CTX) == []                     # summary·tomorrow_tips 없어도 통과 (보관 조건)


def test_daily_review_uses_daily_llm_rules():
    assert "RD2" in cn._llm_rules_for("retrospective", {"recall_stage": "daily"})
    assert "RB1" not in cn._llm_rules_for("retrospective", {"recall_stage": "daily"})
    assert "RB1" in cn._llm_rules_for("retrospective", {"recall_stage": "1_week"})


def test_recall_text_shows_summary_tips_and_questions():
    t = cn._recall_text(daily(), DAILY_CTX)
    assert "24,000보" in t and "📅 오전에 쉬는 시간" in t and "🛍️ 휴족시간" in t and "- 오늘 산 휴족시간" in t
    assert "\n\n편할 때 답해" in t


# ---------- 12/11 advice_only (구매 요청이 아닌 질문) ----------
def test_advice_only_message_leads_with_caution_not_hold():
    p = {"decision": "hold", "advice_only": True, "recommended": None,
         "revisit_condition": "사고 싶은 물건이 생기면 다시 물어봐 주세요",
         "cautions": ["두리안을 먹은 날에는 술을 피하는 게 좋다고 알려져 있어요. (근거: 오늘 먹은 것 12:30 두리안)",
                      "오늘 낮 기온이 높아요. (근거: 날씨 맑음 34℃)"]}
    t = cn._purchase_text(p, {})
    assert t.startswith("결론: 두리안을 먹은 날에는") and "보류" not in t and "(근거:" not in t
    assert "1가지" in t
    assert "주의할 점이 보이지 않아요" in cn._purchase_text(dict(p, cautions=[]), {})
    assert cr.check_purchase(p, {}) == []                       # PD1·PB5 통과


def purchase_state(p=None, ctx=None):
    return {"request_type": "purchase_consultation", "draft_proposal": p or advise(),
            "context_data": ctx or demo_context(), "messages": [], "rejected_history": []}


def test_run_critic_fills_result_fields():
    with contextlib.redirect_stdout(io.StringIO()):
        res = cn.run_critic(purchase_state())
    assert set(res) >= {"violated_rules", "severity", "feedback", "details", "llm_check"}
    assert res["severity"] in ("low", "medium") and res["llm_check"] == "off"


def test_llm_findings_keep_table_severity_and_drop_unknown_ids():
    llm = FakeLLM([{"rule_id": "PD2", "reason": "같은 이유로 거절한 추천", "fix": "다른 상품 제안"},
                   {"rule_id": "Z9", "reason": "목록 밖", "fix": "-"}])
    with fake_llm(llm):
        res = cn.run_critic(purchase_state())
    assert res["llm_check"] == "checked"
    assert "PD2_거절추천_반복" in res["violated_rules"] and not any(r.startswith("Z9") for r in res["violated_rules"])
    assert res["severity"] == "high"                 # 심각도는 LLM이 아니라 조건표 값


def test_llm_failure_falls_back_to_code_checks():
    with fake_llm(FakeLLM(fail=True)):
        res = cn.run_critic(purchase_state())
    assert res["llm_check"].startswith("failed") and res["severity"] in ("low", "medium")


def test_llm_skipped_when_code_already_rejects():
    p = advise()
    p["recommended"]["quantity"] = 3
    with fake_llm(FakeLLM(fail=True)):
        res = cn.run_critic(purchase_state(p))
    assert res["llm_check"].startswith("skipped") and res["severity"] == "high"


def test_pas_note_on_heavy_walking_day_is_not_B1():
    """11/29 리드 요청: 오늘 도보 '많음'이면 파스 안내를 B1로 본 Gemini 판정은 제외 (도보량이 없으면 그대로 B1)"""
    finding = [{"rule_id": "B1", "reason": "입력에 없는 파스 안내를 넣음", "fix": "파스 문장 삭제"}]
    heavy = dict(MORNING_CTX, calendar_events=[dict(MORNING_CTX["calendar_events"][0], walking_level="많음")])
    state = {"request_type": "morning_briefing", "draft_proposal": morning_plan(), "messages": [], "rejected_history": []}
    with fake_llm(FakeLLM(finding)):
        res = cn.run_critic({**state, "context_data": heavy})
    assert res["violated_rules"] == [] and res["llm_check"] == "checked"
    light = dict(MORNING_CTX, calendar_events=[dict(MORNING_CTX["calendar_events"][0], walking_level="적음")])
    with fake_llm(FakeLLM(finding)):
        res = cn.run_critic({**state, "context_data": light})
    assert res["violated_rules"] == ["B1_없는_데이터"]
    assert "파스·휴족시간" in cn.LLM_RULES["morning_briefing"]["B1"]


# ---------- 커뮤니케이터 문구 ----------
def test_purchase_message_conclusion_reason_alternative():
    from langchain_core.messages import HumanMessage
    broad='다리가 피곤해. 케어 용품을 비교해서 추천해줘.'
    s = purchase_state(advise(messages=[HumanMessage(content=broad)]))
    with contextlib.redirect_stdout(io.StringIO()):
        s["critic_result"] = cn.run_critic(s)
    s["critic_verdict"] = "pass"
    msg = cn.build_message(s, after_rejection=False)
    assert msg.startswith("결론: 휴족시간 18매입 1개") and "이유:" in msg and "대안: 샤론파스" in msg
    assert "8,854원" in msg                           # 엔화 상품 + 원화 환산


def test_keep_original_and_rejection_messages_differ_by_scenario():
    base = {"critic_verdict": "keep_original", "critic_result": {"details": [
        {"rule": "PA1_여행예산_초과", "severity": "critical", "message": "[PA1] 남은 예산을 넘습니다."}]}}
    buy = cn.build_message({**base, "request_type": "purchase_consultation"}, False)
    assert "보류" in buy and "남은 예산" in buy and "[PA1]" not in buy
    assert "확정하지" in cn.build_message({**base, "request_type": "trip_planning"}, False)
    assert "원래 일정" in cn.build_message({"request_type": "morning_briefing"}, True)
    assert "넣어 둘게요" in cn.build_message({"request_type": "purchase_consultation"}, True)


def test_warn_message_starts_with_warning_and_trip_lists_days():
    s = {"request_type": "trip_planning", "critic_verdict": "warn", "draft_proposal": trip_plan(),
         "context_data": TRIP_CTX, "critic_result": {"details": [
             {"rule": "T3_입력에없는_장소", "severity": "high", "message": "[T3] 입력에 없는 장소"}]}}
    msg = cn.build_message(s, False)
    assert msg.startswith("⚠️") and "3일 일정" in msg and "2026-12-02" in msg


def test_agent_instructions_stay_out_of_user_message():
    """11/29 리드 피드백: PB3 같은 에이전트용 지시문은 사용자 문구에 없고 '자세히 보기'(details)에만"""
    s = purchase_state(advise(choice={**CHOICE, "daily_usage": 2}))
    s["critic_verdict"] = "pass"
    s["critic_result"] = {"details": [
        {"rule": "PB3_기준_근거없음", "severity": "medium", "message": "[PB3] 구매 기준(criteria)에 데이터 출처를 명시하여 수정하세요"},
        {"rule": "PA5_최소포장_남는양", "severity": "low", "message": "[PA5] 가장 작은 포장(18매) 1개라 필요량 4매보다 14매가 남습니다."}]}
    msg = cn.build_message(s, False)
    assert "criteria" not in msg and "수정하세요" not in msg
    assert msg.count("남") and "참고:" not in msg          # 남는 양은 이유 줄에만 한 번


def test_warn_uses_plain_words_not_raw_feedback():
    s = purchase_state()
    s["critic_verdict"] = "warn"
    s["critic_result"] = {"details": [{"rule": "PB4_남은일정과_반대", "severity": "high",
                                       "message": "[PB4] quantity_detail.heavy_walking_dates를 trip_schedule과 맞추세요"}]}
    msg = cn.build_message(s, False)
    assert msg.startswith("⚠️") and "남은 일정과 맞지 않을 수 있어요" in msg and "heavy_walking_dates" not in msg


def test_user_notes_show_only_user_facing_items():
    s = {"request_type": "trip_planning", "critic_verdict": "pass", "draft_proposal": trip_plan(),
         "context_data": TRIP_CTX, "critic_result": {"details": [
             {"rule": "T2_가고싶은곳_누락", "severity": "medium", "message": "[T2] unresolvable_warnings에 이유 없음"},
             {"rule": "B3_이유_누락", "severity": "medium", "message": "[B3] 이유를 적으세요"}]}}
    msg = cn.build_message(s, False)
    assert "넣지 못한 곳이 있어요" in msg and "unresolvable_warnings" not in msg and "이유를 적으세요" not in msg


# ---------- 그래프에서 실제 Critic 사용 ----------
def test_graph_with_real_critic_reaches_approval():
    from helpers import load_graph, run
    g = load_graph(name="g_real_critic")
    os.environ["CRITIC_MODE"] = "real"
    saved = cr.impulse_signals
    cr.impulse_signals = lambda *_a, **_k: []      # 실행 시각(23시 이후)에 따라 PA2가 걸리지 않도록 고정
    try:
        cfg, n = run(g.app, "real-critic", {"request_type": "purchase_consultation"})
    finally:
        os.environ["CRITIC_MODE"] = "dummy"
        cr.impulse_signals = saved
    st = g.app.get_state(cfg)
    assert n.count("critic") == 1 and st.next == ("user_approval",)    # 데모 제안은 한 번에 통과
    assert st.values["critic_verdict"] == "pass" and st.values["critic_result"]["target_agent"] is None
    assert st.values["final_response"].startswith("결론:")


if __name__ == "__main__":
    tests = [(k, v) for k, v in dict(globals()).items() if k.startswith("test_") and callable(v)]
    failed = 0
    for name, fn in tests:
        try:
            fn(); print("PASS", name)
        except Exception as e:
            failed += 1; print("FAIL", name, "->", repr(e)[:300])
    print(f"\n{len(tests) - failed}/{len(tests)} passed")
    raise SystemExit(1 if failed else 0)
