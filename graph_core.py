import os
import json
from pathlib import Path
from datetime import datetime, timedelta
from typing import Literal
from pydantic import BaseModel, Field
from langchain_core.prompts import ChatPromptTemplate
from langchain_core.messages import HumanMessage
from langgraph.graph import StateGraph, END
from langgraph.checkpoint.memory import MemorySaver
from state import AgentState
from config import llm_small, llm_large
from planner_nodes import condition_analyzer_node, planner_agent_node
from trip_service import get_active_trip
from calendar_service import get_today_calendar_events, get_trip_schedule
from condition_service import get_biometrics_context
from samsung_health_context import merge_samsung_health_biometrics, DEFAULT_FILE as SAMSUNG_HEALTH_FILE
from weather_service import get_trip_weather
from task_service import get_tasks_context
from purchase_nodes import purchase_advisor_node  # 구매 어드바이저 (서경)
from recall_nodes import recall_interview_node    # 저녁 회고·당일 (서경)
from critic_nodes import run_critic, build_message  # Critic·커뮤니케이터 문구 (원형)
from db_init import init_db

# ==========================================
# [0] Supervisor 구조화 출력 스키마 및 프롬프트
# ==========================================
class SupervisorDecision(BaseModel):
    request_type: Literal[
        "trip_planning",
        "morning_briefing",
        "purchase_consultation",
        "retrospective",
        "general"
    ] = Field(
        description="사용자 입력의 의도를 5가지 유형 중 하나로 정확히 분류"
    )
    reasoning: str = Field(
        description="해당 유형으로 분류한 1줄 이유 (디버깅/모니터링용)"
    )

SUPERVISOR_PROMPT = """당신은 개인 비서 시스템의 요청 라우터(Supervisor)입니다.
사용자의 최근 메시지를 분석하여 다음 5가지 유형 중 가장 적합한 하나로 분류하세요.

[분류 기준]
0. trip_planning (여행 전 일정 정리):
   - 여행 전에 입력한 가고 싶은 곳·먹고 싶은 것을 바탕으로 여행 전체 일정을 짜 달라는 요청
   - 예: "오사카 여행 일정 짜줘", "여행 계획 정리해줘", "3일 동안 어디 갈지 정해줘"
1. morning_briefing (아침 브리핑/일정):
   - 오늘 하루 일정 확인, 스케줄 조정, 컨디션/수면/날씨에 따른 일정 최적화 관련
   - 예: "오늘 일정 어때?", "피곤한데 스케줄 좀 조절해줘", "오늘 하루 브리핑해줘"
2. purchase_consultation (구매 상담):
   - 물건 구매 고민, 살까 말까 추천/보류 요청, 이번 주 지출이나 예산 관련
   - 여행 중 음식·음료·약 섭취 가능 여부나 컨디션·날씨·여행지 기반 주의 안내 질문
   - 예: "키보드 살까 말까?", "이거 사도 괜찮을까?", "지출 점검해줘",
         "다리가 아픈데 휴족시간 몇 장 사는 게 좋을까? 내일도 많이 걸어야 해?" (일정은 수량 판단 근거일 뿐 → 구매 상담),
         "점심에 두리안 먹었는데 저녁에 맥주 마셔도 돼?" (음식·주의 안내 질문 → 구매 상담)
3. retrospective (저녁 회고):
   - 오늘 한 일 완료 체크, 과거 구매한 물건에 대한 만족/후회 피드백
   - 예: "오늘 하루 회고하자", "일정 다 끝냈어", "지난주 산 거 써봤는데 별로야"
4. general (일반 대화):
   - 단순 인사, 비서 사용법 질문, 시스템 소개 등
   - 예: "안녕", "너 뭐 할 줄 알아?", "심심해"

[우선순위 규칙]
- 살지 말지·몇 개 살지·어떤 제품을 살지 묻는다면, 일정·걸음 수·피로가 함께 언급되어도 'purchase_consultation'입니다.
  (일정 언급이 구매 판단의 근거로 쓰인 경우. 예: "내일도 많이 걸어야 해?"는 수량을 정하기 위한 질문)
- 여행 중 음식·음료·약 섭취 가능 여부나 건강·날씨 주의 안내 질문도 'general'이 아니라 'purchase_consultation'으로 분류합니다.
- 일정을 바꿔 달라는 요청이 중심이고 구매는 지나가듯 언급되면 'morning_briefing'을 우선합니다.
- 여행 '전체' 일정을 짜 달라면 trip_planning, '오늘' 일정이면 morning_briefing입니다.
"""

# ==========================================
# [1] 에이전트 노드
# ==========================================
# 새 요청이 시작될 때마다 지난 요청의 흔적을 지우는 칸들.
# (같은 thread_id에서 이전 요청의 user_decision="rejected"나 rework_count=3이 남아 있으면
#  새 요청이 '거절 후'로 오인되거나 재작업 기회 없이 끝나버림)
NEW_REQUEST_RESET = {"user_decision": {}, "rework_count": 0, "is_valid": False, "action_log": []}

def supervisor_node(state: AgentState):
    """소형 LLM(llm_small)을 호출하여 사용자 메시지 기반으로 요청 유형을 지능적으로 판별"""
    print("\n[Supervisor] 사용자 메시지 분석 및 요청 종류 판별 중...")
    
    messages = state.get("messages", [])
    
    # 1. 메시지가 없는 경우(예: 직접 request_type을 넘겼거나 초기 빈 호출) 기본값 방어
    if not messages:
        default_req = state.get("request_type", "morning_briefing")
        print(f" -> 메시지가 없어 기본값 적용: {default_req}")
        return {"request_type": default_req, **NEW_REQUEST_RESET}
    
    # 2. 최근 대화 맥락 3개 추출 (비용 최소화 + 맥락 확보 설계)
    recent_messages = messages[-3:]
    
    # 3. Structured Output LLM 생성
    structured_router = llm_small.with_structured_output(SupervisorDecision)
    
    prompt = ChatPromptTemplate.from_messages([
        ("system", SUPERVISOR_PROMPT),
        *recent_messages
    ])
    
    try:
        chain = prompt | structured_router
        decision: SupervisorDecision = chain.invoke({})
        print(f" -> 판별 결과: [{decision.request_type}] (이유: {decision.reasoning})")
        return {"request_type": decision.request_type, **NEW_REQUEST_RESET}
    except Exception as e:
        print(f" -> [경고] LLM 판별 중 오류 발생, fallback 처리: {e}")
        return {"request_type": "general", **NEW_REQUEST_RESET}

def build_dummy_context(today=None) -> dict:
    """[형식 예시] 맥락 수집 노드가 반환할 context_data 모양 (여행 시나리오, 11/26 확정).
    실제 데모 데이터(오사카 일정·컨디션·날씨)는 지인 님, 구매 이력·예산·상품은 예정 님이 이 형식으로 채움.
    키 이름·필드는 플래너(채린)·구매 에이전트(서경)·Critic(원형)이 그대로 읽으므로 바꾸면 README와 함께 공지."""
    today = today or datetime.now().date()
    d = lambda days: (today + timedelta(days=days)).strftime("%Y-%m-%d")
    return {
        "today": d(0),                       # 기준 날짜 YYYY-MM-DD
        "active_hours": "08:00-23:00",       # 사용자 활동 시간대 (D4)

        # 여행 정보 (여행 전 입력 폼 → trips 테이블) — 지인
        "trip": {
            "trip_id": "trip_osaka",
            "destination": "일본 오사카",
            "start_date": d(-1), "end_date": d(1),          # 오늘 = 여행 2일차
            "accommodation": "난바역 근처 호텔",
            "budget": 60000, "currency": "JPY",              # 여행 예산 (구매 상담·PA1)
            "wishlist": {
                "places": ["도톤보리", "오사카성", "유니버설 스튜디오 재팬"],
                "foods": ["타코야키", "오코노미야키"],
                "activities": ["쿠로몬 시장 구경"],
            },
        },

        # 오늘 일정만 (플래너 A3·D3 검사 대상). walking_level = 많음/보통/적음 — 지인
        "calendar_events": [
            {"id": "evt_d2_1", "title": "유니버설 스튜디오 재팬 (입장 예약)", "start_time": "09:00", "end_time": "17:00",
             "is_fixed": True, "is_adjustable": False, "has_attendees": False,
             "location": "유니버설 스튜디오 재팬", "walking_level": "많음"},
            {"id": "evt_d2_2", "title": "도톤보리 저녁", "start_time": "19:00", "end_time": "20:30",
             "is_fixed": True, "is_adjustable": True, "has_attendees": False,
             "location": "도톤보리", "walking_level": "보통"},
        ],
        "tasks": [],                         # 여행 중에는 보통 비어 있음 (형식은 기존과 동일)

        # 여행 전체 날짜별 일정 (구매 상담이 '남은 일정'을 읽는 곳) — 지인
        "trip_schedule": [
            {"date": d(-1), "events": [
                {"id": "evt_d1_1", "title": "오사카성", "start_time": "13:00", "end_time": "16:00", "walking_level": "많음"}]},
            {"date": d(0), "events": [
                {"id": "evt_d2_1", "title": "유니버설 스튜디오 재팬", "start_time": "09:00", "end_time": "17:00", "walking_level": "많음"},
                {"id": "evt_d2_2", "title": "도톤보리 저녁", "start_time": "19:00", "end_time": "20:30", "walking_level": "보통"}]},
            {"date": d(1), "events": [
                {"id": "evt_d3_1", "title": "쿠로몬 시장", "start_time": "10:00", "end_time": "13:00", "walking_level": "많음"}]},
        ],

        # 최근 3일 수면·피로도 + 오늘 걸음 수 (컨디션 분석, 구매 수량 판단) — 지인
        "biometrics": {
            "recent": [
                {"date": d(-2), "sleep_type": "score", "sleep_score": 78, "sleep_hours": 7.0, "fatigue_level": 2},
                {"date": d(-1), "sleep_type": "manual", "sleep_score": None, "sleep_hours": 5.0, "fatigue_level": 4},
                {"date": d(0),  "sleep_type": "manual", "sleep_score": None, "sleep_hours": 4.0, "fatigue_level": 4},
            ],
            "steps_today": 21000,
        },

        # 날짜별 날씨 (없으면 키 생략 → B1) — 지인
        "weather": [
            {"date": d(0), "condition": "맑음", "temp_min_c": 8, "temp_max_c": 15},
            {"date": d(1), "condition": "비", "temp_min_c": 9, "temp_max_c": 13},
        ],

        # 구매·지출 (예정 님 spending_builder). 여행 중 사용액 포함
        "spending": {
            "records": [
                {"item_name": "타코야키", "category": "식품", "price": 800, "currency": "JPY",
                 "purchase_date": d(-1), "data_source": "manual"},
            ],
            "weekly_total": 84000,
            "monthly_total": 213000,
            "monthly_budget": None,          # 미설정이면 None → PA1 검사 생략
            "trip_spent": 12800,             # 여행 예산 대비 사용액 (trip.currency 기준)
            "by_category": {"식품": 800},
            "data_quality": "ok",
        },

        # 구매 상담 비교 상품 (실서비스는 구매 에이전트가 Google 검색으로 채움, 개발용 더미) — 예정·서경
        "products": [
            {"id": "A", "name": "휴족시간 18매입", "price": 932, "currency": "JPY", "unit_count": 18,
             "source": "dummy", "source_url": None},
            {"id": "B", "name": "샤론파스 40매입", "price": 1180, "currency": "JPY", "unit_count": 40,
             "source": "dummy", "source_url": None},
        ],
    }



# ------------------------------------------------------------------
# 시연 데이터 (CONTEXT_SOURCE=demo) — 지인 님 「IISD_데모 일정 초안」 오사카·교토 2박 3일
#   시연 장면마다 '오늘'이 다르므로 요청 종류로 장면을 고른다 (11/29 지인 님 동의)
#     trip_planning         → before_trip  : 여행 전날 (아직 여행 일정·오늘 일정 없음)
#     morning_briefing      → day2_morning : 2일 차 아침 (어제 교토에서 많이 걸음)
#     purchase_consultation → day2_evening : 2일 차 저녁 (USJ 종일 → 다리 통증)
#   여행 시작일: .env DEMO_TRIP_START=YYYY-MM-DD, 없으면 실제 오늘 + 1일 (장면 ①의 '오늘' = 실제 오늘)
#   구매·지출·상품은 기존 예시 데이터 (예정 님 데이터는 튜토리얼 후 연결)
# ------------------------------------------------------------------
DEMO_SCENE_BY_REQUEST = {"trip_planning": "before_trip", "morning_briefing": "day2_morning",
                         "purchase_consultation": "day2_evening", "retrospective": "day2_evening"}
# 새 데이터 칸 (12/7 원형 님과 확정):
#   일정마다 transport_mode = 도보 / 대중교통 / 택시 / 기타 (walking_level 옆)
#   context_data.meals_today = [{time, food, place}] — 오늘 먹은 것만
#   biometrics.recent[].steps·distance_km = 그날 전체 걸음 수·이동 거리, biometrics.hourly_steps = 오늘 [{hour, steps}]


def _ev(eid, title, start, end, walking, location="", adjustable=True, transport="도보"):
    return {"id": eid, "title": title, "start_time": start, "end_time": end, "is_fixed": True,
            "is_adjustable": adjustable, "has_attendees": False, "location": location, "walking_level": walking,
            "transport_mode": transport}


def load_samsung_export():
    """삼성 헬스 변환 파일(biometrics_local.json, 지인 님 samsung_health_import.py 결과)을 읽는다.
    파일이 없거나 형식이 다르면 None → 시연 데이터는 기존 값 그대로. 개인 기록이라 GitHub에는 올리지 않는다."""
    path = Path(os.getenv("SAMSUNG_HEALTH_JSON", str(SAMSUNG_HEALTH_FILE)))
    if not path.is_file():
        return None
    try:
        bio = json.loads(path.read_text(encoding="utf-8")).get("biometrics") or {}
    except (OSError, ValueError) as e:
        print(f" -> [시연 데이터] 삼성 헬스 파일을 읽지 못해 기존 값 사용 ({type(e).__name__})")
        return None
    rows = sorted((r for r in bio.get("recent") or [] if isinstance(r, dict) and r.get("date")),
                  key=lambda r: r["date"])
    return {"recent": rows, "steps_today": bio.get("steps_today"),
            "hourly_steps": bio.get("hourly_steps") or []} if rows else None


def _samsung_days_before_trip(samsung: dict, d) -> list:
    """삼성 헬스 실제 기록(평소 생활)을 여행 전 날짜로 옮긴다: 마지막 기록일 → 여행 전날(d(-1)).
    측정 안 된 값은 None 그대로 (지어내지 않음), 피로도는 사용자 입력이라 None."""
    rows = samsung["recent"]
    n = len(rows)
    return [{"date": d(i - n), "sleep_type": "samsung_health", "sleep_score": r.get("sleep_score"),
             "sleep_hours": r.get("sleep_hours"), "fatigue_level": None,
             "steps": r.get("steps"), "distance_km": r.get("distance_km"),
             "original_date": r["date"]} for i, r in enumerate(rows)]


def build_demo_context(scene: str = "day2_morning", trip_start=None) -> dict:
    env_start = os.getenv("DEMO_TRIP_START")
    start = trip_start or (datetime.strptime(env_start, "%Y-%m-%d").date() if env_start
                           else datetime.now().date() + timedelta(days=1))
    d = lambda n: (start + timedelta(days=n)).strftime("%Y-%m-%d")      # d(0)=1일 차, d(1)=2일 차, d(2)=3일 차
    today = d(-1) if scene == "before_trip" else d(1)

    ctx = build_dummy_context()                                         # 지출·상품 형식은 기존 예시 그대로
    ctx["today"] = today
    ctx["trip"] = {
        "trip_id": "trip_osaka_kyoto", "destination": "일본 오사카·교토",
        "start_date": d(0), "end_date": d(2), "accommodation": "오사카 난바역 인근 숙소",
        "budget": 800000, "currency": "KRW",                             # 항공료 제외
        "wishlist": {
            "places": ["후시미 이나리 신사", "기요미즈데라", "유니버설 스튜디오 재팬 해리포터 구역",
                       "슈퍼 닌텐도 월드", "도톤보리"],
            "foods": ["타코야키", "라멘", "말차 디저트", "오코노미야키"],
            "activities": ["교토 관광", "테마파크 놀이기구", "기념품 쇼핑"],
        },
    }
    day1 = [_ev("evt_d1_1", "오사카 숙소 → 교토 이동", "09:00", "10:30", "적음", transport="대중교통"),
            _ev("evt_d1_2", "후시미 이나리 신사 관광", "10:30", "12:00", "많음", "후시미 이나리 신사"),
            _ev("evt_d1_3", "점심 및 휴식", "12:00", "13:00", "적음"),
            _ev("evt_d1_4", "기요미즈데라 및 주변 관광", "13:00", "15:00", "많음", "기요미즈데라"),
            _ev("evt_d1_5", "말차 디저트 카페·휴식", "15:00", "16:30", "적음"),
            _ev("evt_d1_6", "오사카 숙소 이동", "16:30", "18:00", "적음", transport="대중교통"),
            _ev("evt_d1_7", "저녁 식사 및 휴식", "18:00", "20:00", "적음")]
    day2 = [_ev("evt_d2_1", "난바 숙소 → USJ 이동", "08:30", "09:30", "보통", transport="대중교통"),
            _ev("evt_d2_2", "해리포터 구역 관람·어트랙션", "09:30", "12:30", "많음", "유니버설 스튜디오 재팬", False),
            _ev("evt_d2_3", "점심 및 휴식", "12:30", "13:30", "적음", "유니버설 스튜디오 재팬"),
            _ev("evt_d2_4", "슈퍼 닌텐도 월드·어트랙션", "13:30", "17:30", "많음", "유니버설 스튜디오 재팬", False),
            _ev("evt_d2_5", "남은 테마파크 구역 관람", "17:30", "19:00", "많음", "유니버설 스튜디오 재팬"),
            _ev("evt_d2_6", "숙소 복귀 및 휴식", "19:00", "20:00", "보통", transport="대중교통")]
    day3 = [_ev("evt_d3_1", "아침 식사 및 체크아웃 준비", "09:00", "10:00", "적음"),
            _ev("evt_d3_2", "도톤보리 관광·기념품 쇼핑", "10:00", "12:00", "많음", "도톤보리"),
            _ev("evt_d3_3", "점심 및 휴식", "12:00", "13:00", "적음"),
            _ev("evt_d3_4", "신사이바시 쇼핑 거리", "13:00", "15:00", "많음", "신사이바시"),
            _ev("evt_d3_5", "카페 휴식 및 짐 정리", "15:00", "16:00", "적음"),
            _ev("evt_d3_6", "공항 이동·귀국 준비", "16:00", "18:00", "보통", transport="대중교통")]
    short = lambda evs: [{k: e[k] for k in ("id", "title", "start_time", "end_time", "walking_level", "transport_mode")} for e in evs]

    if scene == "before_trip":                      # 여행 일정은 장면 ①에서 만드는 중
        ctx["calendar_events"], ctx["trip_schedule"] = [], []
        recent = [(d(-3), 7.0, 2, 7200), (d(-2), 6.8, 2, 6500), (d(-1), 7.33, 2, 6000)]
        steps, hourly, meals = 6000, None, []
    else:
        ctx["calendar_events"] = day2               # 오늘(2일 차) 일정만
        ctx["trip_schedule"] = [{"date": d(0), "events": short(day1)}, {"date": d(1), "events": short(day2)},
                                {"date": d(2), "events": short(day3)}]
        steps = 1500 if scene == "day2_morning" else 24000
        recent = [(d(-1), 7.33, 2, 6800), (d(0), 5.5, 4, 21500), (d(1), 5.17, 5, steps)]   # 여행 전날 / 1일 차 / 2일 차
        if scene == "day2_morning":                 # 08:00 기준 (합계 = steps_today)
            hourly = [(6, 300), (7, 1200)]
            meals = [{"time": "07:30", "food": "편의점 샌드위치·커피", "place": "숙소 근처 편의점"}]
        else:                                       # USJ 종일 (2일 차 일정 시간대와 맞춤, 합계 24,000보)
            hourly = [(8, 900), (9, 1800), (10, 2600), (11, 2700), (12, 1500), (13, 1400), (14, 2600),
                      (15, 2700), (16, 2600), (17, 2400), (18, 2200), (19, 600)]
            meals = [{"time": "07:30", "food": "편의점 샌드위치·커피", "place": "숙소 근처 편의점"},
                     {"time": "12:40", "food": "버거 세트", "place": "유니버설 스튜디오 재팬"},
                     {"time": "19:30", "food": "라멘", "place": "난바"}]
    rows = [{"date": dt, "sleep_type": "manual", "sleep_score": None, "sleep_hours": h, "fatigue_level": f,
             "steps": st, "distance_km": round(st * 0.00072, 1)}                    # 보폭 약 72cm
            for dt, h, f, st in recent]
    # 삼성 헬스 실제 기록이 있으면 '여행 전' 날짜만 실제 값으로 바꾼다 (12/8 결정).
    #   여행 중 날짜(교토 21,500보·USJ 24,000보)는 시연 이야기 그대로 → 평소 대비 여행 중 걸음 수 비교가 보임
    samsung = load_samsung_export()
    if samsung:
        before = _samsung_days_before_trip(samsung, d)
        rows = before + [r for r in rows if r["date"] >= d(0)]
        if scene == "before_trip":                  # 장면 ①의 '오늘' = 여행 전날 = 삼성 헬스 마지막 기록일
            steps = samsung["steps_today"] if samsung["steps_today"] is not None else steps
            hourly = [(r["hour"], r["steps"]) for r in samsung["hourly_steps"]] or hourly
    ctx["biometrics"] = {"recent": rows, "steps_today": steps}
    if hourly:
        ctx["biometrics"]["hourly_steps"] = [{"hour": h, "steps": n} for h, n in hourly]
    ctx["meals_today"] = meals
    ctx["weather"] = [{"date": d(0), "condition": "맑음", "temp_min_c": 10, "temp_max_c": 17},
                      {"date": d(1), "condition": "흐림", "temp_min_c": 9, "temp_max_c": 15},
                      {"date": d(2), "condition": "맑음", "temp_min_c": 10, "temp_max_c": 16}]
    ctx["tasks"] = []
    ctx["spending"] = dict(ctx["spending"], trip_spent=121600,          # 여행 예산 통화(KRW) 기준 사용액
                           records=[{"item_name": "타코야키", "category": "식품", "price": 800, "currency": "JPY",
                                     "purchase_date": d(0), "data_source": "manual"}]
                           + [{"item_name": n, "category": "식품", "price": pr, "currency": "JPY",
                               "purchase_date": d(1), "data_source": "manual"}
                              for n, pr in ([("편의점 샌드위치·커피", 650)] if scene == "day2_morning" else
                                            [("편의점 샌드위치·커피", 650), ("USJ 버거 세트", 2400), ("난바 라멘", 1100)]
                                            if scene == "day2_evening" else [])])
    # 상담 시각 고정 (구매 에이전트·Critic PA2 심야 판단이 실제 시계 대신 이 값을 읽음 → 몇 시에 녹화해도 결과 동일)
    ctx["now"] = {"before_trip": "21:00", "day2_morning": "08:00", "day2_evening": "20:30"}[scene]
    ctx["demo_scene"] = scene
    return ctx


def _collect(name: str, fn, fallback, errors: list, sources: dict):
    """데이터 소스 하나를 읽고, 실패하면 예시 데이터로 대체 + 경고 기록 (그래프가 멈추지 않게)"""
    try:
        value = fn()
        sources[name] = "live"
        return value
    except Exception as e:  # noqa: BLE001  — 시연 중 소스 하나 실패로 전체가 멈추지 않도록
        sources[name] = "dummy(fallback)"
        errors.append(f"{name}: {type(e).__name__}: {e}"[:200])
        print(f" -> [맥락 수집 경고] {name} 조회 실패 → 예시 데이터로 대체 ({type(e).__name__})")
        return fallback


def context_collector_node(state: AgentState):
    """여행, 캘린더, 수면·피로도, 날씨, 할 일을 수집한다 (지인 님 서비스 함수 사용).
    - CONTEXT_SOURCE=dummy 이면 예시 데이터만 사용 (테스트·오프라인 시연)
    - CONTEXT_SOURCE=demo 이면 시연 데이터 (지인 님 데모 초안, 요청 종류별 장면·기준 날짜) — build_demo_context
    - 소스별로 실패해도 그 항목만 예시 데이터로 대체하고 계속 진행
    - context_data["data_sources"]: 항목별 live / dummy(fallback) — 화면·Critic이 실제 데이터인지 확인용
    - context_data["source_errors"]: 실패 원인 (디버깅용)"""
    print("[맥락 수집] 사용자 데이터 조회 중...")
    context = build_dummy_context()

    source = os.getenv("CONTEXT_SOURCE", "live").lower()
    if source == "demo_bangkok":                     # 시연 녹화용 방콕 장면 (서경 purchase_demo_scenes)
        from purchase_demo_scenes import bangkok_afternoon
        context = bangkok_afternoon()
        context["data_sources"] = {k: "demo" for k in
                                   ("trip", "calendar_events", "trip_schedule", "biometrics", "weather", "tasks", "meals_today")}
        context["source_errors"] = []
        print(f" -> [시연 데이터-방콕] 장면={context.get('demo_scene')}, 오늘={context['today']}")
        return {"context_data": context}

    if source == "demo":                             # 시연 녹화용 (지인 님 데모 초안, 장면별 기준 날짜)
        scene = DEMO_SCENE_BY_REQUEST.get(state.get("request_type"), "day2_morning")
        context = build_demo_context(scene)
        context["data_sources"] = {k: "demo" for k in
                                   ("trip", "calendar_events", "trip_schedule", "biometrics", "weather", "tasks", "meals_today")}
        if any(r.get("sleep_type") == "samsung_health" for r in context["biometrics"]["recent"]):
            context["data_sources"]["biometrics"] = "demo+samsung_health"   # 여행 전 날짜는 삼성 헬스 실제 기록
        context["source_errors"] = []
        print(f" -> [시연 데이터] 장면={scene}, 오늘={context['today']}")
        return {"context_data": context}

    if source == "dummy":
        context["data_sources"] = {k: "dummy" for k in
                                   ("trip", "calendar_events", "trip_schedule", "biometrics", "weather", "tasks")}
        context["source_errors"] = []
        return {"context_data": context}

    errors, sources = [], {}
    _collect("db_init", init_db, None, errors, sources)           # 테이블이 없으면 생성 (여러 번 실행해도 안전)

    # 1. 여행 정보 (SQLite trips) — 진행 중인 여행이 없으면 None이 정상 값
    trip = _collect("trip", get_active_trip, context["trip"], errors, sources)
    context["trip"] = trip
    # 2. 오늘 일정 (Google Calendar) — 오늘만
    context["calendar_events"] = _collect("calendar_events", get_today_calendar_events,
                                          context["calendar_events"], errors, sources)
    # 3. 여행 전체 날짜별 일정 (구매 상담이 남은 일정을 읽는 곳)
    context["trip_schedule"] = (_collect("trip_schedule", lambda: get_trip_schedule(trip),
                                         context["trip_schedule"], errors, sources) if trip else [])
    # 4. 최근 수면·피로도 (SQLite daily_conditions)
    context["biometrics"] = _collect("biometrics", lambda: get_biometrics_context(days=7),
                                     context["biometrics"], errors, sources)
    # 4-1. 로컬 삼성헬스 내보내기 자료를 선택적으로 병합 (없으면 기존 동작 유지)
    if os.getenv("SAMSUNG_HEALTH_JSON") or os.path.isfile(os.path.join(os.path.dirname(__file__), "biometrics_local.json")):
        context["biometrics"] = _collect(
            "samsung_health", lambda: merge_samsung_health_biometrics(context["biometrics"], context["today"]),
            context["biometrics"], errors, sources,
        )
    # 5. 여행지 날씨 (Weather API)
    context["weather"] = (_collect("weather", lambda: get_trip_weather(trip),
                                   context["weather"], errors, sources) if trip else [])
    # 6. 미완료 할 일 (SQLite tasks)
    context["tasks"] = _collect("tasks", get_tasks_context, context["tasks"], errors, sources)

    sources.pop("db_init", None)
    context["data_sources"] = sources
    context["source_errors"] = errors
    return {"context_data": context}


MAX_REWORK = 2  # 플래너 등 역할 에이전트가 다시 도는 최대 횟수 (Critic 검사는 최대 3번)
SEVERITY_RANK = {"low": 0, "medium": 1, "high": 2, "critical": 3}

def decide_critic_verdict(severity: str, rework_count: int) -> tuple[bool, str]:
    """Critic 조건표의 '심각도별 처리' 규칙을 코드로 고정한 함수 (LLM이 아니라 코드가 판정).

    - rework_count: 이번 검사까지 포함한 누적 반려 횟수
    - 반환: (is_valid, critic_verdict)
        high 미만 → (True, "pass")
        high 이상 & 재작업 기회 남음 → (False, "rework")
        재작업 기회 소진 & critical → (False, "keep_original")
        재작업 기회 소진 & high     → (False, "warn")
    """
    if SEVERITY_RANK.get(severity, 0) < SEVERITY_RANK["high"]:
        return True, "pass"
    if rework_count <= MAX_REWORK:
        return False, "rework"
    return False, ("keep_original" if severity == "critical" else "warn")

def critic_node(state: AgentState):
    """Critic (원형): ① 코드 검사(critic_rules.py) + ② LLM 해석 검사 → critic_nodes.run_critic.
    판정(pass/rework/warn/keep_original)은 아래 decide_critic_verdict가 심각도로 정한다.
    CRITIC_MODE=dummy 이면 임시 Critic(첫 검사 high 반려 → 이후 통과) — tests/helpers.py가 경로 테스트에 사용."""
    print("[Critic 검증] 조건표 기준 코드 검사 + LLM 해석 검사 중...")
    prev_count = state.get("rework_count", 0)

    if os.getenv("CRITIC_MODE", "real").lower() != "dummy":
        critic_res = run_critic(state)
        rejected_now = SEVERITY_RANK.get(critic_res["severity"], 0) >= SEVERITY_RANK["high"]
        critic_res["target_agent"] = AGENT_BY_REQUEST.get(state.get("request_type")) if rejected_now else None
    # 임시 Critic (테스트용): 첫 검사는 high로 반려, 이후 통과
    elif prev_count < 1:
        critic_res = {
            "violated_rules": ["A1_마감_누락"],
            "severity": "high",
            "feedback": "일정 마감 기한이 누락되었습니다. 다시 배치하세요.",
            "target_agent": AGENT_BY_REQUEST.get(state.get("request_type")),
        }
    else:
        critic_res = {
            "violated_rules": [],
            "severity": "low",
            "feedback": "논리와 근거가 타당합니다.",
            "target_agent": None,
        }

    # 반려일 때만 카운트 증가 → 판정은 decide_critic_verdict가 일괄 결정
    rejected = SEVERITY_RANK.get(critic_res["severity"], 0) >= SEVERITY_RANK["high"]
    new_count = prev_count + 1 if rejected else prev_count
    is_valid, verdict = decide_critic_verdict(critic_res["severity"], new_count)
    critic_res["is_valid"] = is_valid
    print(f" -> 판정: {verdict} (severity={critic_res['severity']}, 누적 반려={new_count})")

    return {
        "is_valid": is_valid,
        "critic_feedback": critic_res["feedback"],
        "critic_result": critic_res,
        "critic_verdict": verdict,
        "rework_count": new_count,
    }

def needs_approval(state: AgentState) -> bool:
    """[오케스트레이션] 이번 커뮤니케이터 응답 뒤에 사용자 승인이 필요한가?
    승인할 제안이 없는 경우: 일반 대화 / 원래 일정 유지(keep_original) / 거절 후 안내 / 주의 안내만(advice_only)"""
    if state.get("request_type") == "general":
        return False
    if state.get("critic_verdict") == "keep_original":
        return False
    if is_after_rejection(state):
        return False
    if is_empty_trip_plan(state):
        return False
    if (state.get("draft_proposal") or {}).get("advice_only"):
        return False
    return True

def is_empty_trip_plan(state: AgentState) -> bool:
    """여행 정보가 없어 플래너가 일정을 만들지 않은 경우 (days 비어 있음) → 승인할 것이 없음"""
    p = state.get("draft_proposal") or {}
    return state.get("request_type") == "trip_planning" and not p.get("days")

def communicator_node(state: AgentState):
    """커뮤니케이터 = 문구(원형 님) + 승인 필요 여부 기록(리드).
    awaiting_approval은 반드시 이 노드가 기록한다. 라우터가 user_decision을 직접 보면,
    UI가 update_state로 결정을 써넣는 순간 라우터가 다시 계산되어 user_approval 노드가 건너뛰어진다."""
    result = _communicator_message(state)
    result["awaiting_approval"] = needs_approval(state)
    return result

def _communicator_message(state: AgentState):
    """안내 문구 (원형, critic_nodes.build_message). critic_verdict·시나리오별로 결론 → 이유 → 대안.
    - "pass" / "warn"(⚠️ 경고 붙임) / "keep_original"(제안을 내보내지 않음) / general / 거절 후 — 문구는 시나리오별로 다름
    (커뮤니케이터는 draft_proposal을 바꾸지 못하므로, 거절된 계획을 다시 승인받지 않는다)"""
    print(f"[커뮤니케이터] 결론 -> 이유 -> 대안 순서로 메시지 포매팅 중... (verdict={state.get('critic_verdict')})")
    if is_empty_trip_plan(state) and not is_after_rejection(state):
        p = state.get("draft_proposal") or {}
        return {"final_response": p.get("briefing_note") or "등록된 여행 정보가 없어 여행 일정을 만들 수 없어요. "
                                  "먼저 여행지, 여행 기간, 가고 싶은 곳을 입력해 주세요."}
    return {"final_response": build_message(state, after_rejection=is_after_rejection(state))}

def user_approval_node(state: AgentState):
    """interrupt_before로 멈췄다가, UI가 user_decision을 넣고 재개하면 실행되는 노드.
    거절·수정이면 rejected_history에 쌓고(D6), 새 계획을 위해 Critic 카운터를 초기화한다."""
    decision = state.get("user_decision") or {}
    status = decision.get("status", "approved")
    print(f"[사용자 승인] 사용자 결정 수신: {status}")

    if status not in ("rejected", "modify"):
        return {}

    proposal = state.get("draft_proposal") or {}
    entry = {
        "status": status,
        "changes": extract_changes(proposal),
        "feedback": decision.get("feedback", ""),
        "decided_at": decision.get("decided_at") or datetime.now().isoformat(timespec="seconds"),
    }
    # 구매 상담 전용: 거절 이유 태그(화면에서 선택) + 구매하려던 이유·상황 (같은 추천 판단, 다음 상담 참고)
    if decision.get("reason_tags"):
        entry["reject_reason_tags"] = decision["reason_tags"]
    if proposal.get("purchase_context"):
        entry["purchase_context"] = proposal["purchase_context"]
    update = {"rejected_history": [entry]}  # operator.add 리듀서 → 기존 이력 뒤에 추가
    if status == "modify":
        # 사용자 요청으로 새 계획을 짜는 것이므로 재작업 기회를 다시 2회 부여
        # (critic_verdict는 Critic이 재검사하며 덮어쓰므로 초기화하지 않음)
        update.update({"rework_count": 0, "is_valid": False})
        # 수정 요청 문장("3시 일정은 내일로")을 사용자 메시지로 남겨, 플래너가 get_last_user_message로 읽게 함
        if decision.get("feedback"):
            update["messages"] = [HumanMessage(content=decision["feedback"])]
    return update

def extract_changes(proposal: dict):
    """거절·수정 이력(D6·PD2 검사용)에 남길 '같은 추천인지 비교할 핵심'만 추린다.
    - 아침 브리핑(PlannerProposal): changed_items + postponed_tasks (원본 일정 id로 비교)
    - 여행 전체 일정(TripPlanProposal): 날짜별 블록 id·제목·시간
    - 구매 상담(PurchaseProposal): 품목·카테고리·결정·실제 권한 제품(이름·가격·통화·수량)
    - 그 외: changes 칸, 없으면 제안 전체"""
    if "changed_items" in proposal or "postponed_tasks" in proposal:
        return {
            "changed_items": proposal.get("changed_items", []),
            "postponed_tasks": proposal.get("postponed_tasks", []),
        }
    if "days" in proposal:
        return {"days": [
            {"date": day.get("date"),
             "blocks": [{k: b.get(k) for k in ("id", "title", "start_time", "end_time")}
                        for b in day.get("schedule_blocks", [])]}
            for day in proposal.get("days", [])
        ]}
    if "decision" in proposal and "item" in proposal:
        return {k: proposal.get(k) for k in ("decision", "item", "category", "recommended")}
    return proposal.get("changes", proposal)

# ------------------------------------------------------------------
# 승인 후 실제 기록 (action_executor)
#   ① plan_actions: 승인된 제안을 '무엇을 어디에 쓸지' 목록으로 바꾼다 (외부 호출 없음 → 테스트 가능)
#   ② run_action  : 목록 한 건을 실제로 실행한다
#   .env ACTION_WRITE=on 일 때만 실제 기록. 기본(off)은 기록 없이 계획만 action_log에 남긴다 (시연·테스트 안전)
#   TODO(11/30, 지인 님 답장 후): 기록할 계정·캘린더 확정, 같은 여행을 두 번 승인할 때 중복 등록 방지
# ------------------------------------------------------------------
WALKING_LEVELS = ("많음", "보통", "적음")


def _walking(block: dict, day: dict) -> str:
    """add_trip_event는 많음/보통/적음만 받음 → 블록 값, 없으면 날짜 값, 그래도 없으면 '보통'"""
    for v in (block.get("walking_level"), day.get("walking_level")):
        if v in WALKING_LEVELS:
            return v
    return "보통"


def plan_actions(state: AgentState) -> list:
    req = state.get("request_type")
    p = state.get("draft_proposal") or {}
    ctx = state.get("context_data") or {}
    actions = []

    if req == "trip_planning":
        # 여행 전체 일정을 날짜별로 캘린더에 등록 (도보량 포함 → 구매 상담이 캘린더에서 다시 읽음)
        trip_id = p.get("trip_id") or (ctx.get("trip") or {}).get("trip_id") or ""
        for day in p.get("days") or []:
            for b in day.get("schedule_blocks") or []:
                if b.get("task_type") == "break":          # 식사·휴식 블록은 캘린더에 올리지 않음
                    continue
                args = {"trip_id": trip_id, "title": b.get("title", ""),
                        "start": f"{day.get('date')} {b.get('start_time')}",
                        "end": f"{day.get('date')} {b.get('end_time')}",
                        "walking_level": _walking(b, day)}
                for field in ("transport_mode", "transport_distance_km"):
                    if b.get(field) is not None:
                        args[field] = b[field]
                actions.append({"kind": "calendar.add_trip_event", "args": args})

    elif req == "morning_briefing":
        # 오늘 바뀐 일정 중 '캘린더에 원래 있던 일정'만 시간 이동 (할 일·휴식 블록은 캘린더 일정이 아님)
        date = p.get("date") or ctx.get("today")
        calendar_ids = {str(e.get("id")) for e in ctx.get("calendar_events") or []}
        blocks = {str(b.get("id")): b for b in p.get("schedule_blocks") or []}
        for c in p.get("changed_items") or []:
            cid = str(c.get("id"))
            b = blocks.get(cid)
            if cid not in calendar_ids or not b:
                continue
            actions.append({
                "kind": "calendar.move_event",
                "args": {"event_id": cid, "new_start": f"{date} {b.get('start_time')}",
                         "new_end": f"{date} {b.get('end_time')}"},
                "title": c.get("title") or b.get("title"),
            })

    elif req == "purchase_consultation":
        actions.append({"kind": "db.save_purchase_decision", "args": {}})

    elif req == "retrospective":
        actions.append({"kind": "db.save_recall", "args": {}})   # TODO(서경): 회고 저장 함수 생기면 연결

    return actions


def run_action(action: dict, state: AgentState):
    """한 건 실행. 실패하면 예외 → 호출한 쪽에서 기록 (그래프는 멈추지 않음)"""
    kind, a = action["kind"], action["args"]
    if kind == "calendar.add_trip_event":
        from calendar_service import add_trip_event
        return (add_trip_event(**a) or {}).get("id")
    if kind == "calendar.move_event":
        from calendar_service import move_event
        return (move_event(**a) or {}).get("id")
    if kind == "db.save_purchase_decision":
        from purchase_nodes import save_purchase_decision
        return save_purchase_decision(state, "approved")
    raise NotImplementedError(f"{kind} 저장 함수가 아직 없습니다")


def action_executor_node(state: AgentState):
    """승인된 제안을 외부 시스템(Google Calendar, SQLite)에 반영.
    action_log: [{kind, args, status: planned|done|skipped|failed, result|reason}] — 화면 '반영 결과' 표시용"""
    req_type = state.get("request_type")
    write = os.getenv("ACTION_WRITE", "off").lower() == "on"
    ctx = state.get("context_data") or {}
    print(f"[실행 에이전트] 사용자 승인 확인 (요청: {req_type}, 실제 기록: {'on' if write else 'off'})")

    log = []
    for action in plan_actions(state):
        entry = dict(action)
        if not write:
            entry["status"] = "planned"
        elif (action["kind"] == "calendar.move_event"
              and (ctx.get("data_sources") or {}).get("calendar_events") != "live"):
            # 예시 데이터의 일정 id(evt_...)는 실제 캘린더에 없으므로 이동하지 않음
            entry.update(status="skipped", reason="오늘 일정이 예시 데이터라 실제 캘린더 id가 없음")
        else:
            try:
                entry.update(status="done", result=run_action(action, state))
            except Exception as e:  # noqa: BLE001 — 한 건 실패로 시연이 멈추지 않도록
                entry.update(status="failed", reason=f"{type(e).__name__}: {e}"[:200])
        print(f" -> [{entry['status']}] {entry['kind']} {entry.get('title') or entry['args'].get('title', '')}")
        log.append(entry)

    done = sum(e["status"] == "done" for e in log)
    failed = sum(e["status"] == "failed" for e in log)
    if not log:
        msg = "승인을 확인했습니다."
    elif not write:
        msg = f"승인을 확인했습니다. (시연 모드: 실제 기록 없이 {len(log)}건 반영 예정)"
    elif failed:
        msg = f"승인하신 내용 중 {done}건을 반영했고, {failed}건은 반영하지 못했습니다."
    else:
        msg = f"승인하신 내용 {done}건을 캘린더·기록에 반영했습니다."
    return {"final_response": msg, "action_log": log}

# ==========================================
# [2] 조건부 라우팅 함수 (Edge)
# ==========================================
def route_after_supervisor(state: AgentState) -> str:
    """Supervisor가 판별한 request_type에 따라 일반 대화는 바로 커뮤니케이터로, 업무는 맥락 수집으로 분기"""
    req_type = state.get("request_type")
    if req_type == "general":
        return "communicator"
    return "context_collector"

def route_after_context(state: AgentState) -> str:
    """Supervisor가 판별한 request_type에 따라 담당 에이전트로 이동 (AGENT_BY_REQUEST 표 하나로 관리)"""
    return AGENT_BY_REQUEST.get(state.get("request_type"), "communicator")

AGENT_BY_REQUEST = {
    "trip_planning": "planner",          # 여행 전 전체 일정 정리 (플래너 여행 전체 모드)
    "morning_briefing": "planner",
    "purchase_consultation": "purchase_advisor",
    "retrospective": "recall_interview",
}

def route_after_critic(state: AgentState) -> str:
    """판정은 critic_node가 critic_verdict로 이미 내렸으므로, 라우터는 그 값만 보고 길을 고른다.
    - "rework" → 현재 시나리오의 담당 에이전트로 재작업
    - 그 외("pass" / "warn" / "keep_original") → 커뮤니케이터 (문구는 커뮤니케이터가 verdict로 분기)
    시나리오마다 역할 에이전트는 하나뿐이므로, Critic(LLM)이 다른 시나리오의 에이전트를
    target_agent로 잘못 지정해도 따르지 않는다 (예: 구매 상담 반려인데 "planner").
    """
    if state.get("critic_verdict") != "rework":
        return "communicator"

    owner = AGENT_BY_REQUEST.get(state.get("request_type"))
    target_agent = (state.get("critic_result") or {}).get("target_agent")
    if owner and target_agent and target_agent != owner:
        print(f" -> [경고] Critic target_agent={target_agent}가 시나리오 담당({owner})과 달라 {owner}로 보냄")
    return owner or "communicator"

def is_after_rejection(state: AgentState) -> bool:
    return (state.get("user_decision") or {}).get("status") == "rejected"

def route_after_communicator(state: AgentState) -> str:
    """커뮤니케이터가 기록한 awaiting_approval만 보고 분기 (user_decision을 직접 보지 않음)"""
    return "user_approval" if state.get("awaiting_approval") else "end"

def route_after_approval(state: AgentState) -> str:
    """사용자 결정(user_decision)에 따라 분기:
    - 승인(approved): action_executor 노드로 이동하여 캘린더/DB에 반영
    - 수정 요청(modify): 사용자의 수정 피드백을 반영하기 위해 플래너(또는 해당 에이전트)로 복귀
    - 거절(rejected): 커뮤니케이터로 복귀하여 대안 텍스트 제시
    """
    decision = state.get("user_decision") or {}
    status = decision.get("status", "approved")

    if status == "approved":
        return "action_executor"
    elif status == "modify":
        # 수정 요청 시 담당 에이전트가 다시 계획을 짜고 Critic 재검증 (D6 규칙 준수)
        return AGENT_BY_REQUEST.get(state.get("request_type"), "planner")
    elif status == "rejected":
        # 단순 거절 시 커뮤니케이터로 대안 루프
        return "communicator"
    
    return "action_executor"

# ==========================================
# [3] 워크플로우(그래프) 조립 및 컴파일
# ==========================================
workflow = StateGraph(AgentState)

# 노드 등록
workflow.add_node("supervisor", supervisor_node)
workflow.add_node("context_collector", context_collector_node)
workflow.add_node("condition_analyzer", condition_analyzer_node)
workflow.add_node("planner", planner_agent_node)
workflow.add_node("purchase_advisor", purchase_advisor_node)
workflow.add_node("recall_interview", recall_interview_node)
workflow.add_node("critic", critic_node)
workflow.add_node("communicator", communicator_node)
workflow.add_node("user_approval", user_approval_node)
workflow.add_node("action_executor", action_executor_node)

# 엔트리 포인트 및 Supervisor 조건부 라우팅 (일반 대화 general은 context_collector 생략)
workflow.set_entry_point("supervisor")
workflow.add_conditional_edges("supervisor", route_after_supervisor, {
    "context_collector": "context_collector",
    "communicator": "communicator"
})

workflow.add_edge("context_collector", "condition_analyzer")

# 조건부 라우팅
workflow.add_conditional_edges("condition_analyzer", route_after_context, {
    "planner": "planner",
    "purchase_advisor": "purchase_advisor",
    "recall_interview": "recall_interview",
    "communicator": "communicator"
})

workflow.add_edge("planner", "critic")
workflow.add_edge("purchase_advisor", "critic")
workflow.add_edge("recall_interview", "critic")

workflow.add_conditional_edges("critic", route_after_critic, {
    "communicator": "communicator",
    "planner": "planner",
    "purchase_advisor": "purchase_advisor",
    "recall_interview": "recall_interview"
})

# 커뮤니케이터 후: 승인할 제안이 있을 때만 승인 단계로
workflow.add_conditional_edges("communicator", route_after_communicator, {
    "user_approval": "user_approval",
    "end": END
})

# 사용자 승인 후 라우팅: 승인이면 실행 노드로, 수정 요청이면 담당 에이전트로 재작성, 거절이면 커뮤니케이터 대안 루프
workflow.add_conditional_edges("user_approval", route_after_approval, {
    "action_executor": "action_executor",
    "planner": "planner",
    "purchase_advisor": "purchase_advisor",
    "recall_interview": "recall_interview",
    "communicator": "communicator"
})

workflow.add_edge("action_executor", END)

# 체크포인터 및 인터럽트 설정
memory = MemorySaver()
app = workflow.compile(
    checkpointer=memory,
    interrupt_before=["user_approval"]
)

# ==========================================
# [4] 로컬 자가 검증용 실행 블록 (import 시에는 미실행)
# ==========================================
if __name__ == "__main__":
    from langchain_core.messages import HumanMessage
    
    print("=" * 60)
    print("🚀 [오케스트레이션 리드] 로컬 파이프라인 자가 검증 테스트")
    print("=" * 60)
    
    # 1. 테스트 사용자 입력
    test_query = "오늘 너무 피곤한데 하루 일정 좀 조절해줘"
    print(f"\n[1] 사용자 입력 메시지: '{test_query}'")
    
    config = {"configurable": {"thread_id": "test-session-1"}}
    initial_input = {"messages": [HumanMessage(content=test_query)]}
    
    # 2. 첫 번째 실행: user_approval 직전까지 진행 후 인터럽트
    print("\n[2] 그래프 실행 시작 (user_approval 직전 대기까지)...")
    for event in app.stream(initial_input, config):
        for node_name in event.keys():
            print(f" -> 노드 완료: [{node_name}]")
    
    # 현재 중단 상태 확인
    snapshot = app.get_state(config)
    print(f"\n[3] Interrupt 확인 (대기 중인 다음 노드: {snapshot.next})")
    print(f" -> 판별된 request_type: {snapshot.values.get('request_type')}")
    print(f" -> 커뮤니케이터 제안: {snapshot.values.get('final_response')}")
    
    # 3. 사용자 승인 시뮬레이션
    print("\n[4] 사용자 승인(approved) 데이터 주입...")
    # as_node를 주지 않아야 재개 시 user_approval 노드가 실제로 실행되어 거절/수정 이력이 기록됨
    app.update_state(
        config,
        {"user_decision": {"status": "approved", "feedback": ""}}
    )
    
    # 4. 재개 실행 (action_executor 실행 ➔ END)
    print("\n[5] 그래프 재개 (action_executor 반영 ➔ 종료)...")
    for event in app.stream(None, config):
        for node_name in event.keys():
            print(f" -> 노드 완료: [{node_name}]")
        
    final_snapshot = app.get_state(config)
    print(f"\n[6] 최종 실행 결과: {final_snapshot.values.get('final_response')}")
    print("=" * 60)
    print("🎉 축하합니다! 전체 파이프라인 E2E 무결성 검증 완주!")
    print("=" * 60)