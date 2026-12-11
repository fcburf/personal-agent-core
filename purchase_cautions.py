"""구매 상담 확장 — 상황 신호 수집 + 주의 안내 (구매 에이전트 · 서경, 12/6 회의 결정)

구매 상담 결과를 두 종류로 낸다: 구매 판단(추천·보류·수량, purchase_nodes.py) + 주의 안내(cautions, 이 파일).
사용자가 아무것도 사려고 하지 않아도 주의 안내는 할 수 있다 (advice_only_proposal).

상황 신호 (맥락에 있는 것만 쓴다. 없는 값은 지어내지 않는다):
  condition  컨디션: 오늘 걸음 수·이동 거리, 최근 수면·피로도      ← biometrics
  transport  이동: 내일 일정의 이동 수단·예상 거리·도보량            ← trip_schedule[].events[].transport_mode 등
  meals      음식: 오늘 먹은 것                                     ← meals_today
  weather    날씨: 오늘·내일                                        ← weather
  destination 여행지 특성: 여행지 이름 + Gemini의 일반 지식          ← trip.destination

안전 장치 (Critic PB5와 같은 기준):
  - 음식·건강 주의는 "일반적으로 알려진 주의" 수준으로만 쓴다. 진단·복용량·단정 금지.
  - 모든 주의 안내에 어떤 신호에서 나왔는지 근거를 붙인다. 근거 신호가 맥락에 없으면 버린다.
  - Gemini가 쓴 문장은 critic_rules.health_assertions(원형 님 PB5 코드 필터)로 한 번 더 걸러 통과한 것만 내보낸다.
  - Gemini 호출이 실패하거나 PURCHASE_CAUTIONS_LLM=off 이면 코드 규칙(날씨·이동·컨디션)만으로 만든다.
여행지·통화·상품은 코드에 고정하지 않는다 (기준값만 아래 상수로 둠).
"""
import json
import os
from datetime import date, timedelta
from typing import Any, Dict, List, Optional

from pydantic import BaseModel, Field

from config import llm_small
from critic_rules import health_assertions
from state import get_last_user_message

MAX_CAUTIONS = 3
HOT_TEMP_C = 30                 # 이 기온 이상이면 더위 주의
COLD_TEMP_C = 3                 # 이 기온 이하면 추위 주의
MANY_STEPS = 20000              # 오늘 이만큼 걸었으면 '많이 걸은 날'
HIGH_FATIGUE = 4                # 피로도(1~5) 이 값 이상
LONG_TRANSIT_KM = 50            # 내일 대중교통·기타 이동 거리 합이 이 값 이상이면 장거리 이동
RAIN_WORDS = ("비", "소나기", "rain", "shower", "뇌우", "태풍")
SIGNAL_KEYS = ("condition", "transport", "meals", "weather", "destination")
SIGNAL_LABELS = {"condition": "컨디션", "transport": "이동", "meals": "오늘 먹은 것", "weather": "날씨",
                 "destination": "여행지"}


def _parse_date(value) -> Optional[date]:
    try:
        return date.fromisoformat(str(value)[:10])
    except (TypeError, ValueError):
        return None


# ---------------------------------------------------------------------
# 1. 상황 신호 수집 (코드) — 맥락에 실제로 있는 값만
# ---------------------------------------------------------------------
def collect_signals(ctx: Dict[str, Any]) -> Dict[str, Any]:
    ctx = ctx or {}
    today = _parse_date(ctx.get("today")) or date.today()
    tomorrow = today + timedelta(days=1)
    signals: Dict[str, Any] = {}

    # 컨디션
    bio = ctx.get("biometrics") or {}
    rows = sorted((r for r in bio.get("recent") or [] if isinstance(r, dict) and r.get("date")), key=lambda r: r["date"])
    today_row = next((r for r in rows if str(r["date"])[:10] == today.isoformat()), None)
    last = today_row or (rows[-1] if rows else None)
    cond = {}
    steps = bio.get("steps_today") if bio.get("steps_today") is not None else (today_row or {}).get("steps")
    if steps is not None:
        cond["steps_today"] = steps
    if today_row and today_row.get("distance_km") is not None:
        cond["distance_km"] = today_row["distance_km"]
    if last and last.get("sleep_hours") is not None:
        cond["sleep_hours"] = last["sleep_hours"]
    if last and last.get("fatigue_level") is not None:
        cond["fatigue_level"] = last["fatigue_level"]
    if cond:
        signals["condition"] = cond

    # 이동 (내일 일정)
    day = next((d for d in ctx.get("trip_schedule") or [] if _parse_date(d.get("date")) == tomorrow), None)
    if day and day.get("events"):
        events = [{k: e.get(k) for k in ("title", "walking_level", "transport_mode", "transport_distance_km")
                   if e.get(k) not in (None, "", "unknown")} for e in day["events"]]
        transit_km = sum(float(e.get("transport_distance_km") or 0) for e in day["events"]
                         if e.get("transport_mode") in ("대중교통", "기타"))
        signals["transport"] = {
            "date": tomorrow.isoformat(),
            "events": events,
            "heavy_walking_titles": [e.get("title") for e in day["events"] if e.get("walking_level") == "많음"],
            "modes": sorted({e["transport_mode"] for e in day["events"] if e.get("transport_mode")}),
            "transit_km": round(transit_km, 1) if transit_km else None,
        }

    # 음식
    meals = [{k: m.get(k) for k in ("time", "food", "place") if m.get(k)}
             for m in ctx.get("meals_today") or [] if isinstance(m, dict) and m.get("food")]
    if meals:
        signals["meals"] = meals

    # 날씨 (오늘·내일만)
    weather = {}
    for w in ctx.get("weather") or []:
        d = _parse_date(w.get("date"))
        if d == today:
            weather["today"] = w
        elif d == tomorrow:
            weather["tomorrow"] = w
    if weather:
        signals["weather"] = weather

    # 여행지
    dest = (ctx.get("trip") or {}).get("destination")
    if dest:
        signals["destination"] = dest
    return signals


# ---------------------------------------------------------------------
# 2. 코드 규칙 주의 안내 (LLM 없이도 나오는 기본)
# ---------------------------------------------------------------------
def _weather_text(w: dict) -> str:
    temps = ""
    if w.get("temp_min_c") is not None and w.get("temp_max_c") is not None:
        temps = f" {w['temp_min_c']}~{w['temp_max_c']}℃"
    return f"{w.get('condition', '')}{temps}".strip()


def rule_cautions(signals: Dict[str, Any]) -> List[Dict[str, str]]:
    out: List[Dict[str, str]] = []
    weather = signals.get("weather") or {}
    transport = signals.get("transport") or {}
    cond = signals.get("condition") or {}

    # 오늘·내일이 같은 종류(비·더위·추위)면 한 문장으로 합친다 ("오늘·내일 낮 기온이 높아요") — 같은 안내 반복 방지
    kinds: Dict[str, List[tuple]] = {"rain": [], "hot": [], "cold": []}
    for when, label in (("today", "오늘"), ("tomorrow", "내일")):
        w = weather.get(when)
        if not w:
            continue
        condition = str(w.get("condition") or "")
        if any(word in condition.lower() for word in RAIN_WORDS):
            kinds["rain"].append((label, w))
        tmax, tmin = w.get("temp_max_c"), w.get("temp_min_c")
        if tmax is not None and tmax >= HOT_TEMP_C:
            kinds["hot"].append((label, w))
        elif tmin is not None and tmin <= COLD_TEMP_C:
            kinds["cold"].append((label, w))
    sentences = {
        "rain": "{days} 비 예보가 있어 우산이나 우비를 챙기는 걸 권해요.",
        "hot": "{days} 낮 기온이 높아요. 더운 날 야외에서는 일반적으로 물을 자주 마시고 햇빛을 피해 쉬는 것이 권장돼요.",
        "cold": "{days} 기온이 낮아 겉옷이나 핫팩을 챙기는 걸 권해요.",
    }
    for kind in ("rain", "hot", "cold"):
        hits = kinds[kind]
        if hits:
            out.append({"signal": "weather",
                        "text": sentences[kind].format(days="·".join(label for label, _ in hits)),
                        "basis": " / ".join(f"날씨 {w.get('date')}: {_weather_text(w)}" for _, w in hits)})

    if transport.get("transit_km") and transport["transit_km"] >= LONG_TRANSIT_KM:
        out.append({"signal": "transport",
                    "text": "내일 장거리 이동이 있어요. 멀미가 걱정되면 미리 약사와 상담해 보는 걸 권해요.",
                    "basis": f"내일({transport.get('date')}) 대중교통·기타 이동 약 {transport['transit_km']:g}km"})

    heavy = transport.get("heavy_walking_titles") or []
    steps, fatigue = cond.get("steps_today"), cond.get("fatigue_level")
    tired = (steps is not None and steps >= MANY_STEPS) or (fatigue is not None and fatigue >= HIGH_FATIGUE)
    if heavy and tired:
        facts = []
        if steps is not None:
            facts.append(f"오늘 {int(steps):,}보")
        if fatigue is not None:
            facts.append(f"피로도 {fatigue}/5")
        out.append({"signal": "condition",
                    "text": "오늘 많이 걸었고 내일도 많이 걷는 일정이 있어요. 일반적으로 피로가 쌓일 수 있으니 중간에 쉬는 시간을 두는 걸 권해요.",
                    "basis": f"{', '.join(facts)} / 내일 도보 '많음': {', '.join(str(t) for t in heavy[:2])}"})
    return out


# ---------------------------------------------------------------------
# 3. Gemini 주의 안내 (음식·여행지 특성처럼 일반 지식이 필요한 것)
# ---------------------------------------------------------------------
class CautionItem(BaseModel):
    signal: str = Field(description=f"근거가 된 신호 이름. 다음 중 하나: {', '.join(SIGNAL_KEYS)}")
    text: str = Field(description="사용자에게 보여 줄 주의 안내 한두 문장 (존댓말). '일반적으로 ~라고 알려져 있어요', "
                                  "'~할 수 있으니 주의하세요'처럼 일반적인 주의로만 쓸 것")
    basis: str = Field(description="근거 한 줄: 신호의 어떤 값에서 나왔는지 (예: '오늘 먹은 것 12:30 두리안'). 신호에 있는 값만")


class CautionOutput(BaseModel):
    cautions: List[CautionItem] = Field(default_factory=list, description="주의 안내 (최대 3개). 알릴 것이 없으면 빈 목록")


def llm_cautions(user_message: str, signals: Dict[str, Any], item: str = "") -> List[Dict[str, str]]:
    prompt = f"""당신은 여행 중 구매 상담 에이전트의 '주의 안내' 단계입니다.
아래 상황 신호와 사용자 메시지를 보고, 사용자가 알면 좋은 주의할 점을 최대 {MAX_CAUTIONS}개 고르세요.
사지 않아도 되는 조언도 됩니다 (예: 오늘 먹은 음식과 함께 피하는 것이 좋다고 알려진 것, 여행지에서 흔히 챙기는 것).

[절대 규칙 — Critic PB5]
- 신호에 없는 사실을 근거로 쓰지 마세요. 사용자의 건강 상태·질병·체질을 추측하지 마세요.
- "일반적으로 알려진 주의" 수준으로만 쓰세요. 진단처럼 단정하지 말고("~입니다", "반드시", "무조건" 금지),
  모든 문장에 "일반적으로", "~라고 알려져 있어요", "~할 수 있으니" 같은 완화 표현을 넣으세요.
- 약 이름과 복용량을 정해 주지 마세요. 필요하면 "약사와 상담"을 권하세요.
- signal에는 근거가 된 신호 이름을, basis에는 그 신호의 실제 값을 적으세요.
- 사용자 메시지와 관련 있는 것을 먼저, 관련 없는 일반론은 넣지 마세요. 알릴 것이 없으면 빈 목록을 내세요.

[사용자 메시지]
{user_message}

[사려는 것] {item or "없음 / 불명확"}

[상황 신호]
{json.dumps(signals, ensure_ascii=False, default=str)}
"""
    try:
        res: CautionOutput = llm_small.with_structured_output(CautionOutput).invoke(prompt)
        return [c.model_dump() for c in res.cautions]
    except Exception as e:
        print(f" -> [경고] 주의 안내 LLM 실패, 코드 규칙만 사용: {e}")
        return []


def _is_safe(item: Dict[str, str], signals: Dict[str, Any]) -> bool:
    """근거 신호가 실제로 있고, 건강 단정·복용량 표현이 없는 문장만 통과."""
    text, basis = str(item.get("text") or "").strip(), str(item.get("basis") or "").strip()
    if not text or not basis or item.get("signal") not in signals:
        return False
    return not health_assertions({"cautions": [text, basis]}, fields=("cautions",))


def build_cautions(user_message: str, ctx: Dict[str, Any], item: str = "", use_llm: Optional[bool] = None) -> Dict[str, Any]:
    """반환: {cautions: [문자열], caution_details: [{signal, text, basis}], signals: {...}}"""
    signals = collect_signals(ctx)
    if use_llm is None:
        use_llm = os.getenv("PURCHASE_CAUTIONS_LLM", "on").lower() != "off"
    found = (llm_cautions(user_message, signals, item) if (use_llm and signals) else []) + rule_cautions(signals)

    details, seen = [], set()
    for c in found:
        key = (c.get("signal"), str(c.get("text") or "")[:12])
        if key in seen or not _is_safe(c, signals):
            continue
        seen.add(key)
        details.append({"signal": c["signal"], "text": str(c["text"]).strip(), "basis": str(c["basis"]).strip()})
        if len(details) >= MAX_CAUTIONS:
            break
    return {
        "cautions": [f"{d['text']} (근거: {d['basis']})" for d in details],
        "caution_details": details,
        "signals": signals,
    }


def signal_evidence(signals: Dict[str, Any]) -> List[str]:
    """'자세히 보기'용: 이번 상담이 본 상황 신호 한 줄씩."""
    out = []
    cond = signals.get("condition") or {}
    if cond:
        parts = []
        if cond.get("steps_today") is not None:
            parts.append(f"오늘 {int(cond['steps_today']):,}보")
        if cond.get("sleep_hours") is not None:
            parts.append(f"수면 {cond['sleep_hours']}시간")
        if cond.get("fatigue_level") is not None:
            parts.append(f"피로도 {cond['fatigue_level']}/5")
        out.append("신호[컨디션]: " + ", ".join(parts))
    tr = signals.get("transport") or {}
    if tr:
        parts = [f"이동 수단 {'·'.join(tr['modes'])}"] if tr.get("modes") else []
        if tr.get("transit_km"):
            parts.append(f"이동 약 {tr['transit_km']:g}km")
        parts.append(f"도보 '많음' 일정 {len(tr.get('heavy_walking_titles') or [])}개")
        out.append(f"신호[이동] 내일({tr.get('date')}): " + ", ".join(parts))
    if signals.get("meals"):
        out.append("신호[오늘 먹은 것]: " + ", ".join(str(m.get("food")) for m in signals["meals"]))
    for when, label in (("today", "오늘"), ("tomorrow", "내일")):
        w = (signals.get("weather") or {}).get(when)
        if w:
            out.append(f"신호[날씨] {label}: {_weather_text(w)}")
    if signals.get("destination"):
        out.append(f"신호[여행지]: {signals['destination']}")
    return out


# ---------------------------------------------------------------------
# 4. 구매 요청이 아닐 때: 주의 안내만 하는 제안
# ---------------------------------------------------------------------
def advice_only_proposal(state: Dict[str, Any], ctx: Dict[str, Any], intent: Dict[str, Any]) -> Dict[str, Any]:
    """사용자가 물건을 사려는 게 아니라 '~해도 될까?'처럼 조언을 구할 때.
    PurchaseProposal 모양은 유지하되(decision='hold', recommended=None) advice_only=True로 표시한다.
    → Critic은 PB5(건강 단정)·PD1(다시 볼 조건)만 검사하게 되고, 화면은 cautions를 그대로 보여 준다."""
    user_message = get_last_user_message(state)
    built = build_cautions(user_message, ctx, intent.get("item", ""))
    has = bool(built["cautions"])
    return {
        "decision": "hold",
        "advice_only": True,
        "item": intent.get("item") or "주의 안내",
        "category": intent.get("category"),
        "recommended": None,
        "quantity_basis": None,
        "purchase_context": intent.get("purchase_context"),
        "criteria": [],
        "candidates": [],
        "impulse_signals": [],
        "evidence": signal_evidence(built["signals"]),
        "revisit_at": None,
        "revisit_condition": "사고 싶은 물건이 생기면 상품 이름과 함께 다시 물어봐 주세요",
        "hold_reasons": ["구매 요청이 아니라서 상품 추천 없이 주의할 점만 안내해요" if has
                         else "구매 요청이 아니고, 지금 데이터로는 따로 안내할 주의 사항이 없어요"],
        "cautions": built["cautions"],
        "caution_details": built["caution_details"],
        "signals": built["signals"],
        "intent": intent,
    }
