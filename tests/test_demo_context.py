"""시연 데이터(CONTEXT_SOURCE=demo) 테스트 — 지인 님 데모 초안, 장면별 기준 날짜. 실행: python tests/test_demo_context.py"""
import os
from datetime import date
from helpers import load_graph, quiet
import critic_rules as cr

g = load_graph()
START = date(2026, 12, 5)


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
