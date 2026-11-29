"""여행 비서 에이전트 화면 (검증·소통·화면 · 원형)

실행:  uv run streamlit run streamlit_app.py   → 브라우저에서 http://localhost:8501
- 여행 전 정보 입력(사이드바) → 대화(여행 일정 → 아침 브리핑 → 구매 상담)
- 진행 단계: app.stream()이 노드마다 넘기는 결과를 한 줄씩 표시
- 자세히 보기: Critic 회차별 판정·걸린 조건·재작업 횟수, 데이터 출처
- 승인 / 수정 요청 / 거절: awaiting_approval == True일 때만. update_state에 as_node를 넣지 않는다 (README 규칙)
"""
import os
import uuid
from datetime import date, datetime, timedelta

import streamlit as st
from langchain_core.messages import HumanMessage

import ui_helpers as ui

st.set_page_config(page_title="여행 비서 에이전트", page_icon="🧳", layout="centered")

# 2번 조원 데모 자료(오사카·교토 2박 3일)의 입력 문장
DEMO_MESSAGES = [
    ("① 여행 일정 짜기", "오사카·교토로 2박 3일 여행 일정 짜줘. 첫날은 교토, 둘째 날은 유니버설, 마지막 날은 오사카 관광으로 해줘."),
    ("② 2일 차 아침 브리핑", "오늘 일정 알려줘. 어제 교토에서 많이 걸어서 피곤해."),
    ("③ 2일 차 저녁 구매 상담", "어제 교토에서도 많이 걷고 오늘 유니버설에서도 하루 종일 걸어서 다리가 아파. "
                         "휴족시간을 사려고 하는데 몇 장 정도 사는 게 좋을까? 내일도 많이 걸어야 해?"),
]


@st.cache_resource(show_spinner="에이전트를 불러오는 중…")
def load_graph():
    import graph_core   # 무거운 import는 한 번만 (Gemini 클라이언트, 그래프 컴파일)
    return graph_core.app


def _init_session():
    ss = st.session_state
    ss.setdefault("thread_id", f"ui-{uuid.uuid4().hex[:8]}")   # 대화마다 고정 (README 규칙)
    ss.setdefault("chat", [])        # [{"role", "content", "extras"}]
    ss.setdefault("last_trip", None)


def _cfg():
    return {"configurable": {"thread_id": st.session_state.thread_id}}


# ---------------------------------------------------------------------
# 사이드바: 여행 전 정보 입력 + 시연 설정
# ---------------------------------------------------------------------
def _split(text: str):
    return [x.strip() for x in text.replace("\n", ",").split(",") if x.strip()]


def sidebar():
    with st.sidebar:
        st.header("🧳 여행 전 정보 입력")
        with st.form("trip_form"):
            dest = st.text_input("여행지", "일본 오사카·교토")
            c1, c2 = st.columns(2)
            start = c1.date_input("시작일", date.today() + timedelta(days=1))
            end = c2.date_input("종료일", date.today() + timedelta(days=3))
            hotel = st.text_input("숙소 위치", "난바")
            c3, c4 = st.columns([3, 2])
            budget = c3.number_input("여행 예산", min_value=0, value=800000, step=10000)
            cur = c4.selectbox("통화", ["KRW", "JPY", "USD"])
            places = st.text_area("가고 싶은 곳 (쉼표로 구분)", "후시미 이나리 신사, 유니버설 스튜디오 재팬, 도톤보리")
            foods = st.text_input("먹고 싶은 것", "타코야키, 오코노미야키")
            acts = st.text_input("하고 싶은 것", "기념품 쇼핑")
            if st.form_submit_button("여행 정보 저장", use_container_width=True):
                try:
                    from db_init import init_db
                    from trip_service import create_trip, save_trip
                    init_db()
                    trip = create_trip(dest, start.isoformat(), end.isoformat(), hotel, budget, cur,
                                       _split(places), _split(foods), _split(acts))
                    save_trip(trip)
                    st.session_state.last_trip = trip
                    st.success("저장했어요. 이제 ① 여행 일정 짜기를 보내 보세요.")
                except Exception as e:  # noqa: BLE001
                    st.error(f"저장하지 못했어요: {e}")
        if st.session_state.last_trip:
            t = st.session_state.last_trip
            st.caption(f"저장된 여행: {t['destination']} {t['start_date']}~{t['end_date']}")

        st.divider()
        st.subheader("⚙️ 시연 설정")
        llm_on = st.toggle("Critic Gemini 해석 검사", value=os.getenv("CRITIC_LLM", "on").lower() != "off",
                           help="끄면 코드 검사만 합니다 (더 빠름).")
        os.environ["CRITIC_LLM"] = "on" if llm_on else "off"
        sources = {"시연 데이터 (오사카·교토 데모 초안)": "demo", "실제 데이터 (캘린더·DB·날씨)": "live",
                   "예시 데이터 (테스트용)": "dummy"}
        cur_src = os.getenv("CONTEXT_SOURCE", "live").lower()
        names = list(sources)
        pick = st.radio("맥락 데이터", names, index=list(sources.values()).index(cur_src) if cur_src in sources.values() else 1,
                        help="시연 데이터: 장면(① 여행 전 / ② 2일 차 아침 / ③ 2일 차 저녁)마다 기준 날짜가 자동으로 바뀝니다. "
                             "시연·예시 데이터에서는 사이드바에 입력한 여행 정보가 쓰이지 않습니다.")
        os.environ["CONTEXT_SOURCE"] = sources[pick]
        if st.button("새 대화 시작", use_container_width=True):
            st.session_state.thread_id = f"ui-{uuid.uuid4().hex[:8]}"
            st.session_state.chat = []
            st.rerun()


# ---------------------------------------------------------------------
# 그래프 실행 (진행 단계를 실시간 표시)
# ---------------------------------------------------------------------
def run_graph(inp, title: str):
    graph = load_graph()
    steps, rounds = [], []
    try:
        with st.status(title, expanded=True) as status:
            for event in graph.stream(inp, _cfg(), stream_mode="updates"):
                for node, update in event.items():
                    if node == "__interrupt__":
                        continue
                    update = update if isinstance(update, dict) else {}
                    label = ui.step_label(node, update)
                    steps.append(label)
                    status.write(f"✓ {label}")
                    if node == "critic":
                        rounds.append(ui.critic_round(update, len(rounds) + 1))
            status.update(label="완료", state="complete", expanded=False)
    except Exception as e:  # noqa: BLE001 — 시연 중 오류가 나도 화면은 유지
        st.session_state.chat.append({"role": "assistant", "content": f"⚠️ 처리 중 오류가 났어요: {type(e).__name__}: {e}",
                                      "extras": {"steps": steps, "rounds": rounds}})
        return
    values = graph.get_state(_cfg()).values
    extras = {"steps": steps, "rounds": rounds, "rework_count": values.get("rework_count", 0)}
    if rounds:   # 새 제안이 나온 실행에서만 표를 붙임 (승인 후 반영 메시지에는 붙이지 않음)
        extras.update(ui.result_tables(values))
    st.session_state.chat.append({"role": "assistant", "content": values.get("final_response") or "(응답 없음)",
                                  "extras": extras})


def send(text: str):
    st.session_state.chat.append({"role": "user", "content": text, "extras": {}})
    with st.chat_message("user"):
        st.markdown(text)
    with st.chat_message("assistant"):
        run_graph({"messages": [HumanMessage(content=text)]}, "에이전트가 작업 중이에요…")
    st.rerun()


def decide(decision: dict, label: str):
    decision.setdefault("decided_at", datetime.now().isoformat(timespec="seconds"))
    st.session_state.chat.append({"role": "user", "content": label, "extras": {}})
    load_graph().update_state(_cfg(), {"user_decision": decision})   # as_node 없이
    with st.chat_message("assistant"):
        run_graph(None, "결정을 반영하는 중이에요…")
    st.rerun()


# ---------------------------------------------------------------------
# 화면 그리기
# ---------------------------------------------------------------------
def render_extras(ex: dict):
    if ex.get("briefing_note"):
        st.info(ex["briefing_note"], icon="🌤️")
    if ex.get("table"):
        st.markdown(f"**{ex.get('table_title') or '결과'}**")
        st.dataframe(ex["table"], hide_index=True, use_container_width=True)
    if ex.get("steps") or ex.get("rounds"):
        with st.expander("자세히 보기 — 에이전트 진행 과정과 검토 결과"):
            if ex.get("steps"):
                st.markdown("**진행 단계**")
                st.markdown("\n".join(f"{i}. {s}" for i, s in enumerate(ex["steps"], 1)))
            for r in ex.get("rounds") or []:
                st.markdown(f"**검토 {r['round']}회차 — {r['verdict_label']}** · 심각도 {r['severity']} · "
                            f"누적 반려 {r['rework_count']}회 · Gemini 검사: {r['llm_check']}")
                if r["details"]:
                    st.dataframe(r["details"], hide_index=True, use_container_width=True)
                else:
                    st.caption("걸린 조건 없음")
            sources = ex.get("data_sources") or {}
            dummies = [k for k, v in sources.items() if v != "live"]
            if sources:
                st.caption("데이터 출처: " + ("모두 실제 데이터" if not dummies else f"예시 데이터 사용 → {', '.join(dummies)}"))


def approval_panel():
    snap = load_graph().get_state(_cfg())
    if snap.next != ("user_approval",) or not snap.values.get("awaiting_approval"):
        return
    req = snap.values.get("request_type")
    st.markdown("---")
    st.markdown("**이 제안을 어떻게 할까요?**")
    if st.button("✅ 승인", use_container_width=True, type="primary"):
        decide({"status": "approved", "feedback": ""}, "승인")
    with st.expander("✏️ 수정 요청"):
        fb = st.text_input("무엇을 바꿀까요?", key="modify_text", placeholder="예: 저녁 일정은 7시 이후로 해줘")
        if st.button("수정 요청 보내기", disabled=not fb.strip()):
            decide({"status": "modify", "feedback": fb.strip()}, f"수정 요청: {fb.strip()}")
    with st.expander("❌ 거절"):
        tags = st.multiselect("거절 이유", ui.REASON_TAGS, key="reason_tags") if req == "purchase_consultation" else []
        why = st.text_input("한마디 (선택)", key="reject_text")
        if st.button("거절하기"):
            d = {"status": "rejected", "feedback": why.strip()}
            if tags:
                d["reason_tags"] = tags        # 리드 확정 형식: user_decision["reason_tags"]
            decide(d, "거절" + (f" ({', '.join(tags)})" if tags else ""))


def main():
    _init_session()
    sidebar()
    st.title("🧳 여행 비서 에이전트")
    st.caption("여행 일정 정리 → 아침 브리핑 → 구매 상담. 모든 제안은 Critic 검토를 거쳐 승인 후에 반영돼요.")

    for entry in st.session_state.chat:
        with st.chat_message(entry["role"]):
            st.markdown(entry["content"].replace("\n", "  \n"))
            if entry["role"] == "assistant":
                render_extras(entry.get("extras") or {})

    approval_panel()

    st.markdown("**시연 문장**")
    cols = st.columns(len(DEMO_MESSAGES))
    clicked = None
    for col, (label, text) in zip(cols, DEMO_MESSAGES):
        if col.button(label, use_container_width=True, help=text):
            clicked = text
    typed = st.chat_input("메시지를 입력하세요")
    if clicked or typed:
        send(clicked or typed)


main()
