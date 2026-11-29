"""화면(streamlit_app.py)이 그래프 결과에서 값을 꺼내는 도우미 (검증·소통·화면 · 원형)

Streamlit 없이도 테스트할 수 있도록 화면 코드와 분리했다 (tests/test_ui_helpers.py).
- 진행 단계: app.stream()이 노드마다 넘기는 {노드 이름: 바뀐 값} → 사람이 읽는 단계 이름
- 전후 비교 표: calendar_events(원래) ↔ draft_proposal.schedule_blocks(새 일정)를 id로 맞대기
- 자세히 보기: Critic 검사 회차별 판정·걸린 조건·재작업 횟수
"""
from typing import Any, Dict, List, Optional

NODE_LABELS = {
    "supervisor": "요청 종류 판별",
    "context_collector": "맥락 수집 (여행·캘린더·수면·날씨)",
    "condition_analyzer": "컨디션 분석",
    "planner": "일정 계획",
    "purchase_advisor": "구매 상담",
    "recall_interview": "회고 질문 만들기",
    "critic": "검토 (Critic)",
    "communicator": "답변 정리",
    "user_approval": "사용자 결정 반영",
    "action_executor": "캘린더·기록 반영",
}

REQUEST_LABELS = {
    "trip_planning": "여행 일정 정리",
    "morning_briefing": "아침 브리핑",
    "purchase_consultation": "구매 상담",
    "retrospective": "저녁 회고",
    "general": "일반 대화",
}

VERDICT_LABELS = {
    "pass": "통과",
    "rework": "반려 → 재작업",
    "warn": "경고 붙여 전달",
    "keep_original": "제안 보류 (원래대로)",
}

# 리드 확정 (11/28): 구매 거절 이유 태그 → user_decision["reason_tags"]
REASON_TAGS = ["가격", "수량", "이미 있음", "필요 없음", "브랜드", "기타"]

STATUS_LABELS = {"kept": "유지", "moved": "이동", "reduced": "축소", "proposed": "이동 제안", "added": "추가"}


def step_label(node: str, update: Optional[Dict[str, Any]]) -> str:
    """진행 단계 한 줄. Critic은 판정까지, 요청 판별은 요청 종류까지 붙인다."""
    label = NODE_LABELS.get(node, node)
    u = update or {}
    if node == "supervisor" and u.get("request_type"):
        label += f" → {REQUEST_LABELS.get(u['request_type'], u['request_type'])}"
    if node == "critic" and u.get("critic_verdict"):
        cr = u.get("critic_result") or {}
        rules = ", ".join(r.split("_")[0] for r in cr.get("violated_rules") or [])
        label += f" → {VERDICT_LABELS.get(u['critic_verdict'], u['critic_verdict'])}"
        if rules:
            label += f" ({rules})"
    return label


def critic_round(update: Dict[str, Any], round_no: int) -> Dict[str, Any]:
    """Critic 노드 결과 하나를 '자세히 보기' 한 회차로."""
    cr = update.get("critic_result") or {}
    return {
        "round": round_no,
        "verdict": update.get("critic_verdict"),
        "verdict_label": VERDICT_LABELS.get(update.get("critic_verdict"), update.get("critic_verdict")),
        "severity": cr.get("severity"),
        "rework_count": update.get("rework_count", 0),
        "llm_check": cr.get("llm_check"),
        "feedback": cr.get("feedback", ""),
        "details": [{"조건": d.get("rule"), "심각도": d.get("severity"), "이유": d.get("message")}
                    for d in cr.get("details") or []],
    }


def _span(item: Optional[dict]) -> str:
    if not item:
        return ""
    s, e = item.get("start_time"), item.get("end_time")
    return f"{s}–{e}" if s and e else (s or "")


def compare_rows(calendar_events: List[dict], schedule_blocks: List[dict]) -> List[Dict[str, str]]:
    """아침 브리핑 전후 비교: 원래 일정과 새 일정을 id로 맞대고, 바뀐 것을 표시한다."""
    original = {str(e.get("id")): e for e in calendar_events or []}
    rows, seen = [], set()
    for b in sorted(schedule_blocks or [], key=lambda x: str(x.get("start_time"))):
        bid = str(b.get("id"))
        seen.add(bid)
        o = original.get(bid)
        if o is None:
            change = STATUS_LABELS.get(b.get("status"), "추가")
        elif _span(o) != _span(b):
            change = STATUS_LABELS.get(b.get("status"), "이동")
        else:
            change = "유지" if b.get("status") in (None, "kept") else STATUS_LABELS.get(b.get("status"), "유지")
        rows.append({"일정": b.get("title") or (o or {}).get("title", bid),
                     "원래": _span(o) or "-", "새 일정": _span(b), "변경": change,
                     "도보": (o or {}).get("walking_level") or b.get("walking_level") or ""})
    for oid, o in original.items():
        if oid not in seen:
            rows.append({"일정": o.get("title", oid), "원래": _span(o), "새 일정": "-", "변경": "빠짐",
                         "도보": o.get("walking_level") or ""})
    return rows


def trip_rows(days: List[dict]) -> List[Dict[str, str]]:
    """여행 일정: 날짜별 블록 (원래 일정이 없으므로 전후 비교 대신 날짜별 표)."""
    rows = []
    for d in days or []:
        label = d.get("day_label") or ""
        for b in d.get("schedule_blocks") or []:
            rows.append({"날짜": f"{d.get('date')} {label}".strip(), "시간": _span(b), "일정": b.get("title", ""),
                         "도보": b.get("walking_level") or d.get("walking_level") or ""})
    return rows


def _money(v, cur) -> str:
    if v is None:
        return "-"
    unit = {"KRW": "원", "JPY": "엔"}.get(str(cur).upper(), f" {cur}")
    return f"{v:,.0f}{unit}"


def candidate_rows(proposal: dict, trip_currency: str = "KRW") -> List[Dict[str, str]]:
    """구매 상담: 비교한 상품 표 (추천한 상품 표시)."""
    rec = (proposal.get("recommended") or {}).get("name")
    rows = []
    for c in proposal.get("candidates") or []:
        within = c.get("within_budget")
        rows.append({
            "상품": c.get("name", ""),
            "가격": _money(c.get("price"), c.get("currency")),
            "수량": f"{c.get('quantity', 1)}개 ({c.get('total_units', c.get('unit_count', ''))}매)",
            "예산 기준 금액": _money(c.get("total_in_trip_currency"), trip_currency),
            "예산 안": {True: "예", False: "초과"}.get(within, "-"),
            "추천": "✅" if c.get("name") == rec else "",
            "메모": c.get("note") or ("필요량보다 많음" if c.get("overbuy") else ""),
        })
    return rows


def result_tables(values: Dict[str, Any]) -> Dict[str, Any]:
    """그래프 최종 상태에서 화면에 그릴 표·요약을 한 번에 꺼낸다."""
    req = values.get("request_type")
    p = values.get("draft_proposal") or {}
    ctx = values.get("context_data") or {}
    out: Dict[str, Any] = {"request_type": req, "briefing_note": None, "table": [], "table_title": None,
                           "data_sources": ctx.get("data_sources") or {}}
    if req == "morning_briefing":
        out["briefing_note"] = p.get("briefing_note")
        out["table"] = compare_rows(ctx.get("calendar_events") or [], p.get("schedule_blocks") or [])
        out["table_title"] = "일정 전후 비교"
    elif req == "trip_planning":
        out["table"] = trip_rows(p.get("days") or [])
        out["table_title"] = "여행 전체 일정"
    elif req == "purchase_consultation":
        out["table"] = candidate_rows(p, (ctx.get("trip") or {}).get("currency") or "KRW")
        out["table_title"] = "비교한 상품"
    return out
