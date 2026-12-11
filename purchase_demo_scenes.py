"""구매 상담 확장 시연 장면 데이터 (구매 에이전트 · 서경) — 12/9

오사카 2일 차 저녁(리드 build_demo_context "day2_evening")과 같은 형식의 '다른 여행지' 장면.
여행지·통화·상품이 달라도 같은 구매 에이전트가 판단한다는 것을 보여 주는 용도다.
  - 상품 3개는 예정 님 bangkok_products.json과 같은 id·이름·가격(THB)이다. 예정 님 데이터가 합쳐지면
    ctx["products"]만 그 파일 내용으로 바꾸면 된다.
  - 날짜는 today 인자로 바꿀 수 있다 (기본: 실제 오늘 = 여행 1일 차).
시연 문장은 DEMO_SENTENCES 참고.
"""
from datetime import date, timedelta

DEMO_SENTENCES = {
    # 장면 ① 음식 주의 (구매 요청 아님 → 상품 추천 없이 주의 안내만)
    "bangkok_food": "점심에 두리안 먹었는데 저녁에 맥주 마셔도 돼?",
    # 장면 ② 다른 여행지 구매 (THB 가격 → 원화 예산 비교, 더위·내일 비 주의 안내가 함께 나옴)
    "bangkok_heat": "방콕에서 너무 더운데 오후에도 야외 일정이 있어. 선크림 살까?",
    # 장면 ③ 저녁 회고 (오사카 2일 차 저녁 시연 데이터 그대로)
    "osaka_review": "오늘 하루 회고하자",
}


def bangkok_afternoon(today=None, **over):
    """방콕 1일 차 오후: 더운 야외 관광, 점심에 두리안, 내일은 아유타야 장거리 투어·소나기 예보."""
    t0 = date.fromisoformat(str(today)) if today else date.today()
    d = lambda n: (t0 + timedelta(days=n)).isoformat()
    ctx = {
        "today": d(0), "now": "14:00", "demo_scene": "bangkok_day1_afternoon",
        "active_hours": "08:00-23:00",
        "trip": {"trip_id": "trip_bangkok", "destination": "태국 방콕", "start_date": d(0),
                 "end_date": d(2), "accommodation": "방콕 시암 인근 숙소", "budget": 500000, "currency": "KRW",
                 "wishlist": {"places": ["왓 포", "짜뚜짝 시장", "아유타야"], "foods": ["두리안", "팟타이"],
                              "activities": ["사원 관광", "시장 구경"]}},
        "calendar_events": [
            {"id": "b1", "title": "왓 포 사원 관광", "start_time": "09:30", "end_time": "12:00", "is_fixed": True,
             "is_adjustable": True, "has_attendees": False, "location": "왓 포", "walking_level": "많음",
             "transport_mode": "도보"},
            {"id": "b2", "title": "짜뚜짝 시장", "start_time": "15:00", "end_time": "18:00", "is_fixed": True,
             "is_adjustable": True, "has_attendees": False, "location": "짜뚜짝 시장", "walking_level": "많음",
             "transport_mode": "대중교통"}],
        "tasks": [],
        "trip_schedule": [
            {"date": d(0), "events": [
                {"id": "b1", "title": "왓 포 사원 관광", "start_time": "09:30", "end_time": "12:00",
                 "walking_level": "많음", "transport_mode": "도보"},
                {"id": "b2", "title": "짜뚜짝 시장", "start_time": "15:00", "end_time": "18:00",
                 "walking_level": "많음", "transport_mode": "대중교통"}]},
            {"date": d(1), "events": [
                # 160km는 의도한 값: 방콕↔아유타야 왕복(편도 약 80km) 기준. '장거리 이동' 주의 안내가 나오게 하는 장면용
                {"id": "b3", "title": "아유타야 당일 투어 (왕복)", "start_time": "08:00", "end_time": "17:00",
                 "walking_level": "많음", "transport_mode": "대중교통", "transport_distance_km": 160}]},
            {"date": d(2), "events": [
                {"id": "b4", "title": "쇼핑몰·공항 이동", "start_time": "10:00", "end_time": "15:00",
                 "walking_level": "보통", "transport_mode": "택시"}]},
        ],
        "biometrics": {"recent": [{"date": d(0), "sleep_type": "manual", "sleep_score": None, "sleep_hours": 7.0,
                                   "fatigue_level": 3, "steps": 9000, "distance_km": 6.5}], "steps_today": 9000},
        "meals_today": [{"time": "12:30", "food": "두리안", "place": "짜뚜짝 시장"},
                        {"time": "12:50", "food": "팟타이"}],
        "weather": [{"date": d(0), "condition": "맑음", "temp_min_c": 26, "temp_max_c": 34},
                    {"date": d(1), "condition": "소나기", "temp_min_c": 25, "temp_max_c": 32}],
        "spending": {"records": [], "weekly_total": 0, "monthly_total": 0, "monthly_budget": None,
                     "trip_spent": 60000, "by_category": {}, "data_quality": "ok"},
        "products": [
            {"id": "BKK_LOCAL_HEAT_01", "name": "Snake Brand Prickly Heat 쿨링 미스트 Classic 30ml", "price": 89,
             "currency": "THB", "unit_count": 1, "unit": "개", "category": "건강·위생", "source": "demo",
             "source_url": "https://www.watsons.co.th/en/snake-prickly-heat-cooling-mist-classic-30-ml./p/BP_288357"},
            {"id": "BKK_LOCAL_HEAT_03", "name": "SRICHAND Sunlution 선크림 SPF50+ PA++++ 40ml", "price": 149,
             "currency": "THB", "unit_count": 1, "unit": "개", "category": "뷰티", "source": "demo",
             "source_url": "https://www.watsons.co.th/en/srichand-srichand-sunlution-skin-whitening-sunscreen-spf50-pa-40ml./p/BP_303323"},
            {"id": "BKK_LOCAL_HEAT_05", "name": "Namthip 생수 550ml", "price": 7, "currency": "THB",
             "unit_count": 1, "unit": "병", "category": "식품", "source": "demo",
             "source_url": "https://www.bigc.co.th/en/product/namthip-drinkingwater-550-ml-8851959139714.2859"}],
    }
    ctx.update(over)
    return ctx
