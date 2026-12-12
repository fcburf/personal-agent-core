"""구매 상담 확장(주의 안내·다른 여행지) + 저녁 회고(당일) 테스트 (LLM 호출 없음)
실행: python tests/test_purchase_expand.py  또는  pytest tests

장면 3개를 데이터로 확인한다.
  ① 음식 주의   : 방콕, 점심에 두리안 → "저녁에 맥주 마셔도 돼?" (구매 요청 아님 → 주의 안내만)
  ② 다른 여행지 : 방콕 더운 야외 관광 → 선크림 추천 (THB → KRW 환산, 예정 님 상품 형식)
  ③ 저녁 회고   : 오사카 2일 차 저녁 → 오늘 걸음·수면·지출·먹은 것 + 내일 제안
"""
import contextlib
import io
import os
import sys
import types
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
for p in (str(ROOT), str(ROOT / "tests")):
    if p not in sys.path:
        sys.path.insert(0, p)

os.environ.pop("PURCHASE_CAUTIONS_LLM", None)
os.environ.pop("RECALL_LLM", None)

from test_purchase_advisor import FakeLLM, demo_context, INTENT, CHOICE, DEMO_MESSAGE   # noqa: E402
import purchase_nodes as pn            # noqa: E402  (test_purchase_advisor가 가짜 config로 이미 불러옴)
import purchase_cautions as pc         # noqa: E402
import critic_rules as cr              # noqa: E402
import purchase_demo_scenes as pds     # noqa: E402

_fake_config = types.ModuleType("config")
_fake_config.llm_small, _fake_config.llm_large = FakeLLM(), FakeLLM()
_saved = sys.modules.get("config")
sys.modules["config"] = _fake_config
import recall_nodes as rn              # noqa: E402
if _saved is not None:
    sys.modules["config"] = _saved
else:
    sys.modules.pop("config", None)

from langchain_core.messages import HumanMessage  # noqa: E402


def quiet(fn, *a, **k):
    with contextlib.redirect_stdout(io.StringIO()):
        return fn(*a, **k)


# ---------- 장면 데이터 ----------
def osaka_evening(**over):
    """오사카 2일 차 저녁 (리드 시연 데이터 day2_evening과 같은 값)"""
    ctx = demo_context()
    for day, modes in zip(ctx["trip_schedule"], (["대중교통"], ["대중교통", "도보"], ["도보", "도보"])):
        for ev, mode in zip(day["events"], modes):
            ev["transport_mode"] = mode
    ctx["calendar_events"] = [dict(e, start_time="09:30", end_time="19:00") for e in ctx["trip_schedule"][1]["events"]]
    ctx["biometrics"]["steps_today"] = 24000
    ctx["biometrics"]["recent"][2].update(steps=24000, distance_km=17.3)
    ctx["meals_today"] = [{"time": "07:30", "food": "편의점 샌드위치·커피"}, {"time": "12:40", "food": "버거 세트"},
                          {"time": "19:30", "food": "라멘", "place": "난바"}]
    ctx["weather"] = [{"date": "2026-12-02", "condition": "흐림", "temp_min_c": 9, "temp_max_c": 15},
                      {"date": "2026-12-03", "condition": "맑음", "temp_min_c": 10, "temp_max_c": 16}]
    ctx["spending"] = {"trip_spent": 121600, "data_quality": "ok", "records": [
        {"item_name": "타코야키", "category": "식품", "price": 800, "currency": "JPY", "purchase_date": "2026-12-01"},
        {"item_name": "USJ 버거 세트", "category": "식품", "price": 2400, "currency": "JPY", "purchase_date": "2026-12-02"},
        {"item_name": "난바 라멘", "category": "식품", "price": 1100, "currency": "JPY", "purchase_date": "2026-12-02"}]}
    ctx.update(over)
    return ctx


def bangkok_afternoon(**over):
    return pds.bangkok_afternoon(today="2026-12-20", **over)


DURIAN = {"signal": "meals", "basis": "오늘 먹은 것 12:30 두리안",
          "text": "두리안을 먹은 날에는 술을 함께 마시지 않는 것이 좋다고 일반적으로 알려져 있어요. 오늘 저녁 음주는 피하는 걸 권해요."}


def advise(ctx, message, intent, choice=None, cautions=None, **state):
    pn.llm_small = FakeLLM({"PurchaseIntent": intent})
    pn.llm_large = FakeLLM({"AdvisorChoice": choice or CHOICE})
    pc.llm_small = FakeLLM({"CautionOutput": {"cautions": cautions or []}})
    s = {"messages": [HumanMessage(content=message)], "context_data": ctx, **state}
    return quiet(pn.purchase_advisor_node, s)["draft_proposal"]


# ---------- 상황 신호 ----------
def test_signals_only_contain_data_that_exists():
    s = pc.collect_signals(bangkok_afternoon())
    assert set(s) == {"condition", "transport", "meals", "weather", "destination"}
    assert s["transport"]["date"] == "2026-12-21" and s["transport"]["transit_km"] == 160
    assert s["meals"][0]["food"] == "두리안" and s["weather"]["today"]["temp_max_c"] == 34
    assert pc.collect_signals({"today": "2026-12-20"}) == {}                 # 없는 값은 만들지 않음


def test_rule_cautions_cover_heat_rain_and_long_transit():
    texts = " ".join(c["text"] for c in pc.rule_cautions(pc.collect_signals(bangkok_afternoon())))
    assert "기온이 높아요" in texts and "비 예보" in texts and "장거리 이동" in texts


def test_same_weather_caution_for_today_and_tomorrow_is_merged_into_one():
    cautions = pc.rule_cautions(pc.collect_signals(bangkok_afternoon()))      # 오늘 34℃, 내일 32℃ 둘 다 더움
    hot = [c for c in cautions if "기온이 높아요" in c["text"]]
    assert len(hot) == 1 and hot[0]["text"].startswith("오늘·내일 낮 기온이 높아요")
    assert "2026-12-20" in hot[0]["basis"] and "2026-12-21" in hot[0]["basis"]
    rain = [c for c in cautions if "비 예보" in c["text"]]
    assert len(rain) == 1 and rain[0]["text"].startswith("내일 비 예보")       # 내일만 소나기


def test_rule_cautions_pass_the_critic_health_filter():
    for ctx in (bangkok_afternoon(), osaka_evening()):
        built = pc.build_cautions("", ctx, use_llm=False)
        assert built["cautions"] and cr.health_assertions({"cautions": built["cautions"]}) == []


def test_osaka_evening_gets_tired_legs_caution_with_basis():
    built = pc.build_cautions("", osaka_evening(), use_llm=False)
    assert any(d["signal"] == "condition" and "24,000보" in d["basis"] for d in built["caution_details"])


# ---------- Gemini 주의 안내 걸러내기 (PB5) ----------
def test_assertive_health_claims_and_dosage_are_dropped():
    bad = [{"signal": "meals", "text": "두리안과 술을 함께 먹으면 반드시 복통이 생깁니다.", "basis": "오늘 먹은 것 두리안"},
           {"signal": "meals", "text": "소화제를 2알씩 드세요.", "basis": "오늘 먹은 것 팟타이"}]
    pc.llm_small = FakeLLM({"CautionOutput": {"cautions": bad + [DURIAN]}})
    built = quiet(pc.build_cautions, "저녁에 맥주 마셔도 돼?", bangkok_afternoon())
    assert [d["text"] for d in built["caution_details"] if d["signal"] == "meals"] == [DURIAN["text"]]


def test_caution_without_real_signal_is_dropped():
    ctx = bangkok_afternoon()
    ctx.pop("meals_today")                                                   # 먹은 것 데이터가 없는데 음식 주의를 지어냄
    pc.llm_small = FakeLLM({"CautionOutput": {"cautions": [DURIAN, {"signal": "기분", "text": "x", "basis": "y"}]}})
    built = quiet(pc.build_cautions, "저녁에 맥주 마셔도 돼?", ctx)
    assert all(d["signal"] in ("weather", "transport", "condition") for d in built["caution_details"])


def test_llm_off_or_failing_still_gives_rule_cautions():
    pc.llm_small = FakeLLM(fail=True)
    assert quiet(pc.build_cautions, "", bangkok_afternoon())["cautions"]
    os.environ["PURCHASE_CAUTIONS_LLM"] = "off"
    try:
        pc.llm_small = FakeLLM({"CautionOutput": {"cautions": [DURIAN]}})
        built = pc.build_cautions("", bangkok_afternoon())
        assert built["cautions"] and all(d["signal"] != "meals" for d in built["caution_details"])
    finally:
        os.environ.pop("PURCHASE_CAUTIONS_LLM")


# ---------- 장면 ① 음식 주의 (구매 요청 아님) ----------
FOOD_INTENT = {"item": "저녁 음주", "category": "식품", "purchase_context": "점심에 두리안을 먹었고 저녁에 맥주를 마시고 싶음",
               "relevant_product_ids": [], "usage_driver": "one_time", "is_urgent_need": False, "wants_purchase": False}


def test_food_scene_gives_caution_only_and_never_recommends_a_product():
    p = advise(bangkok_afternoon(), pds.DEMO_SENTENCES["bangkok_food"], FOOD_INTENT, cautions=[DURIAN])
    assert p["advice_only"] is True and p["decision"] == "hold" and p["recommended"] is None and p["candidates"] == []
    assert "두리안" in p["cautions"][0] and "근거: 오늘 먹은 것 12:30 두리안" in p["cautions"][0]
    assert p["revisit_condition"]                                           # PD1
    assert cr.check_purchase(p, bangkok_afternoon()) == []                  # Critic 코드 검사 통과 (PB5 포함)


# ---------- 장면 ② 다른 여행지 (방콕, THB) ----------
HEAT_INTENT = {"item": "선크림", "category": "뷰티", "purchase_context": "방콕 야외 관광 중 햇빛이 강함",
               "relevant_product_ids": ["BKK_LOCAL_HEAT_03"], "usage_driver": "one_time", "is_urgent_need": False}


def test_bangkok_scene_recommends_in_thb_and_compares_budget_in_krw():
    p = advise(bangkok_afternoon(), pds.DEMO_SENTENCES["bangkok_heat"], HEAT_INTENT,
               choice={**CHOICE, "chosen_id": "BKK_LOCAL_HEAT_03"})
    rec = p["recommended"]
    assert p["decision"] == "recommend" and rec["currency"] == "THB" and rec["quantity"] == 1
    assert rec["total_in_trip_currency"] == round(149 * 40.0)               # 시연용 고정 환율 (FX_THB_KRW로 변경)
    assert p["budget_check"]["remaining"] == 440000 and p["budget_check"]["currency"] == "KRW"
    assert any("기온이 높아요" in c for c in p["cautions"])                  # 추천과 주의 안내가 함께 나옴
    assert any(e.startswith("신호[날씨]") for e in p["evidence"]) and any("태국 방콕" in e for e in p["evidence"])


def test_unknown_currency_skips_budget_instead_of_guessing():
    ctx = bangkok_afternoon(products=[{"id": "K", "name": "코끼리 키링", "price": 120, "currency": "XYZ", "unit_count": 1}])
    intent = {**HEAT_INTENT, "item": "키링", "category": "기념품", "relevant_product_ids": ["K"]}
    p = advise(ctx, "코끼리 키링 하나 살까?", intent, choice={**CHOICE, "chosen_id": "K"})
    # 환율을 모르는 통화는 금액을 지어내지 않는다: 환산값·예산 판정이 비어 있어야 하고,
    # 추천하더라도 환산 총액 없이 한다 (실시간 환율 모듈이 붙으면 아예 추천 후보에서 빠져도 된다)
    for c in p["candidates"]:
        if c["id"] == "K":
            assert c["total_in_trip_currency"] is None and c["within_budget"] is None
    rec = p["recommended"]
    assert rec is None or rec["name"] != "코끼리 키링" or rec["total_in_trip_currency"] is None


def test_osaka_purchase_still_works_and_now_carries_cautions():
    p = advise(osaka_evening(), DEMO_MESSAGE, INTENT)
    assert p["recommended"]["name"] == "휴족시간 18매입" and p["quantity_detail"]["needed_units"] == 12
    assert p["cautions"] and "signals" in p and cr.health_assertions(p) == []


# ---------- 장면 ③ 저녁 회고 (당일) ----------
def review(ctx, llm=None, **state):
    rn.llm_small = llm or FakeLLM(fail=True)
    return quiet(rn.recall_interview_node, {"messages": [HumanMessage(content="오늘 하루 회고하자")],
                                            "context_data": ctx, **state})["draft_proposal"]


def test_daily_review_has_agreed_shape_and_passes_critic_code_checks():
    ctx = osaka_evening()
    r = review(ctx)
    assert r["recall_stage"] == "daily" and r["summary"] and len(r["questions"]) <= 2
    assert all(set(t) == {"target", "text", "basis"} and t["target"] in ("일정", "구매") for t in r["tomorrow_tips"])
    assert cr.check_recall(r, ctx) == []
    assert cr.detect_proposal_type(r) == "retrospective"


def test_daily_review_uses_exact_numbers_from_data():
    r = review(osaka_evening())
    assert "24,000보" in r["summary"] and "17.3km" in r["summary"] and "5.17시간" in r["summary"]
    assert "3,500 JPY" in r["summary"] and "678,400 KRW" in r["summary"]      # 오늘 지출 2건 합계, 남은 예산
    assert "라멘" in r["summary"] and "타코야키" not in r["summary"]           # 어제 산 것은 오늘 회고에 넣지 않음
    assert r["facts"]["spent_today"] == {"JPY": 3500}


def test_tomorrow_tips_follow_tomorrows_schedule():
    r = review(osaka_evening())
    tip = next(t for t in r["tomorrow_tips"] if t["target"] == "일정")
    assert "많이 걷는 일정" in tip["text"] and "도톤보리" in tip["basis"] and "24,000보" in tip["basis"]
    ctx = osaka_evening()
    for ev in ctx["trip_schedule"][2]["events"]:
        ev["walking_level"] = "적음"
    tip = next(t for t in review(ctx)["tomorrow_tips"] if t["target"] == "일정")
    assert "많이 걷는 일정이 없어요" in tip["text"]                            # RD2: 내일 일정과 반대되지 않게


def test_polished_summary_is_used_only_when_numbers_match():
    good = FakeLLM({"ReviewText": {"summary": "오늘은 24,000보(17.3km)를 걸으셨어요. 지난밤에는 5.17시간 주무셨어요."}})
    assert review(osaka_evening(), llm=good)["summary"].startswith("오늘은 24,000보(17.3km)를 걸으셨어요")
    wrong = FakeLLM({"ReviewText": {"summary": "오늘은 30,000보를 걸으셨어요."}})    # RB3: 실제 24,000보
    assert "24,000보" in review(osaka_evening(), llm=wrong)["summary"]
    harsh = FakeLLM({"ReviewText": {"summary": "오늘 24,000보를 걸어 반드시 근육통이 생깁니다."}})   # RB5
    assert "근육통" not in review(osaka_evening(), llm=harsh)["summary"]


def test_review_without_data_does_not_invent_anything():
    r = review({"today": "2026-12-02"})
    assert r["summary"] == "" and r["tomorrow_tips"] == [] and len(r["questions"]) == 1
    assert r["facts"] == {"date": "2026-12-02", "is_last_day": False}


def test_bangkok_scene_has_every_context_key_the_graph_uses():
    ctx = pds.bangkok_afternoon()
    for k in ("today", "active_hours", "trip", "calendar_events", "tasks", "trip_schedule", "biometrics",
              "weather", "spending", "products", "meals_today", "now"):
        assert k in ctx, k
    assert ctx["trip_schedule"][0]["date"] == ctx["today"] and cr.check_recall(review(ctx), ctx) == []


def test_last_day_has_no_tomorrow_shopping_tip_and_modify_feedback_is_kept_verbatim():
    ctx = osaka_evening(today="2026-12-03")
    r = review(ctx, user_decision={"status": "modify", "feedback": "내일 제안은 빼줘"})
    assert not any("내일 쇼핑" in t["text"] for t in r["tomorrow_tips"]) and r["comment"] == "내일 제안은 빼줘"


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
