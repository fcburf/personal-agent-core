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
from dotenv import load_dotenv
from pathlib import Path

load_dotenv(Path(__file__).resolve().parent / ".env")

st.set_page_config(page_title="여행 비서 에이전트", page_icon="🧳", layout="centered")

# 2번 조원 데모 자료(오사카·교토 2박 3일)의 입력 문장
DEMO_MESSAGES = [
    ("① 여행 일정 짜기", "오사카·교토로 2박 3일 여행 일정 짜줘. 첫날은 교토, 둘째 날은 유니버설, 마지막 날은 오사카 관광으로 해줘."),
    ("② 2일 차 아침 브리핑", "오늘 일정 알려줘. 어제 교토에서 많이 걸어서 피곤해."),
    ("③ 2일 차 저녁 구매 상담", "어제 교토에서도 많이 걷고 오늘 유니버설에서도 하루 종일 걸어서 다리가 아파. "
                         "휴족시간을 사려고 하는데 몇 장 정도 사는 게 좋을까? 내일도 많이 걸어야 해?"),
    ("④ 2일 차 저녁 회고", "오늘 하루 회고하자. 유니버설에서 하루 종일 걸어서 지쳤어."),
]

# 서경 purchase_demo_scenes.py의 방콕 시연 문장 (사이드바에서 '시연 데이터 (방콕 오후 데모)' 선택 시 표시)
BANGKOK_DEMO_MESSAGES = [
    ("⑤ 방콕 선크림 구매", "방콕에서 너무 더운데 오후에도 야외 일정이 있어. 선크림 살까?"),
    ("⑥ 방콕 음식·주의 안내", "점심에 두리안 먹었는데 저녁에 맥주 마셔도 돼?"),
]


@st.cache_resource(show_spinner="에이전트를 불러오는 중…")
def load_graph():
    from purchase_filter_bridge import install_purchase_filter
    install_purchase_filter()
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
            cur = c4.selectbox("통화", ["KRW", "JPY", "THB", "USD"])
            places = st.text_area("가고 싶은 곳 (쉼표로 구분)", "후시미 이나리 신사, 유니버설 스튜디오 재팬, 도톤보리")
            foods = st.text_input("먹고 싶은 것", "타코야키, 오코노미야키")
            acts = st.text_input("하고 싶은 것", "기념품 쇼핑")
            if st.form_submit_button("여행 정보 저장", width="stretch"):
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
        sources = {"시연 데이터 (오사카·교토 데모 초안)": "demo", "시연 데이터 (방콕 오후 데모)": "demo_bangkok",
                   "실제 데이터 (캘린더·DB·날씨)": "live", "예시 데이터 (테스트용)": "dummy"}
        cur_src = os.getenv("CONTEXT_SOURCE", "live").lower()
        names = list(sources)
        pick = st.radio("맥락 데이터", names, index=list(sources.values()).index(cur_src) if cur_src in sources.values() else 2,
                        help="시연 데이터(오사카): 장면(①~④)마다 기준 날짜가 자동으로 바뀝니다. "
                             "시연 데이터(방콕): 방콕 1일 차 오후(더위·두리안·THB 상품)로 전환됩니다.")
        os.environ["CONTEXT_SOURCE"] = sources[pick]
        is_demo_src = sources[pick] in ("demo", "demo_bangkok")
        purchase_enabled = st.toggle("사진·상세 구매 데이터 사용", value=os.getenv("OSAKA_PURCHASE_V3", "on").lower() == "on",
                                     disabled=not is_demo_src,
                                     help="오사카 예시의 상품 확장을 제어합니다. 일본 15개·방콕 4개는 저장된 여행지에 따라 선택됩니다.")
        os.environ["OSAKA_PURCHASE_V3"] = "on" if purchase_enabled and is_demo_src else "off"
        fx_mode = st.selectbox("구매 비교 환율", ["demo", "live"],
                               index=1 if os.getenv("OSAKA_FX_MODE") == "live" else 0,
                               format_func=lambda x: "시연용 가상 환율" if x == "demo" else "최신 제공 환율 조회",
                               disabled=not purchase_enabled or not is_demo_src)
        os.environ["OSAKA_FX_MODE"] = fx_mode
        # 시연 문장 버튼: 기본은 숨김(실제 서비스 화면), 녹화·리허설 때만 켜기. .env SHOW_DEMO_BUTTONS=on 이면 처음부터 켜짐
        st.toggle("시연 문장 버튼 보이기", key="show_demo_buttons",
                  value=os.getenv("SHOW_DEMO_BUTTONS", "off").lower() == "on",
                  help="녹화·리허설용 단축 버튼(①~④)을 채팅창 위에 보여 줍니다. 꺼도 채팅창에 직접 입력하면 똑같이 동작해요.")
        if st.button("새 대화 시작", width="stretch"):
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
    if rounds and values.get("request_type") == "purchase_consultation":
        from purchase_view import purchase_view_data
        extras["purchase_view"] = purchase_view_data(values)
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
COLORS = {"충분": "#5B8DEF", "수면 부족": "#E8684A", "오늘 실제": "#E8684A", "일정 기반 예상": "#9DB4E0",
          "실제": "#E8684A", "오늘": "#E8684A", "오늘(지금까지)": "#E8684A", "지난 기록": "#9DB4E0"}


def _bar(rows, x, y, color=None, rule=None, height=200):
    import altair as alt
    import pandas as pd
    base = alt.Chart(pd.DataFrame(rows))
    enc = {"x": alt.X(f"{x}:N", sort=None, title=None, axis=alt.Axis(labelAngle=0)),
           "y": alt.Y(f"{y}:Q", title=y), "tooltip": list(rows[0].keys())}
    if color:
        keys = sorted({r[color] for r in rows})
        enc["color"] = alt.Color(f"{color}:N", title=None, legend=alt.Legend(orient="top"),
                                 scale=alt.Scale(domain=keys, range=[COLORS.get(k, "#9DB4E0") for k in keys]))
    chart = base.mark_bar(cornerRadiusTopLeft=3, cornerRadiusTopRight=3).encode(**enc).properties(height=height)
    if rule is not None:
        line = alt.Chart(pd.DataFrame([{"v": rule}])).mark_rule(strokeDash=[4, 4], color="#888").encode(y="v:Q")
        chart = chart + line
    return chart


def _activity_chart(rows):
    """최근 걸음 수(삼성 헬스 실제) 막대 + 막대 위에 이동 거리(km) 글자 — 발표 화면에서 마우스 없이 읽히게"""
    import altair as alt
    import pandas as pd
    df = pd.DataFrame(rows)
    keys = sorted(set(df["구분"])) if "구분" in df.columns else []
    enc = {"x": alt.X("날짜:N", sort=None, title=None, axis=alt.Axis(labelAngle=0)),
           "y": alt.Y("걸음 수:Q", title="걸음 수"), "tooltip": list(rows[0].keys())}
    if keys:   # 오늘 = 주황, 지난 기록 = 하늘색 (삼성 헬스 7일 + 여행 중)
        enc["color"] = alt.Color("구분:N", title=None, legend=alt.Legend(orient="top"),
                                 scale=alt.Scale(domain=keys, range=[COLORS.get(k, "#9DB4E0") for k in keys]))
    bar = {"size": 36} if len(rows) <= 4 else {}     # 날짜가 많으면(삼성 헬스 7일 + 여행) 자동 폭
    chart = alt.Chart(df).encode(**enc).mark_bar(cornerRadiusTopLeft=3, cornerRadiusTopRight=3,
                                                 **bar).properties(height=180)
    if "이동 거리(km)" in df.columns:
        df["거리 표시"] = df["이동 거리(km)"].map(lambda v: f"{v}km" if pd.notna(v) else "")
        chart = chart + alt.Chart(df).mark_text(dy=-8, fontSize=12, color="#444").encode(
            x=alt.X("날짜:N", sort=None), y="걸음 수:Q", text="거리 표시:N")
    return chart


def render_card(card: dict):
    """컨디션 카드: 얼굴 캐릭터 + 요약 + 근거(아이콘) + 오늘 날씨 아이콘 (12/5 꾸미기 시안)"""
    if not card:
        return
    face = ui.face_svg(card["mood"]) if card.get("mood") else ""
    bg = ui.MOOD_BG.get(card.get("mood"), "#F5F6F8")
    lines = "".join(f"<div style='margin-top:4px'>{ln}</div>" for ln in card.get("lines") or [])
    w = card.get("weather")
    weather = ""
    if w:
        weather = (f"<div style='text-align:center;min-width:84px'>{ui.weather_svg(w.get('condition'))}"
                   f"<div style='font-size:13px;color:#555'>{w.get('condition')}<br>"
                   f"{w.get('temp_min_c')}~{w.get('temp_max_c')}℃</div></div>")
    st.markdown(
        f"<div style='display:flex;flex-wrap:wrap;align-items:center;gap:16px;padding:14px 16px;"
        f"border-radius:14px;background:{bg};margin:6px 0 10px;color:#2B2B2B'>"
        f"<div>{face}</div>"
        f"<div style='flex:1;min-width:200px;font-size:14px;line-height:1.45'>"
        f"<div style='font-size:18px;font-weight:700'>{card['title']}</div>"
        f"<div style='color:#555;margin-bottom:4px'>{card.get('subtitle', '')}</div>{lines}</div>"
        f"{weather}</div>", unsafe_allow_html=True)
    t = card.get("tomorrow")
    if t:   # 저녁 회고: 오늘을 내일 일정에 반영 (12/6 회의)
        icon = ui.weather_svg(t["weather"], 40) if t.get("weather") else ""
        st.markdown(
            f"<div style='display:flex;align-items:center;gap:12px;padding:10px 14px;border-radius:12px;"
            f"background:#F4F7FB;margin:-2px 0 10px;color:#2B2B2B;font-size:14px'>{icon}"
            f"<div><b>내일 미리보기</b> · {t['weather']} · 👣 예상 {t['steps']:,}보 "
            f"({abs(t['gap']):,}보 {'적음' if t['gap'] < 0 else '많음'})"
            + (f" · {t['transport']}" if t.get("transport") else "") + "<br>"
            f"<span style='color:#555'>{t['tip']}</span></div></div>", unsafe_allow_html=True)


def render_cautions(items: list, advice_only: bool = False):
    """구매 상담 주의 안내 — 안내 문장은 크게, 근거(데이터)는 작게 (12/11: caution_details의 text·basis)"""
    if not items:
        return
    import html
    rows = []
    for it in items:
        it = it if isinstance(it, dict) else {"text": str(it), "basis": ""}
        basis = (f"<div style='font-size:12px;color:#8A6D1F;margin-top:2px'>근거: {html.escape(it['basis'])}</div>"
                 if it.get("basis") else "")
        rows.append(f"<li style='margin:6px 0'>{html.escape(it['text'])}{basis}</li>")
    title = "알아 두면 좋은 점" if advice_only else "주의 안내"
    st.markdown(
        f"<div style='padding:12px 16px;border-radius:12px;background:#FFF6DD;border:1px solid #F3D98B;"
        f"margin:6px 0 10px;color:#3D3216'><div style='font-weight:700'>⚠️ {title}</div>"
        f"<ul style='margin:4px 0 0 0;padding-left:20px'>{''.join(rows)}</ul></div>", unsafe_allow_html=True)


def render_weather_strip(rows: list):
    """여행 일정: 날짜별 날씨 아이콘 + 예상 걸음 수"""
    if not rows:
        return
    cells = "".join(
        f"<div style='flex:1;min-width:96px;text-align:center;padding:8px;border-radius:12px;background:#F4F7FB'>"
        f"{ui.weather_svg(r['날씨'], 48)}<div style='font-weight:600;font-size:14px'>{r['날짜']}</div>"
        f"<div style='font-size:12px;color:#555'>{r['날씨']} · 👣 {r['예상 걸음 수']:,}보</div></div>" for r in rows)
    st.markdown(f"<div style='display:flex;flex-wrap:wrap;gap:8px;margin:6px 0 10px;color:#2B2B2B'>{cells}</div>",
                unsafe_allow_html=True)


def render_evidence(ev: dict, show_metrics: bool = True):
    """답변 바로 아래 '판단 근거' — 자세히 보기를 열지 않아도 컨디션·날씨·도보량 근거가 보이게 (12/1 피드백)"""
    if not ev or not (ev.get("metrics") or ev.get("charts")):
        return
    st.markdown("**📊 판단 근거**")
    if show_metrics and ev.get("metrics"):
        cols = st.columns(len(ev["metrics"]))
        for col, (label, value, delta) in zip(cols, ev["metrics"]):
            col.metric(label, value, delta, delta_color="off" if delta else "normal")
    charts = ev.get("charts") or []
    cols = []                                   # 두 개씩 한 줄 (홀수면 마지막은 한 줄 전체)
    for i in range(0, len(charts), 2):
        cols += list(st.columns(2)) if i + 1 < len(charts) else [st.container()]
    for col, c in zip(cols, charts):
        with col:
            st.caption(c["title"])
            rows = c["rows"]
            if c["type"] == "sleep":
                st.altair_chart(_bar(rows, "날짜", "수면(시간)", "상태", rule=6), width="stretch")
            elif c["type"] == "energy":
                st.altair_chart(_bar(rows, "시간대", "컨디션 점수"), width="stretch")
            elif c["type"] == "days":
                st.altair_chart(_bar(rows, "날짜", "걸음 수", "구분"), width="stretch")
            elif c["type"] == "hourly":
                st.altair_chart(_bar(rows, "시각", "걸음 수", "구분", height=180), width="stretch")
            elif c["type"] == "activity":
                st.altair_chart(_activity_chart(rows), width="stretch")
            elif c["type"] == "trip":
                st.altair_chart(_bar(rows, "날짜", "예상 걸음 수", "도보"), width="stretch")
    notes = []
    if any(c["type"] == "sleep" for c in charts):
        notes.append("점선은 수면 부족 기준(6시간)이에요.")
    if any(r.get("구분") == "일정 기반 예상" for c in charts for r in c["rows"]) or any(c["type"] == "trip" for c in charts):
        notes.append("예상 걸음 수는 일정의 도보량(많음·보통·적음)과 시간으로 계산한 값이에요.")
    if any(c["type"] == "activity" and "이동 거리(km)" in c["rows"][0] for c in charts):
        notes.append("막대 위 숫자는 그날 이동 거리예요.")
    if notes:
        st.caption(" ".join(notes))


def render_extras(ex: dict, key="purchase"):
    if ex.get("briefing_note"):
        st.info(ex["briefing_note"], icon="🌤️")
    render_card(ex.get("card"))
    render_cautions(ex.get("cautions"), ex.get("advice_only"))
    render_weather_strip(ex.get("weather_strip"))
    render_evidence(ex.get("evidence"), show_metrics=not ex.get("card"))
    if ex.get("table"):
        st.markdown(f"**{ex.get('table_title') or '결과'}**")
        st.dataframe(ex["table"], hide_index=True, width="stretch")
    if ex.get("purchase_view"):
        from purchase_streamlit import render_purchase_panel
        render_purchase_panel(ex["purchase_view"], key)
    if ex.get("steps") or ex.get("rounds"):
        with st.expander("자세히 보기 — 에이전트 진행 과정과 검토 결과"):
            if ex.get("steps"):
                st.markdown("**진행 단계**")
                st.markdown("\n".join(f"{i}. {s}" for i, s in enumerate(ex["steps"], 1)))
            for r in ex.get("rounds") or []:
                st.markdown(f"**검토 {r['round']}회차 — {r['verdict_label']}** · 심각도 {r['severity']} · "
                            f"누적 반려 {r['rework_count']}회 · Gemini 검사: {r['llm_check']}")
                if r["details"]:
                    st.dataframe(r["details"], hide_index=True, width="stretch")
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
    if st.button("✅ 승인", width="stretch", type="primary"):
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
    st.caption("여행 일정 정리 → 아침 브리핑 → 구매 상담 → 저녁 회고. 모든 제안은 Critic 검토를 거쳐 승인 후에 반영돼요.")

    for entry_index, entry in enumerate(st.session_state.chat):
        with st.chat_message(entry["role"]):
            from purchase_result_layout import render_chat_content
            render_chat_content(entry)
            if entry["role"] == "assistant":
                render_extras(entry.get("extras") or {}, key=f"purchase_{st.session_state.thread_id}_{entry_index}")

    approval_panel()

    clicked = None
    if st.session_state.get("show_demo_buttons"):
        st.markdown("**시연 문장**")
        buttons = BANGKOK_DEMO_MESSAGES if os.getenv("CONTEXT_SOURCE", "").lower() == "demo_bangkok" else DEMO_MESSAGES
        cols = st.columns(len(buttons))
        for col, (label, text) in zip(cols, buttons):
            if col.button(label, width="stretch", help=text):
                clicked = text
    typed = st.chat_input("메시지를 입력하세요")
    if clicked or typed:
        send(clicked or typed)


main()
