"""시연 데이터(CONTEXT_SOURCE=demo) 테스트 — 지인 님 데모 초안, 장면별 기준 날짜. 실행: python tests/test_demo_context.py"""
import os
import json
import tempfile
from datetime import date
from helpers import load_graph, quiet
import critic_rules as cr

g = load_graph()
START = date(2026, 12, 5)
NO_FILE = os.path.join(tempfile.gettempdir(), "no_such_samsung_export.json")
os.environ["SAMSUNG_HEALTH_JSON"] = NO_FILE        # 기본: 삼성 헬스 파일 없음 (로컬 개인 파일과 무관하게 같은 결과)

# 형식 확인용 가짜 삼성 헬스 변환 결과 (실제 개인 기록 아님)
FAKE_EXPORT = {"biometrics": {
    "recent": [{"date": f"2026-11-{d:02d}", "sleep_hours": h, "sleep_score": 70, "fatigue_level": None,
                "steps": st, "distance_km": round(st * 0.0007, 3)}
               for d, h, st in [(7, None, 8000), (8, 6.9, 4000), (9, 5.6, 3700), (10, None, 1800),
                                (11, 4.4, 5700), (12, None, 8500), (13, 7.6, 2500)]],
    "steps_today": 2500, "hourly_steps": [{"hour": h, "steps": 0} for h in range(24)]},
    "metadata": {"as_of_date": "2026-11-13"}}


def with_samsung(fn):
    path = os.path.join(tempfile.mkdtemp(), "biometrics_local.json")
    with open(path, "w", encoding="utf-8") as f:
        json.dump(FAKE_EXPORT, f)
    os.environ["SAMSUNG_HEALTH_JSON"] = path
    try:
        return fn()
    finally:
        os.environ["SAMSUNG_HEALTH_JSON"] = NO_FILE


def ctx(scene):
    return g.build_demo_context(scene, trip_start=START)


def test_scene_dates():
    assert ctx("before_trip")["today"] == "2026-12-04"            # 여행 전날
    assert ctx("day2_morning")["today"] == ctx("day2_evening")["today"] == "2026-12-06"
    t = ctx("day2_morning")["trip"]
    assert (t["start_date"], t["end_date"], t["budget"], t["currency"]) == ("2026-12-05", "2026-12-07", 800000, "KRW")


def test_before_trip_has_no_schedule_yet():
    c = ctx("before_trip")
    assert c["calendar_events"] == [] and c["trip_schedule"] == []
    assert len(c["trip"]["wishlist"]["places"]) == 5 and len(c["weather"]) == 3


def test_day2_today_only_calendar_and_full_trip_schedule():
    c = ctx("day2_morning")
    assert {e["id"][:6] for e in c["calendar_events"]} == {"evt_d2"}           # 오늘(2일 차) 일정만
    assert [d["date"] for d in c["trip_schedule"]] == ["2026-12-05", "2026-12-06", "2026-12-07"]
    assert all(e["walking_level"] in ("많음", "보통", "적음") for d in c["trip_schedule"] for e in d["events"])
    assert [r["fatigue_level"] for r in c["biometrics"]["recent"]] == [2, 4, 5]


def test_evening_purchase_counts_today_and_tomorrow_as_heavy():
    c = ctx("day2_evening")
    heavy = cr.remaining_heavy_dates(c["trip_schedule"], c["today"])["heavy"]
    assert heavy == ["2026-12-06", "2026-12-07"]                   # 오늘 밤 + 3일 차 → 2일 × 하루 2매 = 4매


def test_collector_picks_scene_from_request_type():
    old = os.environ.get("CONTEXT_SOURCE")
    os.environ["CONTEXT_SOURCE"] = "demo"
    try:
        for req, scene in [("trip_planning", "before_trip"), ("morning_briefing", "day2_morning"),
                           ("purchase_consultation", "day2_evening")]:
            out = quiet(g.context_collector_node, {"request_type": req})["context_data"]
            assert out["demo_scene"] == scene and set(out["data_sources"].values()) == {"demo"}
    finally:
        os.environ["CONTEXT_SOURCE"] = old


def test_consult_time_fixed_so_evening_is_not_late_night():
    assert ctx("day2_evening")["now"] == "20:30" and ctx("day2_morning")["now"] == "08:00"
    assert cr.impulse_signals(ctx("day2_evening")) == []          # 23시 이후에 녹화해도 심야(PA2)로 보지 않음


def test_transport_mode_on_every_event():
    c = ctx("day2_evening")
    events = c["calendar_events"] + [e for d in c["trip_schedule"] for e in d["events"]]
    assert all(e["transport_mode"] in ("도보", "대중교통", "택시", "기타") for e in events)
    assert {e["id"]: e["transport_mode"] for e in c["calendar_events"]}["evt_d2_1"] == "대중교통"


def test_steps_add_up_and_follow_today_schedule():
    for scene in ("day2_morning", "day2_evening"):
        b = ctx(scene)["biometrics"]
        assert sum(r["steps"] for r in b["hourly_steps"]) == b["steps_today"] == b["recent"][-1]["steps"]
        assert all(0 <= r["hour"] <= 23 for r in b["hourly_steps"])
        assert all(r["distance_km"] > 0 for r in b["recent"])
    evening = ctx("day2_evening")["biometrics"]["hourly_steps"]
    assert min(r["hour"] for r in evening) == 8 and max(r["hour"] for r in evening) == 19   # USJ 08:30~20:00
    assert "hourly_steps" not in ctx("before_trip")["biometrics"]


def test_meals_today_only_today():
    assert ctx("before_trip")["meals_today"] == []
    assert len(ctx("day2_morning")["meals_today"]) == 1
    meals = ctx("day2_evening")["meals_today"]
    assert [m["food"] for m in meals][-1] == "라멘" and all(m["time"] <= "20:30" for m in meals)


def test_retrospective_uses_evening_scene_with_today_spending():
    assert g.DEMO_SCENE_BY_REQUEST["retrospective"] == "day2_evening"
    c = ctx("day2_evening")
    today_records = [r for r in c["spending"]["records"] if r["purchase_date"] == c["today"]]
    assert len(today_records) == 3 and all(r["category"] == "식품" for r in today_records)


def test_samsung_export_fills_only_days_before_trip():
    c = with_samsung(lambda: ctx("day2_evening"))
    recent = c["biometrics"]["recent"]
    assert [r["date"] for r in recent][:7] == [f"2026-11-{d:02d}" for d in range(28, 31)] + [f"2026-12-0{d}" for d in range(1, 5)]
    assert [r["steps"] for r in recent[:7]] == [8000, 4000, 3700, 1800, 5700, 8500, 2500]   # 실제 기록 그대로
    assert recent[0]["original_date"] == "2026-11-07" and recent[1]["fatigue_level"] is None
    assert [r["steps"] for r in recent[7:]] == [21500, 24000]          # 여행 중은 시연 이야기 그대로
    assert c["biometrics"]["steps_today"] == 24000 and cr.impulse_signals(c) == []


def test_samsung_export_is_today_for_before_trip_scene():
    c = with_samsung(lambda: ctx("before_trip"))
    b = c["biometrics"]
    assert b["recent"][-1]["date"] == c["today"] == "2026-12-04" and b["steps_today"] == 2500
    assert len(b["hourly_steps"]) == 24


def test_missing_samsung_values_stay_empty_and_collector_marks_source():
    old = os.environ.get("CONTEXT_SOURCE")
    os.environ["CONTEXT_SOURCE"] = "demo"
    try:
        out = with_samsung(lambda: quiet(g.context_collector_node, {"request_type": "morning_briefing"}))["context_data"]
    finally:
        os.environ["CONTEXT_SOURCE"] = old
    assert out["data_sources"]["biometrics"] == "demo+samsung_health"
    assert [r["sleep_hours"] for r in out["biometrics"]["recent"]][:4] == [None, 6.9, 5.6, None]   # 없는 값은 지어내지 않음


def test_demo_has_same_keys_as_format_example():
    assert set(g.build_dummy_context()) <= set(ctx("day2_evening"))


if __name__ == "__main__":
    tests = [(k, v) for k, v in dict(globals()).items() if k.startswith("test_") and callable(v)]
    failed = 0
    for name, fn in tests:
        try:
            fn(); print("PASS", name)
        except Exception as e:
            failed += 1; print("FAIL", name, "->", repr(e)[:200])
    print(f"\n{len(tests) - failed}/{len(tests)} passed")
    raise SystemExit(1 if failed else 0)
