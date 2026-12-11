"""화면(streamlit_app.py)이 그래프 결과에서 값을 꺼내는 도우미 (검증·소통·화면 · 원형)

Streamlit 없이도 테스트할 수 있도록 화면 코드와 분리했다 (tests/test_ui_helpers.py).
- 진행 단계: app.stream()이 노드마다 넘기는 {노드 이름: 바뀐 값} → 사람이 읽는 단계 이름
- 전후 비교 표: calendar_events(원래) ↔ draft_proposal.schedule_blocks(새 일정)를 id로 맞대기
- 자세히 보기: Critic 검사 회차별 판정·걸린 조건·재작업 횟수
"""
import re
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


def kept_rows(calendar_events: List[dict]) -> List[Dict[str, str]]:
    """재배치안을 쓰지 않을 때(keep_original·제안 없음): 원래 일정을 모두 '유지'로 (12/9 리드 요청)"""
    return [{"일정": e.get("title") or str(e.get("id")), "원래": _span(e), "새 일정": _span(e), "변경": "유지",
             "도보": e.get("walking_level") or ""}
            for e in sorted(calendar_events or [], key=lambda x: str(x.get("start_time")))]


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
                           "data_sources": ctx.get("data_sources") or {}, "evidence": evidence(values),
                           "card": (condition_card(values) if req in ("morning_briefing", "purchase_consultation")
                                    else day_review_card(values) if req == "retrospective" else None),
                           "weather_strip": weather_strip(values) if req == "trip_planning" else []}
    if req == "morning_briefing":
        out["briefing_note"] = p.get("briefing_note")
        events = ctx.get("calendar_events") or []
        if values.get("critic_verdict") == "keep_original" or not p.get("schedule_blocks"):
            out["table"] = kept_rows(events)          # 재배치안을 쓰지 않음 → '빠짐'이 아니라 '유지'
            out["table_title"] = "오늘 일정 (원래대로 유지)"
        else:
            out["table"] = compare_rows(events, p.get("schedule_blocks") or [])
            out["table_title"] = "일정 전후 비교"
    elif req == "trip_planning":
        out["table"] = trip_rows(p.get("days") or [])
        out["table_title"] = "여행 전체 일정"
    elif req == "purchase_consultation":
        out["table"] = candidate_rows(p, (ctx.get("trip") or {}).get("currency") or "KRW")
        out["table_title"] = "비교한 상품"
        out["cautions"] = caution_items(p)
        out["advice_only"] = bool(p.get("advice_only"))
    elif req == "retrospective":
        out["table"] = today_review_rows(ctx.get("calendar_events") or [])
        out["table_title"] = "오늘 일정 돌아보기"
    return out


# =====================================================================
# 판단 근거 그래프 (12/1 튜토리얼 피드백: 컨디션·도보량 근거를 '자세히 보기' 전에 그래프로)
#   - 지금 있는 데이터(수면·피로도 최근 3일, steps_today, condition_score, 날씨, 일정 walking_level)만으로 그린다
#   - 시간대별 걸음 수가 들어오면(biometrics.hourly_steps) 실제 값, 없으면 일정 기반 '예상'으로 표시
# =====================================================================
# 도보량 → 시간당 예상 걸음 수 (임시 추정값. 삼성 헬스 실제 데이터를 받으면 보정)
WALK_STEPS_PER_HOUR = {"많음": 3000, "보통": 1500, "적음": 500}
SHORT_SLEEP_LINE = 6.0      # Critic PA2와 같은 기준 (6시간 미만 = 수면 부족)
# 12/7 리드 확정: 일정마다 transport_mode (모르면 칸 없음), biometrics.recent[].steps·distance_km
TRANSPORT_MODES = ("도보", "대중교통", "택시", "기타")
TRANSPORT_ICON = {"도보": "🚶", "대중교통": "🚃", "택시": "🚕", "기타": "🧭"}


def transport_summary(events: List[dict]) -> Optional[str]:
    """일정들의 이동 수단을 '🚶 도보 2 · 🚃 대중교통 1'처럼 요약. 이동 수단이 하나도 없으면 None"""
    counts = {m: 0 for m in TRANSPORT_MODES}
    for e in events or []:
        m = e.get("transport_mode")
        if m in counts:
            counts[m] += 1
    parts = [f"{TRANSPORT_ICON[m]} {m} {n}" for m, n in counts.items() if n]
    return " · ".join(parts) if parts else None


def events_distance_km(events: List[dict]) -> Optional[float]:
    """일정별 예상 이동 거리(transport_distance_km, 12/7 리드 확정) 합계. 하나도 없으면 None"""
    vals = [float(e["transport_distance_km"]) for e in events or [] if e.get("transport_distance_km") is not None]
    return round(sum(vals), 1) if vals else None


def recent_activity_rows(biometrics: dict, today: Optional[str] = None,
                         today_label: str = "오늘") -> List[Dict[str, Any]]:
    """최근 며칠 실제 걸음 수·이동 거리 (삼성 헬스 biometrics.recent[].steps·distance_km).
    오늘 막대는 '구분'을 따로 둬서 색을 바꾼다 (아침엔 '오늘(지금까지)' — 하루가 덜 끝나 적게 보이므로)"""
    rows = []
    for r in sorted((biometrics or {}).get("recent") or [], key=lambda x: str(x.get("date"))):
        if r.get("steps") is None:
            continue
        is_today = today is not None and str(r.get("date")) == str(today)
        row = {"날짜": str(r.get("date"))[5:], "걸음 수": int(r["steps"]),
               "구분": today_label if is_today else "지난 기록"}
        if r.get("distance_km") is not None:
            row["이동 거리(km)"] = round(float(r["distance_km"]), 1)
        rows.append(row)
    return rows


def activity_title(ctx: dict) -> str:
    """최근 걸음 수 그래프 제목 — 출처를 구분 (12/9 리드 요청: 여행 중 날짜는 시연 값)
    여행 전 날짜만 삼성 헬스 실제 기록(sleep_type 'samsung_health')이고 나머지는 시연 값일 수 있다."""
    src = str((ctx.get("data_sources") or {}).get("biometrics") or "")
    recent = [r for r in (ctx.get("biometrics") or {}).get("recent") or [] if r.get("steps") is not None]
    samsung = [r for r in recent if r.get("sleep_type") == "samsung_health"]
    base = "📈 최근 걸음 수·이동 거리"
    if samsung and len(samsung) < len(recent):
        return f"{base} (여행 전: 삼성 헬스 · 여행 중: 시연 값)"
    if samsung or src == "live" or (ctx.get("data_sources") or {}).get("samsung_health") == "live":
        return f"{base} (삼성 헬스)"
    if src.startswith("demo"):
        return f"{base} (시연 값)"
    if src.startswith("dummy"):
        return f"{base} (예시 값)"
    return base


def today_distance(ctx: dict) -> Optional[float]:
    """오늘 이동 거리(km): biometrics.recent 중 오늘 날짜의 distance_km"""
    today = str(ctx.get("today") or "")
    for r in (ctx.get("biometrics") or {}).get("recent") or []:
        if str(r.get("date")) == today and r.get("distance_km") is not None:
            return round(float(r["distance_km"]), 1)
    return None


def tomorrow_events(ctx: dict) -> List[dict]:
    """trip_schedule에서 오늘 다음 날의 일정"""
    today = str(ctx.get("today") or "")
    later = sorted((d for d in ctx.get("trip_schedule") or [] if str(d.get("date")) > today),
                   key=lambda d: str(d.get("date")))
    return (later[0].get("events") or []) if later else []


def caution_texts(proposal: dict) -> List[str]:
    """구매 상담 주의 안내 문장만 (draft_proposal.cautions: 문자열 또는 {"text"}). 근거 꼬리 '(근거: …)'는 뗀다"""
    return [c["text"] for c in caution_items(proposal)]


def caution_items(proposal: dict) -> List[Dict[str, str]]:
    """주의 안내를 [{text, basis}]로 — caution_details가 있으면 그것을, 없으면 cautions 문자열의 '(근거: …)'를 나눠 쓴다
    (12/11 구매 에이전트: cautions는 '문장 (근거: …)' 문자열, caution_details는 [{signal, text, basis}])"""
    p = proposal or {}
    out = []
    for d in p.get("caution_details") or []:
        if isinstance(d, dict) and d.get("text"):
            out.append({"text": str(d["text"]).strip(), "basis": str(d.get("basis") or "").strip()})
    if out:
        return out
    for c in p.get("cautions") or []:
        t = c.get("text") if isinstance(c, dict) else c
        if not t:
            continue
        m = re.match(r"^(.*?)\s*\(근거:\s*(.*)\)\s*$", str(t), re.S)
        out.append({"text": m.group(1).strip(), "basis": m.group(2).strip()} if m
                   else {"text": str(t).strip(), "basis": (c.get("basis") or "") if isinstance(c, dict) else ""})
    return out


def _hours(ev: dict) -> float:
    def m(t):
        try:
            h, mi = map(int, str(t).split(":")[:2])
            return h * 60 + mi
        except Exception:
            return None
    s, e = m(ev.get("start_time")), m(ev.get("end_time"))
    return max((e - s) / 60, 0) if s is not None and e is not None else 0.0


def estimate_steps(events: List[dict]) -> int:
    """일정의 walking_level과 시간으로 하루 예상 걸음 수 (unknown은 '보통'의 절반으로)"""
    total = 0.0
    for ev in events or []:
        rate = WALK_STEPS_PER_HOUR.get(ev.get("walking_level"), WALK_STEPS_PER_HOUR["보통"] / 2)
        total += _hours(ev) * rate
    return int(round(total, -2))


def sleep_rows(biometrics: dict) -> List[Dict[str, Any]]:
    """최근 며칠 수면 시간·피로도 (그래프용)"""
    rows = []
    for r in sorted((biometrics or {}).get("recent") or [], key=lambda x: str(x.get("date"))):
        h = 0.0 if r.get("sleep_type") == "all_nighter" else r.get("sleep_hours")
        if h is None:
            continue
        rows.append({"날짜": str(r.get("date"))[5:], "수면(시간)": round(float(h), 1),
                     "피로도(1~5)": r.get("fatigue_level"),
                     "상태": "수면 부족" if h < SHORT_SLEEP_LINE else "충분"})
    return rows


def energy_rows(condition_score: Optional[dict]) -> List[Dict[str, Any]]:
    """오늘 시간대별 컨디션 점수 (컨디션 분석 노드 결과)"""
    names = [("morning", "오전"), ("afternoon", "오후"), ("evening", "저녁")]
    cs = condition_score or {}
    return [{"시간대": label, "컨디션 점수": cs[k]} for k, label in names if isinstance(cs.get(k), (int, float))]


def day_steps_rows(ctx: dict) -> List[Dict[str, Any]]:
    """오늘(실제 걸음 수) + 오늘 이후 남은 여행일(일정 기반 예상 걸음 수)"""
    today = str(ctx.get("today") or "")
    weather = {w.get("date"): w.get("condition") for w in ctx.get("weather") or []}
    rows = []
    for day in ctx.get("trip_schedule") or []:
        d = str(day.get("date"))
        if today and d < today:
            continue
        heavy = any(e.get("walking_level") == "많음" for e in day.get("events") or [])
        est = estimate_steps(day.get("events") or [])
        actual = (ctx.get("biometrics") or {}).get("steps_today") if d == today else None
        rows.append({"날짜": ("오늘 " if d == today else "") + d[5:], "걸음 수": int(actual if actual is not None else est),
                     "구분": "오늘 실제" if actual is not None else "일정 기반 예상",
                     "도보 많음": "예" if heavy else "아니오", "날씨": weather.get(d, "")})
    return rows


def hourly_steps_rows(ctx: dict) -> List[Dict[str, Any]]:
    """오늘 시간대별 걸음 수: biometrics.hourly_steps([{hour, steps}])가 있으면 실제, 없으면 오늘 일정으로 추정"""
    real = (ctx.get("biometrics") or {}).get("hourly_steps")
    if real:
        return [{"시각": f"{int(r['hour']):02d}시", "걸음 수": int(r.get("steps") or 0), "구분": "실제"} for r in real]
    rows = []
    for ev in ctx.get("calendar_events") or []:
        try:
            sh = int(str(ev.get("start_time")).split(":")[0])
            eh = int(str(ev.get("end_time")).split(":")[0]) + (1 if str(ev.get("end_time")).split(":")[1] != "00" else 0)
        except Exception:
            continue
        rate = WALK_STEPS_PER_HOUR.get(ev.get("walking_level"), WALK_STEPS_PER_HOUR["보통"] / 2)
        for h in range(sh, max(eh, sh + 1)):
            rows.append({"시각": f"{h:02d}시", "걸음 수": int(rate), "구분": "일정 기반 예상"})
    merged: Dict[str, Dict[str, Any]] = {}
    for r in rows:   # 같은 시각에 일정이 겹치면 큰 값
        if r["시각"] not in merged or r["걸음 수"] > merged[r["시각"]]["걸음 수"]:
            merged[r["시각"]] = r
    return [merged[k] for k in sorted(merged)]


def trip_walk_rows(days: List[dict], weather: List[dict]) -> List[Dict[str, Any]]:
    """여행 일정 제안: 날짜별 예상 걸음 수 + 날씨"""
    wmap = {w.get("date"): w.get("condition") for w in weather or []}
    out = []
    for d in days or []:
        blocks = [{**b, "walking_level": b.get("walking_level") or d.get("walking_level")}
                  for b in d.get("schedule_blocks") or []]   # 원본 상태는 바꾸지 않음
        out.append({"날짜": f"{d.get('day_label') or ''} {str(d.get('date'))[5:]}".strip(),
                    "예상 걸음 수": estimate_steps(blocks), "도보": d.get("walking_level") or "",
                    "날씨": wmap.get(d.get("date"), "")})
    return out


def evidence(values: Dict[str, Any]) -> Dict[str, Any]:
    """답변 바로 아래 '판단 근거' 영역에 그릴 값 (시나리오별)"""
    req = values.get("request_type")
    ctx = values.get("context_data") or {}
    p = values.get("draft_proposal") or {}
    bio = ctx.get("biometrics") or {}
    today_w = next((w for w in ctx.get("weather") or [] if w.get("date") == ctx.get("today")), None)
    ev: Dict[str, Any] = {"kind": req, "metrics": [], "charts": []}
    sleep = sleep_rows(bio)
    if today_w:
        ev["metrics"].append(("오늘 날씨", f"{today_w.get('condition')} {today_w.get('temp_min_c')}~{today_w.get('temp_max_c')}℃", None))
    if req == "morning_briefing":
        if sleep:
            last, avg = sleep[-1]["수면(시간)"], sum(r["수면(시간)"] for r in sleep) / len(sleep)
            ev["metrics"].append(("어젯밤 수면", f"{last}시간", f"{last - avg:+.1f}시간 (최근 평균 대비)"))
            if sleep[-1].get("피로도(1~5)") is not None:
                ev["metrics"].append(("피로도", f"{sleep[-1]['피로도(1~5)']} / 5", None))
            ev["charts"].append({"type": "sleep", "title": "🌙 최근 수면 시간", "rows": sleep})
        energy = energy_rows(values.get("condition_score"))
        if energy:
            ev["charts"].append({"type": "energy", "title": "⚡ 오늘 시간대별 컨디션 (높을수록 좋음)", "rows": energy})
        activity = recent_activity_rows(bio, ctx.get("today"), "오늘(지금까지)")
        if activity:
            ev["charts"].append({"type": "activity", "title": activity_title(ctx), "rows": activity})
    elif req == "purchase_consultation":
        days = day_steps_rows(ctx)
        if days:
            ev["metrics"].append(("오늘 걸음 수", f"{days[0]['걸음 수']:,}보", None))
            if len(days) > 1 and days[1]["걸음 수"] > 0:
                ev["metrics"].append(("내일 예상 걸음 수", f"{days[1]['걸음 수']:,}보",
                                      f"{days[1]['걸음 수'] - days[0]['걸음 수']:+,}보 (오늘 대비)"))
            ev["charts"].append({"type": "days", "title": "👣 오늘과 남은 여행일 걸음 수", "rows": days})
        hourly = hourly_steps_rows(ctx)
        if hourly:
            ev["charts"].append({"type": "hourly", "title": "🕒 오늘 시간대별 걸음 수", "rows": hourly})
        activity = recent_activity_rows(bio, ctx.get("today"))
        if len(activity) > 1:          # 오늘만 있으면 위 그래프와 같은 내용이라 생략
            ev["charts"].append({"type": "activity", "title": activity_title(ctx), "rows": activity})
    elif req == "retrospective":
        days = day_steps_rows(ctx)[:2]                     # 오늘 실제 + 내일 예상
        hourly = hourly_steps_rows(ctx)
        if hourly:
            ev["charts"].append({"type": "hourly", "title": "🕒 오늘 시간대별 걸음 수", "rows": hourly})
        if days:
            ev["charts"].append({"type": "days", "title": "👣 오늘과 내일 걸음 수", "rows": days})
    elif req == "trip_planning":
        rows = trip_walk_rows(p.get("days") or [], ctx.get("weather") or [])
        if rows:
            ev["charts"].append({"type": "trip", "title": "👣 날짜별 예상 걸음 수", "rows": rows})
        if sleep:
            ev["metrics"].append(("최근 평균 수면", f"{sum(r['수면(시간)'] for r in sleep) / len(sleep):.1f}시간", None))
    return ev


# =====================================================================
# 꾸미기 시안 (12/5): 컨디션 얼굴 캐릭터 + 날씨 아이콘 — 직접 그린 SVG (외부 이미지·저작권 걱정 없음)
# =====================================================================
MOOD_TEXT = {
    "good": ("컨디션 좋아요!", "잘 자고 피로도도 낮아요. 계획대로 움직여도 괜찮아요."),
    "okay": ("컨디션 보통이에요", "무리하지 않게 중간중간 쉬어 가요."),
    "tired": ("많이 피곤해 보여요", "수면이 부족하거나 피로도가 높아요. 오늘은 걷는 양을 조절해요."),
}
MOOD_BG = {"good": "#E3F4E1", "okay": "#FFF4D6", "tired": "#EFE7F6"}


def mood_of(biometrics: dict) -> Optional[str]:
    """어젯밤 수면·피로도로 얼굴 표정 결정: 수면 6시간 미만 또는 피로도 4 이상 → tired, 7시간 이상 + 피로도 2 이하 → good"""
    rows = sleep_rows(biometrics)
    if not rows:
        return None
    h, f = rows[-1]["수면(시간)"], rows[-1].get("피로도(1~5)")
    if h < SHORT_SLEEP_LINE or (f is not None and f >= 4):
        return "tired"
    if h >= 7 and (f is None or f <= 2):
        return "good"
    return "okay"


def face_svg(mood: str, size: int = 104) -> str:
    """컨디션 얼굴 캐릭터 (good / okay / tired)"""
    eyes = {
        "good": "<path d='M36 55 Q44 45 52 55' stroke='#4A3B33' stroke-width='3.5' fill='none' stroke-linecap='round'/>"
                "<path d='M68 55 Q76 45 84 55' stroke='#4A3B33' stroke-width='3.5' fill='none' stroke-linecap='round'/>",
        "okay": "<circle cx='44' cy='54' r='4.5' fill='#4A3B33'/><circle cx='76' cy='54' r='4.5' fill='#4A3B33'/>",
        "tired": "<ellipse cx='44' cy='63' rx='10' ry='5' fill='#7E6A9A' opacity='0.55'/>"
                 "<ellipse cx='76' cy='63' rx='10' ry='5' fill='#7E6A9A' opacity='0.55'/>"
                 "<path d='M35 55 Q44 60 53 55' stroke='#4A3B33' stroke-width='3.5' fill='none' stroke-linecap='round'/>"
                 "<path d='M67 55 Q76 60 85 55' stroke='#4A3B33' stroke-width='3.5' fill='none' stroke-linecap='round'/>",
    }[mood]
    mouth = {
        "good": "<path d='M44 72 Q60 92 76 72 Z' fill='#E8685A'/>",
        "okay": "<path d='M48 77 Q60 81 72 77' stroke='#4A3B33' stroke-width='3' fill='none' stroke-linecap='round'/>",
        "tired": "<path d='M46 81 Q51 76 56 81 Q61 86 66 81 Q71 76 74 81' stroke='#4A3B33' stroke-width='3' fill='none' stroke-linecap='round'/>",
    }[mood]
    extra = {
        "good": "<path d='M96 24 l3 7 7 3 -7 3 -3 7 -3 -7 -7 -3 7 -3z' fill='#FFC531'/>",
        "okay": "",
        "tired": "<path d='M92 30 q6 9 0 13 q-6 -4 0 -13z' fill='#7FB8E6'/>"
                 "<text x='92' y='22' font-size='13' font-weight='700' fill='#7E6A9A' font-family='sans-serif'>z</text>"
                 "<text x='101' y='14' font-size='10' font-weight='700' fill='#7E6A9A' font-family='sans-serif'>z</text>",
    }[mood]
    cheek = "0.55" if mood == "good" else "0.25"
    return (f"<svg width='{size}' height='{size}' viewBox='0 0 120 120' role='img' aria-label='{MOOD_TEXT[mood][0]}'>"
            f"<circle cx='60' cy='60' r='57' fill='{MOOD_BG[mood]}'/>"
            "<circle cx='60' cy='62' r='42' fill='#FFDDB8' stroke='#E5B486' stroke-width='2'/>"
            "<path d='M40 28 Q60 12 80 28 Q70 22 60 26 Q50 22 40 28z' fill='#5B4636'/>"
            f"<circle cx='36' cy='70' r='6' fill='#F59A8B' opacity='{cheek}'/>"
            f"<circle cx='84' cy='70' r='6' fill='#F59A8B' opacity='{cheek}'/>"
            f"{eyes}{mouth}{extra}</svg>")


def weather_kind(condition: str) -> str:
    c = str(condition or "")
    if "눈" in c:
        return "snow"
    if "천둥" in c or "뇌우" in c:
        return "thunder"
    if "비" in c or "소나기" in c:
        return "rain"
    if "조금" in c or "대체로" in c:
        return "partly"
    if "흐" in c or "구름" in c:
        return "cloud"
    if "맑" in c:
        return "sun"
    return "partly"


def weather_svg(condition: str, size: int = 64) -> str:
    """날씨 아이콘: 맑음=해, 구름조금=해+구름, 흐림=구름, 비=비구름, 천둥=번개, 눈=눈사람"""
    sun = ("<g stroke='#FFB400' stroke-width='4' stroke-linecap='round'>"
           "<line x1='40' y1='8' x2='40' y2='16'/><line x1='40' y1='64' x2='40' y2='72'/>"
           "<line x1='8' y1='40' x2='16' y2='40'/><line x1='64' y1='40' x2='72' y2='40'/>"
           "<line x1='17' y1='17' x2='23' y2='23'/><line x1='57' y1='57' x2='63' y2='63'/>"
           "<line x1='17' y1='63' x2='23' y2='57'/><line x1='57' y1='23' x2='63' y2='17'/></g>"
           "<circle cx='40' cy='40' r='15' fill='#FFC531'/>")
    cloud = lambda dx=0, dy=0, c="#B9C6D8": (
        f"<g transform='translate({dx} {dy})' fill='{c}'><circle cx='28' cy='46' r='12'/><circle cx='42' cy='38' r='15'/>"
        "<circle cx='56' cy='47' r='11'/><rect x='18' y='45' width='48' height='14' rx='7'/></g>")
    kind = weather_kind(condition)
    body = {
        "sun": sun,
        "partly": "<g transform='translate(-8 -8) scale(0.8)'>" + sun + "</g>" + cloud(4, 6, "#C9D4E3"),
        "cloud": cloud(-2, -4) + cloud(6, 6, "#9FB0C8"),
        "rain": cloud(-2, -10, "#8FA3BF") + "<g stroke='#4A90E2' stroke-width='3.5' stroke-linecap='round'>"
                "<line x1='26' y1='56' x2='22' y2='66'/><line x1='40' y1='56' x2='36' y2='66'/><line x1='54' y1='56' x2='50' y2='66'/></g>",
        "thunder": cloud(-2, -10, "#7D8DA6") + "<path d='M42 50 L32 64 L40 64 L34 76 L50 58 L42 58 L48 50z' fill='#FFC531'/>",
        "snow": "<circle cx='40' cy='54' r='16' fill='#FFFFFF' stroke='#9DB4E0' stroke-width='2'/>"
                "<circle cx='40' cy='28' r='11' fill='#FFFFFF' stroke='#9DB4E0' stroke-width='2'/>"
                "<circle cx='36' cy='26' r='1.8' fill='#333'/><circle cx='44' cy='26' r='1.8' fill='#333'/>"
                "<path d='M40 29 L50 31 L40 32z' fill='#FF8A3D'/>"
                "<rect x='29' y='36' width='22' height='5' rx='2.5' fill='#E8685A'/>"
                "<circle cx='40' cy='50' r='1.8' fill='#333'/><circle cx='40' cy='57' r='1.8' fill='#333'/>",
    }[kind]
    return f"<svg width='{size}' height='{size}' viewBox='0 0 80 80' role='img' aria-label='{condition}'>{body}</svg>"


def condition_card(values: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """답변 위쪽 컨디션 카드: 얼굴 캐릭터 + 한 줄 요약 + 아이콘 붙은 근거 + 오늘 날씨"""
    ctx = values.get("context_data") or {}
    bio = ctx.get("biometrics") or {}
    mood = mood_of(bio)
    today_w = next((w for w in ctx.get("weather") or [] if w.get("date") == ctx.get("today")), None)
    if not mood and not today_w:
        return None
    lines = []
    sleep = sleep_rows(bio)
    if sleep:
        last, avg = sleep[-1]["수면(시간)"], sum(r["수면(시간)"] for r in sleep) / len(sleep)
        diff = last - avg
        cmp = "평균과 비슷해요" if abs(diff) < 0.3 else f"최근 평균보다 {abs(diff):.1f}시간 {'적어요' if diff < 0 else '많아요'}"
        lines.append(f"🌙 어젯밤 수면 <b>{last}시간</b> · {cmp}")
        if sleep[-1].get("피로도(1~5)") is not None:
            lines.append(f"🔋 피로도 <b>{sleep[-1]['피로도(1~5)']} / 5</b>")
    if values.get("request_type") == "purchase_consultation":
        days = day_steps_rows(ctx)
        if days:
            t = f"👣 오늘 <b>{days[0]['걸음 수']:,}보</b>"
            if len(days) > 1 and days[1]["걸음 수"] > 0:     # 일정에 시간이 없으면 추정 0 → 표시 안 함
                gap = days[1]["걸음 수"] - days[0]["걸음 수"]
                t += f" · 내일 예상 <b>{days[1]['걸음 수']:,}보</b> ({abs(gap):,}보 {'적음' if gap < 0 else '많음'})"
            lines.append(t)
        km = today_distance(ctx)
        if km is not None:
            lines.append(f"📏 오늘 이동 거리 <b>{km}km</b>")
        moves = transport_summary(tomorrow_events(ctx))
        dist = events_distance_km(tomorrow_events(ctx))
        if moves or dist is not None:
            lines.append("🗺️ 내일 이동: " + " · ".join(x for x in (moves, f"예상 {dist}km" if dist is not None else None) if x))
    elif bio.get("steps_today") is not None and values.get("request_type") == "morning_briefing":
        lines.append(f"👣 오늘 지금까지 <b>{bio['steps_today']:,}보</b>")
    return {"mood": mood, "title": MOOD_TEXT[mood][0] if mood else "오늘의 상태",
            "subtitle": MOOD_TEXT[mood][1] if mood else "", "lines": lines,
            "weather": today_w}


def weather_strip(values: Dict[str, Any]) -> List[Dict[str, Any]]:
    """여행 일정: 날짜별 날씨 아이콘 + 도보량 (일정 표 위에 한 줄)"""
    ctx = values.get("context_data") or {}
    rows = trip_walk_rows((values.get("draft_proposal") or {}).get("days") or [], ctx.get("weather") or [])
    return [r for r in rows if r.get("날씨")]


# =====================================================================
# 저녁 회고 화면 (12/6 회의: 당일 회고 장면 1개 포함)
#   "오늘 하루 표정" 카드 + 오늘 걸음 그래프 + 오늘 일정 돌아보기 표
#   회고 에이전트 출력 모양(RecallResult)에 기대지 않고 맥락 데이터만으로 그린다 → 에이전트 구현과 상관없이 동작
#   목적: 오늘(걸음·수면·지출·먹은 것)을 돌아보고 내일 일정·구매에 반영 → 카드 아래에 '내일 미리보기'
# =====================================================================
DAY_MOOD_TEXT = {
    "good": ("가뿐한 하루였어요", "무리 없이 잘 보냈어요. 내일도 지금 페이스면 좋아요."),
    "okay": ("알찬 하루였어요", "적당히 움직였어요. 자기 전에 가볍게 스트레칭해 보세요."),
    "tired": ("고생 많은 하루였어요", "많이 걷고 피로가 쌓였어요. 오늘은 푹 쉬고, 내일 일정은 무리 없게 볼게요."),
}
HEAVY_DAY_STEPS = 20000     # 이만큼 걸으면 '고생 많은 하루' (임시 기준 — 삼성 헬스 데이터로 보정)
LIGHT_DAY_STEPS = 12000     # 이보다 적게 걷고 잘 잤으면 '가뿐한 하루'


def _today_steps(ctx: dict) -> Optional[int]:
    """오늘 걸음 수: steps_today(실제) → 없으면 hourly_steps 합 → 없으면 None"""
    bio = ctx.get("biometrics") or {}
    if bio.get("steps_today") is not None:
        return int(bio["steps_today"])
    hourly = bio.get("hourly_steps")
    return sum(int(r.get("steps") or 0) for r in hourly) if hourly else None


def day_mood(ctx: dict) -> Optional[str]:
    """하루 전체 표정: 많이 걸었거나(2만 보↑) 피로도 4↑, 또는 수면 부족 + 1만 2천 보↑ → tired /
    1만 2천 보 미만 + 7시간↑ 수면 + 피로도 2↓ → good / 나머지 okay"""
    steps = _today_steps(ctx)
    sleep = sleep_rows(ctx.get("biometrics") or {})
    if steps is None and not sleep:
        return None
    h = sleep[-1]["수면(시간)"] if sleep else None
    f = sleep[-1].get("피로도(1~5)") if sleep else None
    s = steps or 0
    if s >= HEAVY_DAY_STEPS or (f is not None and f >= 4) or (h is not None and h < SHORT_SLEEP_LINE and s >= LIGHT_DAY_STEPS):
        return "tired"
    if s < LIGHT_DAY_STEPS and (h is None or h >= 7) and (f is None or f <= 2):
        return "good"
    return "okay"


def _spent_today(ctx: dict) -> List[str]:
    """오늘 지출 기록을 통화별로 합친 문구 (예: ['3,200 JPY'])"""
    today = str(ctx.get("today") or "")
    sums: Dict[str, float] = {}
    for r in (ctx.get("spending") or {}).get("records") or []:
        if str(r.get("purchase_date") or "")[:10] == today and r.get("price") is not None:
            cur = (r.get("currency") or "KRW").upper()
            sums[cur] = sums.get(cur, 0) + float(r["price"])
    return [_money(v, cur) for cur, v in sums.items()]


def _meals_today(ctx: dict) -> List[str]:
    """오늘 먹은 것 (12/7 리드 확정: context_data.meals_today = [{"time", "food", "place"?}], 오늘 것만)"""
    out = []
    for m in ctx.get("meals_today") or []:
        food = m.get("food") if isinstance(m, dict) else m
        place = m.get("place") if isinstance(m, dict) else None
        if food:
            out.append(f"{food}({place})" if place else str(food))
    return out


def tomorrow_preview(ctx: dict) -> Optional[Dict[str, Any]]:
    """내일 미리보기: 내일 날씨 + 일정 기반 예상 걸음 수 + 오늘과 비교한 한 줄"""
    days = day_steps_rows(ctx)
    if len(days) < 2 or days[1]["걸음 수"] <= 0:
        return None
    today, tmr = days[0], days[1]
    gap = tmr["걸음 수"] - today["걸음 수"]
    if tmr["도보 많음"] == "예":
        tip = "내일도 많이 걷는 일정이 있어요. 발 피로 관리와 중간 휴식을 챙겨요."
    elif gap < 0:
        tip = "내일은 오늘보다 덜 걸어요. 회복하기 좋은 날이에요."
    else:
        tip = "내일은 오늘과 비슷하게 움직여요."
    return {"date": tmr["날짜"], "weather": tmr.get("날씨") or "", "steps": tmr["걸음 수"], "gap": gap, "tip": tip,
            "transport": " · ".join(x for x in (transport_summary(tomorrow_events(ctx)),
                                                 (f"예상 {events_distance_km(tomorrow_events(ctx))}km"
                                                  if events_distance_km(tomorrow_events(ctx)) is not None else None)) if x) or None}


def day_review_card(values: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """저녁 회고 '오늘 하루 표정' 카드 (condition_card와 같은 모양 + tomorrow)"""
    ctx = values.get("context_data") or {}
    mood = day_mood(ctx)
    today_w = next((w for w in ctx.get("weather") or [] if w.get("date") == ctx.get("today")), None)
    if not mood and not today_w:
        return None
    lines = []
    steps = _today_steps(ctx)
    if steps is not None:   # 예상 대비 비교는 걸음 수 기준(WALK_STEPS_PER_HOUR)을 삼성 헬스로 보정한 뒤 추가
        km = today_distance(ctx)
        lines.append(f"👣 오늘 <b>{steps:,}보</b>" + (f" · 📏 <b>{km}km</b>" if km is not None else ""))
    sleep = sleep_rows(ctx.get("biometrics") or {})
    if sleep:
        t = f"🌙 어젯밤 수면 <b>{sleep[-1]['수면(시간)']}시간</b>"
        if sleep[-1].get("피로도(1~5)") is not None:
            t += f" · 피로도 <b>{sleep[-1]['피로도(1~5)']} / 5</b>"
        lines.append(t)
    events = ctx.get("calendar_events") or []
    if events:
        heavy = sum(1 for e in events if e.get("walking_level") == "많음")
        lines.append(f"📅 오늘 일정 <b>{len(events)}개</b>" + (f" · 많이 걷는 일정 {heavy}개" if heavy else ""))
    spent = _spent_today(ctx)
    if spent:
        lines.append(f"💳 오늘 지출 <b>{' + '.join(spent)}</b>")
    meals = _meals_today(ctx)
    if meals:
        lines.append(f"🍽️ 오늘 먹은 것: {', '.join(meals)}")
    return {"mood": mood, "title": DAY_MOOD_TEXT[mood][0] if mood else "오늘 하루",
            "subtitle": DAY_MOOD_TEXT[mood][1] if mood else "", "lines": lines,
            "weather": today_w, "tomorrow": tomorrow_preview(ctx)}


def today_review_rows(events: List[dict]) -> List[Dict[str, str]]:
    """오늘 일정 돌아보기 표: 시간·일정·도보량·예상 걸음 수"""
    rows = []
    has_move = any(e.get("transport_mode") for e in events or [])
    has_dist = any(e.get("transport_distance_km") is not None for e in events or [])
    for e in sorted(events or [], key=lambda x: str(x.get("start_time"))):
        rate = WALK_STEPS_PER_HOUR.get(e.get("walking_level"), WALK_STEPS_PER_HOUR["보통"] / 2)
        row = {"시간": f"{e.get('start_time', '')}~{e.get('end_time', '')}", "일정": e.get("title") or "",
               "도보량": e.get("walking_level") or "모름"}
        if has_move:
            row["이동 수단"] = e.get("transport_mode") or ""
        if has_dist:
            row["예상 거리"] = f"{e['transport_distance_km']}km" if e.get("transport_distance_km") is not None else ""
        row["예상 걸음 수"] = f"{int(round(_hours(e) * rate, -2)):,}보"
        rows.append(row)
    return rows
