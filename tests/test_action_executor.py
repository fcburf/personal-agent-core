"""승인 후 기록(action_executor) 테스트. 실제 캘린더는 부르지 않음. 실행: python tests/test_action_executor.py"""
import os
import sqlite3
import tempfile
from pathlib import Path
from helpers import load_graph, run, quiet

g = load_graph()

TRIP = {"request_type": "trip_planning", "context_data": {"trip": {"trip_id": "trip_osaka"}},
        "draft_proposal": {"trip_id": "trip_osaka", "days": [
            {"date": "2026-11-29", "walking_level": "많음", "schedule_blocks": [
                {"id": "b1", "title": "후시미 이나리 신사", "start_time": "10:30", "end_time": "12:00",
                 "task_type": "flexible", "walking_level": "많음"},
                {"id": "b2", "title": "점심", "start_time": "12:00", "end_time": "13:00", "task_type": "break"},
                {"id": "b3", "title": "기요미즈데라", "start_time": "13:00", "end_time": "15:00",
                 "task_type": "flexible"}]}]}}          # 블록 도보량 없음 → 날짜 값(많음)

MORNING = {"request_type": "morning_briefing",
           "context_data": {"today": "2026-11-30", "data_sources": {"calendar_events": "live"},
                            "calendar_events": [{"id": "evt_dinner", "title": "도톤보리 저녁"}]},
           "draft_proposal": {"date": "2026-11-30",
                              "schedule_blocks": [{"id": "evt_dinner", "start_time": "17:30", "end_time": "19:00"},
                                                  {"id": "task_1", "start_time": "20:00", "end_time": "21:00"}],
                              "changed_items": [{"id": "evt_dinner", "title": "도톤보리 저녁"},
                                                {"id": "task_1", "title": "짐 싸기"}]}}   # 할 일은 캘린더 이동 대상 아님


class env:
    """ACTION_WRITE 값을 잠깐 바꿨다가 되돌림"""
    def __init__(self, value): self.value = value
    def __enter__(self):
        self.old = os.environ.get("ACTION_WRITE")
        if self.value is None: os.environ.pop("ACTION_WRITE", None)
        else: os.environ["ACTION_WRITE"] = self.value
    def __exit__(self, *a):
        if self.old is None: os.environ.pop("ACTION_WRITE", None)
        else: os.environ["ACTION_WRITE"] = self.old


def test_trip_plan_registers_blocks_with_walking_level_and_skips_breaks():
    acts = g.plan_actions(TRIP)
    assert [a["args"]["title"] for a in acts] == ["후시미 이나리 신사", "기요미즈데라"]
    assert acts[0]["args"] == {"trip_id": "trip_osaka", "title": "후시미 이나리 신사",
                               "start": "2026-11-29 10:30", "end": "2026-11-29 12:00", "walking_level": "많음"}
    assert acts[1]["args"]["walking_level"] == "많음"


def test_morning_moves_only_original_calendar_events():
    acts = g.plan_actions(MORNING)
    assert len(acts) == 1 and acts[0]["kind"] == "calendar.move_event"
    assert acts[0]["args"] == {"event_id": "evt_dinner", "new_start": "2026-11-30 17:30",
                               "new_end": "2026-11-30 19:00"}


def test_default_is_plan_only_no_writes():
    called = []
    g.run_action = lambda a, s: called.append(a)
    with env(None):
        out = quiet(g.action_executor_node, TRIP)
    assert not called and {e["status"] for e in out["action_log"]} == {"planned"}
    assert "시연 모드" in out["final_response"]


def test_write_on_runs_actions_and_one_failure_does_not_stop():
    def fake(a, s):
        if a["args"].get("title") == "기요미즈데라":
            raise RuntimeError("네트워크 오류")
        return "gcal_123"
    g.run_action = fake
    with env("on"):
        out = quiet(g.action_executor_node, TRIP)
    assert [e["status"] for e in out["action_log"]] == ["done", "failed"]
    assert out["action_log"][0]["result"] == "gcal_123" and "네트워크" in out["action_log"][1]["reason"]


def test_move_skipped_when_calendar_is_dummy():
    g.run_action = lambda a, s: "should-not-run"
    st = dict(MORNING, context_data=dict(MORNING["context_data"], data_sources={"calendar_events": "dummy"}))
    with env("on"):
        out = quiet(g.action_executor_node, st)
    assert out["action_log"][0]["status"] == "skipped"


def test_purchase_approval_saves_row_to_db():
    import db_init
    path = Path(tempfile.mkdtemp()) / "t.db"
    old = db_init.DB_PATH
    db_init.DB_PATH = path
    gp = load_graph(name="g_purchase")          # run_action은 진짜 그대로 (서경 님 save_purchase_decision)
    try:
        with env("on"):
            cfg, n = run(gp.app, "buy-save", {"request_type": "purchase_consultation"}, [{"status": "approved"}])
        st = gp.app.get_state(cfg).values
        assert st["action_log"][0]["status"] == "done", st["action_log"]
        con = sqlite3.connect(path)
        assert con.execute("SELECT item, user_response FROM purchase_decisions").fetchone() == ("다리 피로 회복 패치", "approved")
        con.close()
    finally:
        db_init.DB_PATH = old


def test_graph_approve_path_fills_action_log():
    gg = load_graph(name="g_log")
    with env(None):
        cfg, n = run(gg.app, "trip-log", {"request_type": "trip_planning"}, [{"status": "approved"}])
    log = gg.app.get_state(cfg).values["action_log"]
    assert n[-1] == "action_executor" and log and log[0]["kind"] == "calendar.add_trip_event"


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
