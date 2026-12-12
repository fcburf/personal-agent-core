import json
from typing import Dict, Any, List, Optional, Literal
from datetime import datetime, timedelta
from pydantic import BaseModel, Field
from langchain_core.messages import SystemMessage, HumanMessage
from config import llm_small, llm_large
from state import get_last_user_message

# 플래너 내부 자체 검사 반복 횟수 (첫 시도 포함).
# 그래프 재작업(MAX_REWORK=2)과 곱해져 대형 LLM 호출이 최대 (1+2)×PLANNER_MAX_ATTEMPTS번이 되므로 2로 제한.
PLANNER_MAX_ATTEMPTS = 2


# =====================================================================
# 1. Structured Output 스키마 정의 (아침 브리핑 + 여행 전체 일정)
# =====================================================================
class ConditionAnalysisOutput(BaseModel):
    morning_score: int = Field(description="오전(08~12시) 에너지 점수 (0~100)")
    afternoon_score: int = Field(description="오후(12~18시) 에너지 점수 (0~100)")
    evening_score: int = Field(description="저녁(18~23시) 에너지 점수 (0~100)")
    summary: str = Field(description="입력된 실제 데이터만을 근거로 한 컨디션 한 줄 요약")


class ScheduleBlock(BaseModel):
    id: str = Field(description="원본 캘린더 이벤트 또는 할 일의 고유 ID (휴식/식사 등 신규 블록은 'break_1' 등 부여)")
    start_time: str = Field(description="시작 시각 (HH:MM)")
    end_time: str = Field(description="종료 시각 (HH:MM)")
    duration_minutes: int = Field(description="배치된 소요 시간(분)")
    title: str = Field(description="일정 또는 작업 제목")
    task_type: Literal["fixed", "important", "flexible", "break"] = Field(description="작업 분류")
    status: Literal["kept", "moved", "reduced", "proposed", "added"] = Field(description="상태 (고정 일정 이동 제안은 반드시 'proposed')")
    location: str = Field(
        default="",
        description="원본 calendar_events에 명시된 장소만 그대로 기재. 할 일(tasks)이나 휴식(break) 블록은 입력에 없으면 반드시 빈 문자열('')로 둘 것 (임의 장소 생성 금지)"
    )
    walking_level: Literal["많음", "보통", "적음"] = Field(
        default="보통",
        description="해당 일정 블록의 예상 도보량 ('많음', '보통', '적음')"
    )


class ChangedItem(BaseModel):
    id: str = Field(description="원본 캘린더 이벤트 또는 할 일의 고유 ID")
    title: str = Field(description="변경된 항목 제목")
    change_type: Literal["moved", "reduced", "proposed"] = Field(description="변경 유형")
    before: str = Field(description="기존 시간대 또는 기존 분량")
    after: str = Field(description="변경된 시간대 또는 조정된 분량(어디까지 할지 구체적 명시)")
    reason: str = Field(description="실제 데이터(에너지 점수, 마감일, 제공된 날씨 등)에 기반한 변경 이유 (없는 데이터 언급 절대 금지)")


class PostponedTask(BaseModel):
    id: str = Field(description="원본 할 일의 고유 ID")
    title: str = Field(description="연기된 작업 제목")
    original_deadline: str = Field(description="원래 마감일 (YYYY-MM-DD HH:MM)")
    new_scheduled_date: str = Field(description="새로 배치할 날짜 (YYYY-MM-DD)")
    reason: str = Field(description="연기 사유 (사용자 명시적 휴식 요청 기반)")


class PlannerDraftOutput(BaseModel):
    schedule_blocks: List[ScheduleBlock] = Field(description="하루 전체 일정 블록 (시작 시각 오름차순)")
    changed_items: List[ChangedItem] = Field(description="기존 대비 변경되거나 이동 제안된 항목 목록")
    postponed_tasks: List[PostponedTask] = Field(description="다음 날 이후로 연기된 작업 목록")
    briefing_note: str = Field(
        default="",
        description="오늘 날씨·컨디션·도보량 요약 안내. 오늘 도보량 '많음' 일정이 있으면 반드시 '파스(또는 휴족시간)가 필요할 수 있습니다' 안내 포함"
    )
    unresolvable_warnings: List[str] = Field(
        default_factory=list,
        description="조정 불가 고정 일정과 마감 작업이 물리적으로 겹쳐 해결할 수 없는 경우의 충돌 알림"
    )


# --- 여행 전체 일정 정리(trip_planning) 전용 스키마 (TripPlanProposal) ---
class TripDayBlock(BaseModel):
    id: str = Field(description="일정 블록 고유 ID (예: 'evt_d1_1', 'evt_d1_2', 휴식은 'break_d1_1')")
    start_time: str = Field(description="시작 시각 (HH:MM)")
    end_time: str = Field(description="종료 시각 (HH:MM)")
    duration_minutes: int = Field(description="소요 시간(분)")
    title: str = Field(description="일정 제목 (같은 장소 연속 일정은 하나로 합치거나 세부 활동으로 명확히 구분)")
    task_type: Literal["fixed", "important", "flexible", "break"] = Field(description="블록 유형 (식사/휴식은 'break')")
    location: str = Field(default="", description="방문 장소명 (휴식/이동은 빈 문자열 '' 가능)")
    walking_level: Literal["많음", "보통", "적음"] = Field(description="해당 블록 예상 도보량 ('많음', '보통', '적음')")
    note: str = Field(default="", description="동선·날씨·위시리스트 반영 근거 한 줄")


class TripDayPlan(BaseModel):
    date: str = Field(description="해당 여행 날짜 (YYYY-MM-DD)")
    day_label: str = Field(description="일차 표기 (예: '1일 차', '2일 차')")
    walking_level: Literal["많음", "보통", "적음"] = Field(description="해당 날짜의 전체 예상 도보량 ('많음', '보통', '적음')")
    schedule_blocks: List[TripDayBlock] = Field(description="해당 날짜의 시간순 일정 블록 목록")


class TripPlanDraftOutput(BaseModel):
    days: List[TripDayPlan] = Field(description="여행 시작일부터 종료일까지 모든 날짜별 일정 목록")
    heavy_walking_dates: List[str] = Field(
        default_factory=list,
        description="days 중 walking_level이 '많음'인 날짜(YYYY-MM-DD) 목록"
    )
    unresolvable_warnings: List[str] = Field(
        default_factory=list,
        description="입력된 가고 싶은 곳(wishlist.places) 중 일정에 포함하지 못한 항목과 그 이유 (T2)"
    )


# =====================================================================
# 2. Node 1: 컨디션 분석 노드 (condition_analyzer_node)
# =====================================================================
def condition_analyzer_node(state: Dict[str, Any]) -> Dict[str, Any]:
    print("[컨디션 분석] 실제 생체·환경 데이터 기반 시간대별 에너지 점수 산출 중...")
    context_data = state.get("context_data", {})
    bio_data = context_data.get("biometrics", context_data.get("health", {}))
    env_data = context_data.get("environment", context_data.get("weather", {}))

    if not bio_data and not env_data:
        scores = {"morning": 70, "afternoon": 60, "evening": 50, "summary": "생체/환경 데이터 미제공으로 기본 에너지 기준 적용"}
        return {"condition_score": scores}

    llm = llm_small.with_structured_output(ConditionAnalysisOutput)
    prompt = f"""당신은 개인 비서 시스템의 컨디션 분석가입니다.
제공된 실제 생체 및 환경 데이터만을 근거로 오늘의 시간대별(오전/오후/저녁) 에너지 점수(0~100)를 산출하세요.
[절대 규칙 - B1, C2, C3 방지]
- 입력 데이터에 없는 날씨, 수면, 과거 기록을 절대 지어내지 마세요.

[실제 입력 데이터]
생체 데이터: {json.dumps(bio_data, ensure_ascii=False)}
환경 데이터: {json.dumps(env_data, ensure_ascii=False)}
"""
    res: ConditionAnalysisOutput = llm.invoke([HumanMessage(content=prompt)])
    scores = {
        "morning": res.morning_score,
        "afternoon": res.afternoon_score,
        "evening": res.evening_score,
        "summary": res.summary,
    }
    print(f" -> 산출 완료: 오전={scores['morning']}, 오후={scores['afternoon']}, 저녁={scores['evening']}")
    return {"condition_score": scores}


# =====================================================================
# 3. 내부 유틸리티: 메시지 추출 및 Critic 조건표 자체 검증
# =====================================================================
def _extract_latest_user_message(state: Dict[str, Any]) -> str:
    return get_last_user_message(state)


def _parse_time_to_min(t_str: str) -> int:
    try:
        h, m = map(int, t_str.strip().split(":"))
        return h * 60 + m
    except Exception:
        return -1


def _min_to_time_str(minutes: int) -> str:
    h = max(0, min(23, minutes // 60))
    m = max(0, min(59, minutes % 60))
    return f"{h:02d}:{m:02d}"


def _detect_explicit_rest_request(user_message: str) -> bool:
    """C1/E1/E2 판단용: 사용자가 명시적으로 휴식/연기를 요청했는지 판별 ('피곤해서 조절해줘'는 False)"""
    rest_keywords = ["쉴래", "쉬고 싶", "휴식할래", "미뤄줘", "내일로 미뤄", "연기해줘", "아파서 못", "오늘은 쉴"]
    return any(kw in user_message for kw in rest_keywords)


def _get_expected_trip_dates(trip: Dict[str, Any]) -> List[str]:
    start_str = trip.get("start_date", "")
    end_str = trip.get("end_date", "")
    if not start_str or not end_str:
        return []
    try:
        s_dt = datetime.strptime(start_str[:10], "%Y-%m-%d").date()
        e_dt = datetime.strptime(end_str[:10], "%Y-%m-%d").date()
        if e_dt < s_dt:
            return []
        return [(s_dt + timedelta(days=i)).strftime("%Y-%m-%d") for i in range((e_dt - s_dt).days + 1)]
    except Exception:
        return []


def _merge_consecutive_same_place_blocks(days: List[TripDayPlan]) -> None:
    """같은 날짜 내에서 동일한 장소·제목이 연속으로 이어지면 한 블록으로 병합하여 중복 표시를 방지"""
    walking_rank = {"적음": 0, "보통": 1, "많음": 2}
    for day in days:
        if len(day.schedule_blocks) <= 1:
            continue
        sorted_blocks = sorted(day.schedule_blocks, key=lambda b: _parse_time_to_min(b.start_time))
        merged: List[TripDayBlock] = [sorted_blocks[0]]
        for cur in sorted_blocks[1:]:
            prev = merged[-1]
            same_title = prev.title.strip() == cur.title.strip()
            same_loc = bool(prev.location.strip()) and (prev.location.strip() == cur.location.strip())
            if prev.task_type != "break" and cur.task_type != "break" and (same_title or (same_loc and (prev.title in cur.title or cur.title in prev.title))):
                prev.end_time = cur.end_time
                s_m = _parse_time_to_min(prev.start_time)
                e_m = _parse_time_to_min(prev.end_time)
                if s_m >= 0 and e_m > s_m:
                    prev.duration_minutes = e_m - s_m
                if walking_rank.get(cur.walking_level, 1) > walking_rank.get(prev.walking_level, 1):
                    prev.walking_level = cur.walking_level
                if cur.note and cur.note not in prev.note:
                    prev.note = f"{prev.note} / {cur.note}".strip(" /")
            else:
                merged.append(cur)
        day.schedule_blocks = merged


def _validate_trip_plan(
    draft: TripPlanDraftOutput,
    trip: Dict[str, Any],
    active_hours: tuple = (8 * 60, 23 * 60),
) -> List[str]:
    """Critic 여행 일정 정리 조건표(T1, T2, T4, T6, 중복 블록 방지, 날짜별 A4·D4) 자체 검증"""
    violations: List[str] = []
    expected_dates = _get_expected_trip_dates(trip)
    actual_dates = [d.date for d in draft.days]

    if expected_dates:
        missing = [d for d in expected_dates if d not in actual_dates]
        extra = [d for d in actual_dates if d not in expected_dates]
        if missing or extra:
            violations.append(
                f"[T1] 여행 기간({expected_dates[0]}~{expected_dates[-1]})과 생성된 날짜가 일치하지 않습니다. 누락={missing}, 범위외={extra}"
            )

    wishlist = trip.get("wishlist") or {}
    places = wishlist.get("places") or []
    all_text = " ".join(
        f"{b.title} {b.location} {b.note}"
        for day in draft.days
        for b in day.schedule_blocks
    )
    warnings_text = " ".join(draft.unresolvable_warnings)
    for place in places:
        if place and (place not in all_text) and (place not in warnings_text):
            violations.append(
                f"[T2] 가고 싶은 곳('{place}')이 일정에 포함되지 않았는데 unresolvable_warnings에도 사유가 없습니다."
            )

    consecutive_heavy = 0
    for day in draft.days:
        if day.walking_level == "많음":
            consecutive_heavy += 1
            if consecutive_heavy >= 3:
                has_break = any(b.task_type == "break" for b in day.schedule_blocks)
                if not has_break:
                    violations.append(
                        f"[T6] 도보 '많음' 일정이 3일 이상 이어지는 날짜({day.date})에 휴식 블록(task_type='break')이 없습니다."
                    )
        else:
            consecutive_heavy = 0

    for day in draft.days:
        if not day.schedule_blocks:
            violations.append(f"[T1] {day.date}의 일정 블록(schedule_blocks)이 비어 있습니다.")
            continue
        sorted_blocks = sorted(day.schedule_blocks, key=lambda b: _parse_time_to_min(b.start_time))
        for i, b in enumerate(sorted_blocks):
            s_m = _parse_time_to_min(b.start_time)
            e_m = _parse_time_to_min(b.end_time)
            if s_m < active_hours[0] or e_m > active_hours[1]:
                violations.append(
                    f"[D4] {day.date} '{b.title}'({b.start_time}~{b.end_time})가 활동 시간(08:00~23:00) 밖에 배치되었습니다."
                )
            if i > 0:
                prev = sorted_blocks[i - 1]
                prev_e = _parse_time_to_min(prev.end_time)
                if s_m < prev_e:
                    violations.append(
                        f"[A4] {day.date} '{prev.title}'(~{prev.end_time})와 '{b.title}'({b.start_time}~)의 시간이 겹칩니다."
                    )
                if prev.title.strip() == b.title.strip():
                    violations.append(
                        f"[중복 블록] {day.date}에 동일한 제목('{b.title}')의 블록이 연속으로 반복됩니다. 한 블록으로 합치거나 세부 활동으로 제목을 구분하세요."
                    )

    return violations


def _find_free_break_slot(
    blocks: List[ScheduleBlock],
    duration: int = 30,
    active_hours: tuple = (8 * 60, 23 * 60),
) -> Optional[tuple]:
    """기존 블록들과 겹치지 않는 빈 시간대(start_min, end_min)를 탐색"""
    occupied = []
    for b in blocks:
        s_m = _parse_time_to_min(b.start_time)
        e_m = _parse_time_to_min(b.end_time)
        if s_m >= 0 and e_m > s_m:
            occupied.append((s_m, e_m))
    occupied.sort()

    # 선호 시간대(점심 12:00~14:00, 오후 휴식 17:00~19:00) 우선 확인 후 전체 빈 슬롯 탐색
    preferred_starts = [12 * 60, 12 * 60 + 30, 13 * 60, 17 * 60, 17 * 60 + 30, 18 * 60]
    for cand_s in preferred_starts:
        cand_e = cand_s + duration
        if cand_s >= active_hours[0] and cand_e <= active_hours[1]:
            if all(cand_e <= o_s or cand_s >= o_e for o_s, o_e in occupied):
                return (cand_s, cand_e)

    cursor = active_hours[0]
    for o_s, o_e in occupied:
        if o_s - cursor >= duration:
            return (cursor, cursor + duration)
        cursor = max(cursor, o_e)
    if active_hours[1] - cursor >= duration:
        return (cursor, cursor + duration)
    return None


def _enforce_fixed_events(
    draft: PlannerDraftOutput,
    events: List[Dict[str, Any]],
    active_hours: tuple = (8 * 60, 23 * 60),
) -> None:
    """
    1) LLM이 고정 일정(is_fixed=True)의 시간을 바꿨을 경우 원본 시간 강제 복원(A3 방어) 및 제안 상태 보정(E3).
    2) 복원 과정에서 기존 break 블록이 겹치거나, 총 일정 4시간 이상인데 break 블록이 없으면 자동 배치(D1 방어).
    """
    fixed_map = {
        str(ev.get("id", "")): ev
        for ev in events
        if ev.get("is_fixed", True)
    }

    existing_ids = {b.id for b in draft.schedule_blocks}

    # 1) 누락된 고정 일정이 있으면 원본 그대로 복구
    for ev_id, ev in fixed_map.items():
        if ev_id not in existing_ids:
            s_m = _parse_time_to_min(ev.get("start_time", "09:00"))
            e_m = _parse_time_to_min(ev.get("end_time", "10:00"))
            dur = max(15, e_m - s_m) if (s_m >= 0 and e_m > s_m) else 60
            draft.schedule_blocks.append(
                ScheduleBlock(
                    id=ev_id,
                    start_time=ev.get("start_time", "09:00"),
                    end_time=ev.get("end_time", "10:00"),
                    duration_minutes=dur,
                    title=ev.get("title", ev_id),
                    task_type="fixed",
                    status="kept",
                    location=ev.get("location", ""),
                    walking_level=ev.get("walking_level", "보통"),
                )
            )

    # 2) 조정 불가 고정 일정은 원본 시간 및 status='kept' 강제 복원, 조정 가능 고정 일정 이동 시 status='proposed' 보정
    adjustable_moved_ids = set()
    for b in draft.schedule_blocks:
        if b.id in fixed_map:
            ev = fixed_map[b.id]
            orig_start = ev.get("start_time", b.start_time)
            orig_end = ev.get("end_time", b.end_time)
            if not ev.get("is_adjustable", False):
                b.start_time = orig_start
                b.end_time = orig_end
                s_m = _parse_time_to_min(orig_start)
                e_m = _parse_time_to_min(orig_end)
                if s_m >= 0 and e_m > s_m:
                    b.duration_minutes = e_m - s_m
                b.task_type = "fixed"
                b.status = "kept"
                if ev.get("location"):
                    b.location = ev["location"]
            else:
                if b.start_time != orig_start or b.end_time != orig_end:
                    b.status = "proposed"
                    adjustable_moved_ids.add(b.id)

    # 3) 조정 불가 고정 일정이 changed_items에 들어갔다면 제거, 조정 가능 이동은 change_type='proposed' 보정
    non_adjustable_ids = {
        ev_id for ev_id, ev in fixed_map.items() if not ev.get("is_adjustable", False)
    }
    draft.changed_items = [c for c in draft.changed_items if c.id not in non_adjustable_ids]
    for c in draft.changed_items:
        if c.id in adjustable_moved_ids:
            c.change_type = "proposed"

    # 4) 고정 일정 시간 복원으로 인해 기존 break 블록이 다른 블록과 겹치게 된 경우 빈 슬롯으로 재배치
    non_break_blocks = [b for b in draft.schedule_blocks if b.task_type != "break"]
    break_blocks = [b for b in draft.schedule_blocks if b.task_type == "break"]
    kept_non_break: List[ScheduleBlock] = []
    for b in sorted(non_break_blocks, key=lambda x: (0 if x.task_type == "fixed" else 1, _parse_time_to_min(x.start_time))):
        b_s = _parse_time_to_min(b.start_time)
        b_e = _parse_time_to_min(b.end_time)
        # 고정 일정과 겹치는 일반 블록은 중복 충돌(A4) 방지를 위해 제거(LLM 재시도 시 재배치됨)
        if b.task_type != "fixed" and any(
            not (b_e <= _parse_time_to_min(k.start_time) or b_s >= _parse_time_to_min(k.end_time))
            for k in kept_non_break
        ):
            continue
        kept_non_break.append(b)

    valid_breaks: List[ScheduleBlock] = []
    for br in break_blocks:
        br_s = _parse_time_to_min(br.start_time)
        br_e = _parse_time_to_min(br.end_time)
        dur = max(15, br_e - br_s) if (br_s >= 0 and br_e > br_s) else 30
        overlaps = any(
            not (br_e <= _parse_time_to_min(k.start_time) or br_s >= _parse_time_to_min(k.end_time))
            for k in (kept_non_break + valid_breaks)
        )
        if not overlaps and br_s >= active_hours[0] and br_e <= active_hours[1]:
            valid_breaks.append(br)
        else:
            slot = _find_free_break_slot(kept_non_break + valid_breaks, duration=dur, active_hours=active_hours)
            if slot:
                br.start_time = _min_to_time_str(slot[0])
                br.end_time = _min_to_time_str(slot[1])
                br.duration_minutes = slot[1] - slot[0]
                br.location = ""
                valid_breaks.append(br)

    # 5) [D1 방어] 총 작업 시간이 4시간(240분) 이상인데 break 블록이 전혀 없으면 빈 시간대에 식사/휴식 블록 자동 추가
    total_work_min = sum(
        (_parse_time_to_min(b.end_time) - _parse_time_to_min(b.start_time))
        for b in kept_non_break
        if _parse_time_to_min(b.end_time) > _parse_time_to_min(b.start_time)
    )
    if total_work_min >= 240 and not valid_breaks:
        slot = _find_free_break_slot(kept_non_break, duration=30, active_hours=active_hours)
        if slot:
            valid_breaks.append(
                ScheduleBlock(
                    id="break_auto_1",
                    start_time=_min_to_time_str(slot[0]),
                    end_time=_min_to_time_str(slot[1]),
                    duration_minutes=slot[1] - slot[0],
                    title="식사 및 휴식",
                    task_type="break",
                    status="added",
                    location="",
                    walking_level="적음",
                )
            )

    draft.schedule_blocks = sorted(
        kept_non_break + valid_breaks,
        key=lambda b: _parse_time_to_min(b.start_time),
    )


def _validate_plan(
    draft: PlannerDraftOutput,
    events: List[Dict[str, Any]],
    tasks: List[Dict[str, Any]],
    today_str: str,
    user_requested_rest: bool,
    active_hours: tuple = (8 * 60, 23 * 60),
) -> List[str]:
    """
    Critic 판정 조건표(A1~A6, B3, C1, D1, D3, D4, E1~E3)를 원본 ID 기준으로 자체 검증.
    """
    violations: List[str] = []
    blocks = draft.schedule_blocks

    block_by_id = {b.id: b for b in blocks}
    changed_by_id = {c.id: c for c in draft.changed_items}
    postponed_by_id = {p.id: p for p in draft.postponed_tasks}

    # --- [A3-1, A3-2, E3] 고정 일정 검사 (ID 기준) ---
    for ev in events:
        ev_id = str(ev.get("id", ""))
        title = ev.get("title", ev_id)
        is_fixed = ev.get("is_fixed", True)
        is_adjustable = ev.get("is_adjustable", False)
        orig_start = ev.get("start_time", "")
        orig_end = ev.get("end_time", "")

        if not is_fixed:
            continue

        matched = block_by_id.get(ev_id)
        if not matched:
            violations.append(f"[A3-1] 고정 일정(id={ev_id}, '{title}')이 삭제되었습니다. 고정 일정은 반드시 유지하세요.")
            continue

        time_changed = (matched.start_time != orig_start) or (matched.end_time != orig_end)
        if not is_adjustable:
            if time_changed or matched.status == "proposed" or ev_id in changed_by_id:
                violations.append(
                    f"[A3-1/A3-2] 조정 불가 고정 일정(id={ev_id}, '{title}', {orig_start}~{orig_end})을 이동하거나 제안했습니다. 원래 시간대로 고정하고, 겹치면 unresolvable_warnings에만 기록하세요."
                )
        else:
            if time_changed and matched.status != "proposed":
                violations.append(
                    f"[E3] 조정 가능 고정 일정(id={ev_id}, '{title}') 이동 시 status를 반드시 'proposed'로 표시해야 합니다."
                )

    # --- [A1, A2, A5, A6, C1, E1, E2] 할 일(Tasks) 검사 (ID 기준) ---
    today_dt = datetime.strptime(today_str, "%Y-%m-%d").date()

    for task in tasks:
        t_id = str(task.get("id", ""))
        title = task.get("title", t_id)
        deadline_str = task.get("deadline", "")
        is_collab = task.get("is_collaborative", False)
        orig_duration = int(task.get("estimated_minutes", task.get("duration_minutes", 60)))

        days_left = 99
        deadline_time_min = 23 * 60 + 59
        if deadline_str:
            try:
                dl_part = deadline_str.split(" ")
                dl_date = datetime.strptime(dl_part[0], "%Y-%m-%d").date()
                days_left = (dl_date - today_dt).days
                if len(dl_part) > 1:
                    deadline_time_min = _parse_time_to_min(dl_part[1])
            except Exception:
                pass

        is_urgent = days_left <= 2
        scheduled_block = block_by_id.get(t_id)
        postponed_item = postponed_by_id.get(t_id)

        if postponed_item and not user_requested_rest:
            violations.append(
                f"[C1] 사용자가 휴식/연기를 명시하지 않았는데 작업(id={t_id}, '{title}')을 연기했습니다. 오늘 일정 내에서 재배치하세요."
            )

        if postponed_item and (is_collab or is_urgent):
            violations.append(
                f"[A5] 협업 업무 또는 긴박한 업무(id={t_id}, '{title}', 마감 D-{days_left})는 연기할 수 없습니다. 오늘 일정에 배치하세요."
            )

        if days_left == 0 and not scheduled_block:
            violations.append(
                f"[A1] 오늘 마감인 작업(id={t_id}, '{title}')이 계획에서 누락되었습니다. 반드시 오늘 마감 시각({deadline_str}) 전에 배치하세요."
            )

        if scheduled_block:
            end_m = _parse_time_to_min(scheduled_block.end_time)
            if days_left == 0 and end_m > deadline_time_min:
                violations.append(
                    f"[A2] 오늘 마감 작업(id={t_id}, '{title}')이 마감 시각({deadline_str}) 이후({scheduled_block.end_time})에 배치되었습니다."
                )

            is_reduced = (
                scheduled_block.status == "reduced"
                or scheduled_block.duration_minutes < orig_duration
                or (t_id in changed_by_id and changed_by_id[t_id].change_type == "reduced")
            )
            if not user_requested_rest and is_urgent and is_reduced:
                violations.append(
                    f"[A6] '조절/브리핑' 요청에서는 긴박한 업무(id={t_id}, '{title}', 마감 D-{days_left})의 분량을 줄일 수 없습니다(원래 {orig_duration}분 유지, 시간대 이동만 허용)."
                )

    # --- [B3] 변경 항목 근거 누락 검사 ---
    for item in draft.changed_items:
        if not item.reason or len(item.reason.strip()) < 5:
            violations.append(f"[B3] 변경된 항목(id={item.id}, '{item.title}')에 구체적인 변경 이유가 없습니다.")

    # --- [A4, D3, D4] 시간 겹침, 이동 시간, 활동 시간대 검사 ---
    sorted_blocks = sorted(blocks, key=lambda b: _parse_time_to_min(b.start_time))
    for i, b in enumerate(sorted_blocks):
        s_m = _parse_time_to_min(b.start_time)
        e_m = _parse_time_to_min(b.end_time)
        if s_m < active_hours[0] or e_m > active_hours[1]:
            violations.append(
                f"[D4] '{b.title}'(id={b.id}, {b.start_time}~{b.end_time})가 사용자 활동 시간(08:00~23:00) 밖에 배치되었습니다."
            )
        if i > 0:
            prev = sorted_blocks[i - 1]
            prev_e = _parse_time_to_min(prev.end_time)
            if s_m < prev_e:
                violations.append(
                    f"[A4] '{prev.title}'(id={prev.id}, ~{prev.end_time})와 '{b.title}'(id={b.id}, {b.start_time}~)의 시간이 겹칩니다."
                )
            elif (
                prev.location
                and b.location
                and prev.location != b.location
                and (s_m - prev_e) < 15
            ):
                violations.append(
                    f"[D3] 장소가 다른 '{prev.title}'({prev.location})과 '{b.title}'({b.location}) 사이에 이동 시간(최소 15분)이 부족합니다."
                )

    # --- [D1] 식사/휴식 시간 확보 검사 ---
    total_work_min = sum(
        (_parse_time_to_min(b.end_time) - _parse_time_to_min(b.start_time))
        for b in sorted_blocks
        if b.task_type != "break"
    )
    has_break = any(b.task_type == "break" for b in sorted_blocks)
    if total_work_min >= 240 and not has_break:
        violations.append("[D1] 총 일정이 4시간 이상인데 식사 또는 휴식 블록(task_type='break')이 전혀 없습니다.")

    return violations


# =====================================================================
# 4-A. 여행 전 전체 일정 정리 실행기 (request_type == "trip_planning")
# =====================================================================
def _run_trip_planning(state: Dict[str, Any], user_message: str, external_feedback: str) -> Dict[str, Any]:
    print("[일정 플래너 - 여행 전체 모드] TripPlanProposal 생성 시작...")
    context_data = state.get("context_data", {})
    trip = context_data.get("trip") or {}
    expected_dates = _get_expected_trip_dates(trip)

    if not trip or not trip.get("destination") or not expected_dates:
        guide_msg = "등록된 여행 정보가 없어 여행 일정을 생성할 수 없습니다. 먼저 여행지, 여행 기간, 가고 싶은 곳을 입력해 주세요."
        print(f" -> [여행 정보 없음] 일정 생성 생략 및 안내 반환: {guide_msg}")
        return {
            "draft_proposal": {
                "trip_id": trip.get("trip_id", ""),
                "destination": trip.get("destination", ""),
                "days": [],
                "heavy_walking_dates": [],
                "briefing_note": guide_msg,
                "unresolvable_warnings": [guide_msg],
                "remaining_violations": [],
            }
        }

    weather = context_data.get("weather") or []
    active_window = context_data.get("active_hours", "08:00-23:00")

    llm = llm_large.with_structured_output(TripPlanDraftOutput)

    system_prompt = f"""당신은 개인 비서 시스템의 '일정 에이전트(여행 플래너 모드)'입니다.
사용자의 여행 전 입력 정보(trip)와 날씨 데이터(weather)를 바탕으로 여행 전체 날짜별 일정을 설계하세요.

[필수 준수 규칙 - Critic T1~T6, A4, D4, 블록 중복 방지]
1. [T1] 여행 기간({trip.get('start_date')} ~ {trip.get('end_date')}) 내의 **모든 날짜**에 대해 빠짐없이 일정을 생성하고, 기간 밖 날짜는 절대 넣지 마세요.
2. [T2] 입력된 가고 싶은 곳(wishlist.places), 먹고 싶은 것(foods), 하고 싶은 것(activities)을 동선에 맞게 최대한 모두 배치하세요. 부득이하게 빠지는 장소가 있다면 반드시 unresolvable_warnings에 그 이유를 명시하세요.
3. [T3] 입력에 없는 장소를 "사용자가 원한 곳"이라고 지어내지 마세요.
4. [T4] 각 날짜별 예상 도보량(walking_level: '많음'/'보통'/'적음')을 정확히 판정하고, walking_level이 '많음'인 날짜만 heavy_walking_dates에 넣으세요.
5. [T5] 비 예보(weather)가 있는 날에는 야외·도보 '많음' 일정을 피하거나 실내 위주로 배치하고, 불가피하면 note에 이유를 적으세요.
6. [T6] 도보 '많음' 날이 3일 이상 이어지면 식사·카페·휴식 블록(task_type='break')을 반드시 포함하세요.
7. [블록 병합/제목 구분] 같은 장소에서 이어지는 일정(예: 테마파크 종일 관광)은 가급적 하나의 블록(예: 09:00~17:00)으로 합치고, 부득이 나눌 때는 '유니버설 스튜디오 재팬 (오전 어트랙션)' / '유니버설 스튜디오 재팬 (오후 퍼레이드)'처럼 제목을 명확히 구분해 같은 제목이 반복되지 않게 하세요.
8. [A4, D4] 하루 안에서 일정 시간이 겹치지 않게 하고, 활동 시간({active_window}) 내에 배치하세요.
"""

    base_user_content = f"""[사용자 요청]: "{user_message}"
[여행 기본 정보(trip)]: {json.dumps(trip, ensure_ascii=False)}
[생성해야 할 정확한 날짜 목록]: {json.dumps(expected_dates, ensure_ascii=False)}
[날짜별 날씨(weather)]: {json.dumps(weather, ensure_ascii=False)}
"""
    if external_feedback:
        base_user_content += f"\n[⚠️ 이전 Critic 반려 피드백 - 반드시 반영하여 수정할 것]:\n{external_feedback}\n"

    draft: Optional[TripPlanDraftOutput] = None
    internal_violations: List[str] = []

    for attempt in range(1, PLANNER_MAX_ATTEMPTS + 1):
        messages = [SystemMessage(content=system_prompt), HumanMessage(content=base_user_content)]
        if internal_violations:
            retry_msg = "방금 생성한 여행 일정에서 다음 규칙 위반이 발견되었습니다. 모두 수정하여 다시 출력하세요:\n- " + "\n- ".join(internal_violations)
            messages.append(HumanMessage(content=retry_msg))

        draft = llm.invoke(messages)
        _merge_consecutive_same_place_blocks(draft.days)
        draft.heavy_walking_dates = [d.date for d in draft.days if d.walking_level == "많음"]
        internal_violations = _validate_trip_plan(draft, trip)

        if not internal_violations:
            print(f" -> [여행 일정 자체 검사 통과] {attempt}회차에 위반 0건으로 확정")
            break
        else:
            print(f" -> [여행 일정 재계획 루프 {attempt}/{PLANNER_MAX_ATTEMPTS}] 위반 {len(internal_violations)}건: {internal_violations}")

    draft_proposal = {
        "trip_id": trip.get("trip_id", ""),
        "destination": trip.get("destination", ""),
        "days": [d.model_dump() for d in draft.days],
        "heavy_walking_dates": draft.heavy_walking_dates,
        "unresolvable_warnings": draft.unresolvable_warnings,
        "remaining_violations": internal_violations,
    }
    return {"draft_proposal": draft_proposal}


# =====================================================================
# 4-B. Node 2: 통합 일정 플래너 노드 (planner_agent_node)
# =====================================================================
def planner_agent_node(state: Dict[str, Any]) -> Dict[str, Any]:
    user_message = _extract_latest_user_message(state)
    request_type = state.get("request_type", "morning_briefing")
    critic_verdict = state.get("critic_verdict", "")
    critic_result = state.get("critic_result") or {}
    external_feedback = critic_result.get("feedback", "") if critic_verdict == "rework" else ""

    if request_type == "trip_planning":
        return _run_trip_planning(state, user_message, external_feedback)

    print("[일정 플래너] Critic 조건표(A1~E3) 준수 모드: 작업 분류 및 재배치 시작...")
    context_data = state.get("context_data", {})
    condition_score = state.get("condition_score", {"morning": 70, "afternoon": 60, "evening": 50})
    rejected_history = state.get("rejected_history", [])

    events = context_data.get("calendar_events", context_data.get("events", []))
    tasks = context_data.get("tasks", context_data.get("todos", []))
    weather = context_data.get("weather", [])
    today_str = context_data.get("today", datetime.now().strftime("%Y-%m-%d"))
    active_window = context_data.get("active_hours", "08:00-23:00")

    user_requested_rest = _detect_explicit_rest_request(user_message)
    has_heavy_walking_today = any(ev.get("walking_level") == "많음" for ev in events)

    llm = llm_large.with_structured_output(PlannerDraftOutput)

    system_prompt = f"""당신은 개인 비서 시스템의 '일정 에이전트(Schedule Agent)'입니다.
컨디션 점수, 날씨, 일정/할 일 데이터를 바탕으로 최적의 하루 일정을 설계하고 브리핑 요약을 작성하세요.
반드시 아래 규칙을 엄격히 준수해야 합니다.

[1. 원본 ID 유지 규칙 (필수)]
- 입력된 calendar_events와 tasks의 각 항목에 있는 'id' 값을 schedule_blocks, changed_items, postponed_tasks의 'id' 필드에 정확히 그대로 넣으세요. (임의 변경 금지)

[2. 작업 분류 및 사용자 요청별 처리 규칙 (A3, A5, A6, C1, E1~E3)]
- fixed (고정 일정):
  - is_adjustable=False: 절대 시간 이동/삭제/제안 금지 (status='kept'). 마감 작업과 도저히 안 맞으면 unresolvable_warnings에만 기록.
  - is_adjustable=True: 부득이하게 이동 시 status='proposed'로 이동 제안만 가능(E3).
- 긴박한 업무 (마감 오늘~2일 이내) vs 여유 있는 업무 (마감 3일 이상):
  - 일반 브리핑 / "피곤해서 조절해줘" (명시적 휴식 요청 아님, user_requested_rest={user_requested_rest}):
    - 날짜 연기 절대 금지(C1).
    - 긴박한 업무(마감 오늘~2일 이내): **분량을 절대 줄이지 말고(duration_minutes 원본 유지) 시간대만 이동**하세요(A6). 마감 시각 전 완료 필수(A1, A2).
    - 여유 있는 업무(마감 3일 이상): 순서·시간대·분량 조절 허용.
  - "아파서 쉴래" / "미뤄줘" (명시적 휴식 요청, user_requested_rest=True):
    - 개인 업무 + 마감 3일 이상(E1): 1~2일 연기 허용(postponed_tasks에 기록).
    - 협업 업무 또는 마감 오늘~2일 이내(E2): 연기 불가, 오늘 최소 분량(status='reduced')으로 축소하고 무엇을 어디까지 할지 구체 명시.

[3. 에너지·날씨·도보량 기반 브리핑 및 실현 가능성 (B1~B3, D1~D6)]
- 에너지가 높은 시간대에 중요한/고난도 작업을 배치하고, 낮은 시간대에는 휴식이나 가벼운 작업을 배치하세요.
- 변경된 모든 항목(changed_items)에는 반드시 실제 데이터(에너지 점수, 마감일, 제공된 날씨 등)에 근거한 이유를 작성하세요(B3).
- 입력(weather, biometrics 등)에 없는 날씨, 과거 구매 기록, 확인되지 않은 습관을 절대 언급하지 마세요(B1, B2, C2, C3).
- [도보량 파스 안내 규칙]: 오늘 일정 중 도보량(walking_level)이 '많음'인 일정이 있거나 많이 걷는 날이면, briefing_note에 반드시 "오늘 도보량이 많아 파스(또는 휴족시간)가 필요할 수 있습니다"라는 안내를 포함하세요.
- 일정 간 시간 겹침 금지(A4), 다른 장소 간 이동 시간 최소 15분 확보(D3), 활동 시간({active_window}) 준수(D4), 4시간 이상 활동 시 식사/휴식(task_type='break') 필수 포함(D1).
- 이전 거절 이력(rejected_history)과 동일한 제안 반복 금지(D6).
- [장소(location) 규칙 - B1, D3 방지]: 할 일(tasks)과 휴식(break) 블록의 location은 반드시 빈 문자열("")로 비워 두세요. 입력 데이터에 없는 장소("학생식당", "스터디룸", "자택" 등)를 절대 지어내지 마세요. 캘린더 고정 일정(calendar_events)에 원래 location 값이 있는 경우에만 그대로 유지하세요.
"""

    base_user_content = f"""[기준 날짜]: {today_str}
[사용자 요청]: "{user_message}"
[명시적 휴식/연기 요청 여부(user_requested_rest)]: {user_requested_rest}
[오늘 도보량 '많음' 일정 포함 여부]: {has_heavy_walking_today}
[오늘 컨디션 점수]: {json.dumps(condition_score, ensure_ascii=False)}
[날짜별 날씨(weather)]: {json.dumps(weather, ensure_ascii=False)}
[고정 캘린더 일정(calendar_events)]: {json.dumps(events, ensure_ascii=False)}
[할 일 목록(tasks)]: {json.dumps(tasks, ensure_ascii=False)}
[이전 거절 이력(rejected_history)]: {json.dumps(rejected_history, ensure_ascii=False)}
"""
    if external_feedback:
        base_user_content += f"\n[⚠️ 이전 Critic 반려 피드백 - 반드시 반영하여 수정할 것]:\n{external_feedback}\n"

    draft: Optional[PlannerDraftOutput] = None
    internal_violations: List[str] = []

    for attempt in range(1, PLANNER_MAX_ATTEMPTS + 1):
        messages = [SystemMessage(content=system_prompt), HumanMessage(content=base_user_content)]
        if internal_violations:
            retry_msg = "방금 생성한 계획에서 다음 규칙 위반이 발견되었습니다. 모두 수정하여 다시 출력하세요:\n- " + "\n- ".join(internal_violations)
            messages.append(HumanMessage(content=retry_msg))

        draft = llm.invoke(messages)
        _enforce_fixed_events(draft, events)
        internal_violations = _validate_plan(draft, events, tasks, today_str, user_requested_rest)

        if not internal_violations:
            print(f" -> [자체 Critic 검사 통과] {attempt}회차에 위반 0건으로 확정")
            break
        else:
            print(f" -> [자체 재계획 루프 {attempt}/{PLANNER_MAX_ATTEMPTS}] 위반 {len(internal_violations)}건 감지, 재조정 중: {internal_violations}")

    briefing_note = draft.briefing_note or ""
    if has_heavy_walking_today and ("파스" not in briefing_note and "휴족" not in briefing_note):
        briefing_note = (briefing_note + " 오늘 도보량이 많아 파스(또는 휴족시간)가 필요할 수 있습니다.").strip()

    draft_proposal = {
        "date": today_str,
        "user_requested_rest": user_requested_rest,
        "condition_score": condition_score,
        "briefing_note": briefing_note,
        "schedule_blocks": [b.model_dump() for b in draft.schedule_blocks],
        "changed_items": [c.model_dump() for c in draft.changed_items],
        "postponed_tasks": [p.model_dump() for p in draft.postponed_tasks],
        "unresolvable_warnings": draft.unresolvable_warnings,
        "remaining_violations": internal_violations,
    }

    return {"draft_proposal": draft_proposal}