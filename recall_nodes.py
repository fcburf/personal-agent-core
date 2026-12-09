"""저녁 회고(당일) 노드 (구매 에이전트 · 서경) — 12/6 회의·12/7 리드 확정 형식

오늘 걸음·수면·지출·먹은 것을 돌아보고, 내일 일정·구매 상담에 반영할 제안을 만든다.

출력 (state.RecallResult, 당일 회고):
  recall_stage : "daily"
  summary      : 오늘을 돌아보는 문장 (데이터에 있는 값만)
  questions    : 질문 목록, 최대 2개 (RC1) — 유도 질문 금지 (RB2)
  tomorrow_tips: [{"target": "일정" | "구매", "text": 제안 문장, "basis": 근거 데이터}]
                 → 다음 날 아침 브리핑은 target "일정", 구매 상담은 target "구매"만 읽는다 (연결은 리드)
  facts        : 회고에 쓴 숫자 원본 (화면·Critic 확인용)

원칙:
  - 숫자(걸음 수·이동 거리·지출)는 코드가 맥락에서 그대로 가져온다 (RB3: 실제와 10% 넘게 다르면 반려).
  - 사용자 답은 해석하지 않고 그대로 comment에 둔다 (RA1: 근거 없는 해석 저장 금지).
  - Gemini는 summary 문장을 자연스럽게 다듬는 데만 쓰고, 결과가 원형 님 코드 검사(check_daily_review)에
    걸리면 코드가 만든 문장을 그대로 쓴다. RECALL_LLM=off 이면 Gemini를 부르지 않는다.
  - 구매 1주·1개월 회상(만족도)은 이번 범위에서 뺐다 (purchase_id·satisfaction 등은 비워 둠).
"""
import json
import os
from datetime import date, timedelta
from typing import Any, Dict, List, Optional

from pydantic import BaseModel, Field

from config import llm_small
from critic_rules import check_daily_review
from purchase_cautions import collect_signals

MAX_QUESTIONS = 2
MAX_TIPS = 3
MANY_STEPS = 20000
RAIN_WORDS = ("비", "소나기", "rain", "shower", "뇌우", "태풍")


def _parse_date(value) -> Optional[date]:
    try:
        return date.fromisoformat(str(value)[:10])
    except (TypeError, ValueError):
        return None


def _money(amount, currency) -> str:
    return f"{round(amount):,} {currency}" if currency else f"{round(amount):,}"


# ---------------------------------------------------------------------
# 1. 오늘 사실 모으기 (코드)
# ---------------------------------------------------------------------
def collect_today_facts(ctx: Dict[str, Any]) -> Dict[str, Any]:
    ctx = ctx or {}
    today = _parse_date(ctx.get("today")) or date.today()
    signals = collect_signals(ctx)
    cond = signals.get("condition") or {}
    facts: Dict[str, Any] = {"date": today.isoformat()}
    for key in ("steps_today", "distance_km", "sleep_hours", "fatigue_level"):
        if cond.get(key) is not None:
            facts[key] = cond[key]

    # 오늘 지출 (통화별 합계) + 남은 여행 예산
    spending = ctx.get("spending") or {}
    trip = ctx.get("trip") or {}
    today_records = [r for r in spending.get("records") or [] if _parse_date(r.get("purchase_date")) == today]
    by_currency: Dict[str, float] = {}
    for r in today_records:
        if r.get("price") is None:
            continue
        cur = (r.get("currency") or trip.get("currency") or "").upper()
        by_currency[cur] = by_currency.get(cur, 0) + r["price"]
    if today_records:
        facts["spent_today"] = by_currency
        facts["spent_items"] = [r.get("item_name") for r in today_records if r.get("item_name")]
    if trip.get("budget") and spending.get("trip_spent") is not None:
        facts["budget_remaining"] = trip["budget"] - spending["trip_spent"]
        facts["budget"] = trip["budget"]
        facts["trip_spent"] = spending["trip_spent"]
        facts["budget_currency"] = trip.get("currency")

    if signals.get("meals"):
        facts["meals"] = [m.get("food") for m in signals["meals"]]

    events = ctx.get("calendar_events") or []
    if events:
        facts["events_today"] = len(events)
        facts["heavy_events_today"] = [e.get("title") for e in events if e.get("walking_level") == "많음"]

    # 내일
    tr = signals.get("transport") or {}
    if tr:
        facts["tomorrow"] = {"date": tr.get("date"), "heavy_walking_titles": tr.get("heavy_walking_titles") or [],
                             "event_titles": [e.get("title") for e in tr.get("events") or [] if e.get("title")]}
    w = (signals.get("weather") or {}).get("tomorrow")
    if w:
        facts["weather_tomorrow"] = w
    trip_end = _parse_date(trip.get("end_date"))
    facts["is_last_day"] = bool(trip_end and trip_end <= today)
    return facts


# ---------------------------------------------------------------------
# 2. 코드가 만드는 회고 (LLM 없이도 완성)
# ---------------------------------------------------------------------
def code_summary(facts: Dict[str, Any]) -> str:
    parts = []
    if facts.get("steps_today") is not None:
        km = f"({facts['distance_km']}km)" if facts.get("distance_km") is not None else ""
        parts.append(f"오늘은 {int(facts['steps_today']):,}보{km}를 걸었어요.")
    if facts.get("sleep_hours") is not None:
        parts.append(f"지난밤 수면은 {facts['sleep_hours']}시간이었어요.")
    if facts.get("spent_today"):
        spent = " + ".join(_money(v, c) for c, v in facts["spent_today"].items())
        tail = ""
        if facts.get("budget_remaining") is not None:
            tail = f", 남은 여행 예산은 {_money(facts['budget_remaining'], facts.get('budget_currency'))}예요"
        parts.append(f"오늘 지출은 {spent}({len(facts.get('spent_items') or [])}건){tail}.")
    elif facts.get("budget_remaining") is not None:
        parts.append(f"남은 여행 예산은 {_money(facts['budget_remaining'], facts.get('budget_currency'))}예요.")
    if facts.get("meals"):
        parts.append(f"오늘 먹은 것은 {', '.join(str(m) for m in facts['meals'])}이에요.")
    return " ".join(parts)


def code_tips(facts: Dict[str, Any]) -> List[Dict[str, str]]:
    tips: List[Dict[str, str]] = []
    tomorrow = facts.get("tomorrow") or {}
    heavy = tomorrow.get("heavy_walking_titles") or []
    steps = facts.get("steps_today")
    if heavy:
        basis = f"내일({tomorrow.get('date')}) 도보 '많음' 일정: {', '.join(str(t) for t in heavy[:3])}"
        if steps is not None:
            basis += f" / 오늘 {int(steps):,}보"
        tips.append({"target": "일정",
                     "text": f"내일도 많이 걷는 일정이 {len(heavy)}개 있어요. 일정 사이에 쉬는 시간을 넣는 걸 권해요.",
                     "basis": basis})
        if steps is not None and steps >= MANY_STEPS:
            tips.append({"target": "구매",
                         "text": "발 피로 용품이 필요하면 내일 많이 걷는 일정 기준으로 필요한 만큼만 사는 걸 권해요.",
                         "basis": basis})
    elif tomorrow.get("event_titles"):
        tips.append({"target": "일정", "text": "내일은 많이 걷는 일정이 없어요. 오늘 쌓인 피로를 풀 수 있게 여유 있게 움직여도 좋아요.",
                     "basis": f"내일({tomorrow.get('date')}) 일정 {len(tomorrow['event_titles'])}개 중 도보 '많음' 0개"})

    w = facts.get("weather_tomorrow") or {}
    if any(word in str(w.get("condition") or "").lower() for word in RAIN_WORDS):
        tips.append({"target": "구매", "text": "내일 비 예보가 있어요. 우산이나 우비가 없다면 미리 챙기는 걸 권해요.",
                     "basis": f"날씨 {w.get('date')}: {w.get('condition')}"})

    if facts.get("budget_remaining") is not None and not facts.get("is_last_day"):
        tips.append({"target": "구매",
                     "text": f"남은 여행 예산은 {_money(facts['budget_remaining'], facts.get('budget_currency'))}예요. "
                             "내일 쇼핑은 이 범위 안에서 보는 걸 권해요.",
                     "basis": f"여행 예산 {_money(facts['budget'], facts.get('budget_currency'))} − "
                              f"사용 {_money(facts['trip_spent'], facts.get('budget_currency'))}"})
    return tips[:MAX_TIPS]


def code_questions(facts: Dict[str, Any]) -> List[str]:
    qs = ["오늘 일정 중 가장 기억에 남는 것은 무엇이었나요?"]
    if (facts.get("tomorrow") or {}).get("event_titles"):
        qs.append("내일 일정에서 바꾸거나 줄이고 싶은 부분이 있나요?")
    return qs[:MAX_QUESTIONS]


# ---------------------------------------------------------------------
# 3. Gemini로 summary 다듬기 (선택) — 걸리면 코드 문장 사용
# ---------------------------------------------------------------------
class ReviewText(BaseModel):
    summary: str = Field(description="오늘을 돌아보는 2~3문장 (존댓말). 제공된 사실의 숫자를 그대로 쓸 것")


def polish_summary(facts: Dict[str, Any], draft: str, critic_feedback: str = "") -> Optional[str]:
    prompt = f"""당신은 여행 비서의 '저녁 회고' 단계입니다. 아래 사실만으로 오늘 하루를 돌아보는 문장을 2~3문장으로 쓰세요.

[절대 규칙 — Critic 조건표]
- 숫자(걸음 수, km, 금액)는 아래 사실의 값을 한 글자도 바꾸지 말고 그대로 쓰세요 (RB3). 어림하거나 반올림하지 마세요.
- 사실에 없는 내용(기분, 건강 상태, 날씨, 먹지 않은 음식)을 지어내지 마세요.
- 건강 결과를 단정하지 마세요. "무리했습니다", "근육통이 생깁니다" 대신 "피로가 쌓였을 수 있어요"처럼 쓰세요 (RB5).
- 사용자를 탓하거나 평가하지 마세요 ("너무 많이 쓰셨네요" 금지, RB2).

[오늘 사실]
{json.dumps(facts, ensure_ascii=False, default=str)}

[참고 초안]
{draft}
"""
    if critic_feedback:
        prompt += f"\n[⚠️ 이전 Critic 반려 피드백 — 반드시 반영]\n{critic_feedback}\n"
    try:
        res: ReviewText = llm_small.with_structured_output(ReviewText).invoke(prompt)
        return res.summary.strip() or None
    except Exception as e:
        print(f" -> [경고] 회고 문장 LLM 실패, 코드 문장 사용: {e}")
        return None


# ---------------------------------------------------------------------
# 노드 본체
# ---------------------------------------------------------------------
def recall_interview_node(state: Dict[str, Any]) -> Dict[str, Any]:
    print("[저녁 회고] 오늘 걸음·수면·지출·먹은 것을 돌아보는 중...")
    ctx = state.get("context_data") or {}
    facts = collect_today_facts(ctx)

    summary = code_summary(facts)
    tips = code_tips(facts)
    questions = code_questions(facts)

    is_rework = state.get("critic_verdict") == "rework"
    critic_feedback = (state.get("critic_result") or {}).get("feedback", "") if is_rework else ""
    if summary and os.getenv("RECALL_LLM", "on").lower() != "off" and not is_rework:
        # 재작업 중에는 다듬지 않는다: 반려된 문장 대신 숫자가 확실한 코드 문장으로 돌아간다
        polished = polish_summary(facts, summary, critic_feedback)
        if polished:
            trial = {"recall_stage": "daily", "summary": polished, "questions": questions, "tomorrow_tips": tips}
            problems = check_daily_review(trial, ctx)
            if problems:
                print(f" -> 다듬은 문장이 코드 검사에 걸려 코드 문장 사용: {[p.get('rule') or p for p in problems][:2]}")
            else:
                summary = polished

    # 사용자 답(수정 요청으로 들어온 말)은 해석하지 않고 그대로 둔다 (RA1)
    decision = state.get("user_decision") or {}
    comment = decision.get("feedback") if decision.get("status") == "modify" else None

    result = {
        "recall_stage": "daily",
        "date": facts["date"],
        "summary": summary,
        "questions": questions,
        "tomorrow_tips": tips,
        "facts": facts,
        "comment": comment,
        "skipped": False,
        # 구매 회상(1주·1개월)용 칸 — 당일 회고에서는 비워 둔다
        "purchase_id": None,
        "satisfaction": None,
        "reason_tags": [],
    }
    print(f" -> 회고 완료: 내일 제안 {len(tips)}개, 질문 {len(questions)}개")
    return {"draft_proposal": result}
