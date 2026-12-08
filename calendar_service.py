
from pathlib import Path
import math
from datetime import datetime, date, timedelta, timezone
from zoneinfo import ZoneInfo

from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import InstalledAppFlow
from googleapiclient.discovery import build

BASE_DIR = Path(__file__).resolve().parent
CREDENTIALS_FILE = BASE_DIR / "credentials.json"
TOKEN_FILE = BASE_DIR / "token.json"

KST = ZoneInfo("Asia/Seoul")

# 일정 읽기와 수정 권한
SCOPES = ["https://www.googleapis.com/auth/calendar.events"]


def get_calendar_service():
    """Google Calendar에 인증하고 연결한다."""
    creds = None

    if TOKEN_FILE.exists():
        try:
            creds = Credentials.from_authorized_user_file(
                str(TOKEN_FILE), SCOPES
            )
            # 기존 읽기 전용 토큰은 다시 인증
            if not creds.has_scopes(SCOPES):
                creds = None
        except (ValueError, KeyError):
            creds = None

    if not creds or not creds.valid:
        if creds and creds.expired and creds.refresh_token:
            try:
                creds.refresh(Request())
            except Exception:
                creds = None

        if not creds or not creds.valid:
            flow = InstalledAppFlow.from_client_secrets_file(
                str(CREDENTIALS_FILE), SCOPES
            )
            creds = flow.run_local_server(port=0)

        TOKEN_FILE.write_text(
            creds.to_json(), encoding="utf-8"
        )

    return build("calendar", "v3", credentials=creds)


def parse_local_datetime(value):
    """YYYY-MM-DD HH:MM 문자열을 한국 시간으로 변환."""
    dt = datetime.strptime(value, "%Y-%m-%d %H:%M")
    return dt.replace(tzinfo=KST)


def get_events(days=30):
    """앞으로 지정된 일수만큼 캘린더 일정 조회."""
    service = get_calendar_service()

    now = datetime.now(timezone.utc)
    end = now + timedelta(days=days)

    events = []
    page_token = None

    while True:
        response = service.events().list(
            calendarId="primary",
            timeMin=now.isoformat(),
            timeMax=end.isoformat(),
            singleEvents=True,
            orderBy="startTime",
            maxResults=250,
            pageToken=page_token,
        ).execute()

        for event in response.get("items", []):
            start = event["start"]

            if "dateTime" in start:
                dt = datetime.fromisoformat(
                    start["dateTime"].replace("Z", "+00:00")
                )
                start_text = dt.astimezone(KST).strftime(
                    "%Y-%m-%d %H:%M"
                )
                all_day = False
            else:
                start_text = start["date"]
                all_day = True

            events.append({
                "id": event["id"],
                "title": event.get("summary", "제목 없음"),
                "start": start_text,
                "all_day": all_day,
                "status": event.get("status", "confirmed"),
            })

        page_token = response.get("nextPageToken")
        if not page_token:
            break

    return events


def add_event(title, start, end):
    """시작·종료 시간을 지정해 새 일정 생성."""
    start_dt = parse_local_datetime(start)
    end_dt = parse_local_datetime(end)

    if end_dt <= start_dt:
        raise ValueError("종료 시간은 시작 시간보다 늦어야 합니다.")

    service = get_calendar_service()

    event_body = {
        "summary": title,
        "start": {
            "dateTime": start_dt.isoformat(),
            "timeZone": "Asia/Seoul",
        },
        "end": {
            "dateTime": end_dt.isoformat(),
            "timeZone": "Asia/Seoul",
        },
    }

    return service.events().insert(
        calendarId="primary",
        body=event_body,
    ).execute()


def move_event(event_id, new_start, new_end):
    """기존 일정의 시작·종료 시간을 변경."""
    start_dt = parse_local_datetime(new_start)
    end_dt = parse_local_datetime(new_end)

    if end_dt <= start_dt:
        raise ValueError("종료 시간은 시작 시간보다 늦어야 합니다.")

    service = get_calendar_service()

    # 기존 이벤트 정보를 가져와 다른 필드 보존
    event = service.events().get(
        calendarId="primary",
        eventId=event_id,
    ).execute()

    event["start"] = {
        "dateTime": start_dt.isoformat(),
        "timeZone": "Asia/Seoul",
    }
    event["end"] = {
        "dateTime": end_dt.isoformat(),
        "timeZone": "Asia/Seoul",
    }

    return service.events().update(
        calendarId="primary",
        eventId=event_id,
        body=event,
    ).execute()


def _read_transport_properties(event: dict) -> dict:
    """Read optional transport metadata without inventing missing values."""
    props = event.get("extendedProperties", {}).get("private", {})
    result = {}
    mode = props.get("transport_mode")
    if mode in ("도보", "대중교통", "택시", "기타"):
        result["transport_mode"] = mode

    raw_distance = props.get("transport_distance_km")
    if raw_distance is not None:
        try:
            distance = float(raw_distance)
            if math.isfinite(distance) and distance >= 0:
                result["transport_distance_km"] = distance
        except (ValueError, TypeError, OverflowError):
            pass
    return result


def get_events_between(start, end):
    """지정된 시간 범위와 겹치는 Google Calendar 일정 조회"""
    service = get_calendar_service()

    events = []
    page_token = None

    while True:
        response = service.events().list(
            calendarId="primary",
            timeMin=start.isoformat(),
            timeMax=end.isoformat(),
            singleEvents=True,
            orderBy="startTime",
            maxResults=250,
            pageToken=page_token,
        ).execute()

        for event in response.get("items", []):
            if event.get("status") == "cancelled":
                continue

            start_data = event["start"]
            end_data = event["end"]

            if "dateTime" in start_data:
                event_start = datetime.fromisoformat(
                    start_data["dateTime"].replace("Z", "+00:00")
                ).astimezone(KST)

                event_end = datetime.fromisoformat(
                    end_data["dateTime"].replace("Z", "+00:00")
                ).astimezone(KST)
            else:
                # 종일 일정도 해당 날짜 전체를 차지하도록 처리
                event_start = datetime.combine(
                    date.fromisoformat(start_data["date"]),
                    datetime.min.time(),
                    tzinfo=KST,
                )
                event_end = datetime.combine(
                    date.fromisoformat(end_data["date"]),
                    datetime.min.time(),
                    tzinfo=KST,
                )

            item = {
                "id": event["id"],
                "title": event.get("summary", "제목 없음"),
                "start": event_start,
                "end": event_end,
                "location": event.get("location", ""),
                "walking_level": (
                    event.get("extendedProperties", {})
                    .get("private", {})
                    .get("walking_level")
                    or estimate_walking_level(
                        event.get("summary", "제목 없음"),
                        event.get("location", ""),
    )
),
            }
            item.update(_read_transport_properties(event))
            events.append(item)

        page_token = response.get("nextPageToken")

        if not page_token:
            break

    return events

def estimate_walking_level(title: str, location: str = "") -> str:
    """일정 제목과 장소를 바탕으로 예상 도보량을 분류한다.

    지도 기반 이동 거리 계산 전 사용하는 간단한 규칙 기반 추정이다.
    """
    text = f"{title} {location}".lower()

    high_keywords = (
        "등산", "트레킹", "하이킹", "산책로",
        "테마파크", "놀이공원", "유니버설 스튜디오",
        "디즈니랜드", "도보 투어",
        "usj", "오사카성", "후시미 이나리",
        "아라시야마",
    )

    low_keywords = (
        "카페", "휴식", "호텔", "숙소",
        "식사", "점심", "저녁", "마사지",
    )

    medium_keywords = (
        "쇼핑", "시장", "관광", "박물관",
        "미술관", "거리", "탐방",
        "기요미즈데라",
    )

    if any(keyword in text for keyword in high_keywords):
        return "많음"

    if any(keyword in text for keyword in low_keywords):
        return "적음"

    if any(keyword in text for keyword in medium_keywords):
        return "보통"

    return "unknown"

def get_today_calendar_events(today=None):
    """오늘의 Google Calendar 일정을 에이전트 형식으로 변환한다."""
    if today is None:
        today = datetime.now(KST).date()

    start = datetime.combine(
        today, datetime.min.time(), tzinfo=KST
    )
    end = start + timedelta(days=1)

    raw_events = get_events_between(start, end)
    calendar_events = []

    for event in raw_events:
        # 오늘 날짜와 겹치는 부분만 사용
        event_start = max(event["start"], start)
        event_end = min(event["end"], end)

        if event_end <= event_start:
            continue

        item = {
            "id": event["id"],
            "title": event["title"],
            "start_time": event_start.strftime("%H:%M"),
            "end_time": event_end.strftime("%H:%M"),
            "is_fixed": True,
            "is_adjustable": False,
            "has_attendees": False,
            "location": event.get("location", ""),
            "walking_level": event.get("walking_level", "unknown"),
        }
        for field in ("transport_mode", "transport_distance_km"):
            if field in event:
                item[field] = event[field]
        calendar_events.append(item)

    return calendar_events


def get_trip_calendar_events(trip: dict) -> list[dict]:
    """여행 기간에 해당하는 Google Calendar 일정을 조회한다."""
    start_date = date.fromisoformat(trip["start_date"])
    end_date = date.fromisoformat(trip["end_date"])

    start = datetime.combine(
        start_date, datetime.min.time(), tzinfo=KST
    )
    end = datetime.combine(
        end_date + timedelta(days=1),
        datetime.min.time(),
        tzinfo=KST
    )

    return get_events_between(start, end)



def add_trip_event(
    trip_id: str,
    title: str,
    start: str,
    end: str,
    walking_level: str,
    transport_mode: str | None = None,
    transport_distance_km: float | None = None,
):
    """Google Calendar에 여행 ID와 도보량이 연결된 일정을 등록한다."""
    if not trip_id.strip():
        raise ValueError("여행 ID가 필요합니다.")

    if walking_level not in ("많음", "보통", "적음"):
        raise ValueError("도보량은 '많음', '보통', '적음' 중 하나여야 합니다.")

    if transport_mode is not None:
        if transport_mode not in ("도보", "대중교통", "택시", "기타"):
            raise ValueError(
                "이동 수단은 '도보', '대중교통', '택시', '기타' 중 하나여야 합니다."
            )

    if transport_distance_km is not None:
        if (
            isinstance(transport_distance_km, bool)
            or not isinstance(transport_distance_km, (int, float))
            or not math.isfinite(transport_distance_km)
            or transport_distance_km < 0
        ):
            raise ValueError(
                "예상 이동 거리는 0 이상의 유한한 숫자(km)여야 합니다."
            )

    start_dt = parse_local_datetime(start)
    end_dt = parse_local_datetime(end)

    if end_dt <= start_dt:
        raise ValueError("종료 시간은 시작 시간보다 늦어야 합니다.")

    service = get_calendar_service()

    event_body = {
        "summary": title,
        "start": {
            "dateTime": start_dt.isoformat(),
            "timeZone": "Asia/Seoul",
        },
        "end": {
            "dateTime": end_dt.isoformat(),
            "timeZone": "Asia/Seoul",
        },
        "extendedProperties": {
            "private": {
                "trip_id": trip_id,
                "walking_level": walking_level,
            }
        },
    }

    private_props = event_body["extendedProperties"]["private"]

    if transport_mode is not None:
        private_props["transport_mode"] = transport_mode

    if transport_distance_km is not None:
        private_props["transport_distance_km"] = str(transport_distance_km)

    return service.events().insert(
        calendarId="primary",
        body=event_body,
    ).execute()



def get_trip_events(trip: dict) -> list[dict]:
    """Google Calendar에서 특정 여행에 연결된 일정만 조회한다."""
    start_date = date.fromisoformat(trip["start_date"])
    end_date = date.fromisoformat(trip["end_date"])

    start = datetime.combine(
        start_date, datetime.min.time(), tzinfo=KST
    )
    end = datetime.combine(
        end_date + timedelta(days=1),
        datetime.min.time(),
        tzinfo=KST
    )

    service = get_calendar_service()
    events = []
    page_token = None

    while True:
        response = service.events().list(
            calendarId="primary",
            timeMin=start.isoformat(),
            timeMax=end.isoformat(),
            privateExtendedProperty=f"trip_id={trip['trip_id']}",
            singleEvents=True,
            orderBy="startTime",
            maxResults=250,
            pageToken=page_token,
        ).execute()

        for event in response.get("items", []):
            if event.get("status") == "cancelled":
                continue

            start_data = event["start"]
            end_data = event["end"]

            if "dateTime" in start_data:
                event_start = datetime.fromisoformat(
                    start_data["dateTime"].replace("Z", "+00:00")
                ).astimezone(KST)

                event_end = datetime.fromisoformat(
                    end_data["dateTime"].replace("Z", "+00:00")
                ).astimezone(KST)
            else:
                event_start = datetime.combine(
                    date.fromisoformat(start_data["date"]),
                    datetime.min.time(),
                    tzinfo=KST,
                )
                event_end = datetime.combine(
                    date.fromisoformat(end_data["date"]),
                    datetime.min.time(),
                    tzinfo=KST,
                )

            item = {
                "id": event["id"],
                "title": event.get("summary", "제목 없음"),
                "start": event_start,
                "end": event_end,
                "location": event.get("location", ""),
                "walking_level": (
                    event.get("extendedProperties", {})
                    .get("private", {})
                    .get("walking_level")
                    or estimate_walking_level(
                        event.get("summary", "제목 없음"),
                        event.get("location", ""),
                    )
                ),
            }
            item.update(_read_transport_properties(event))
            events.append(item)

        page_token = response.get("nextPageToken")
        if not page_token:
            break

    return events


def get_trip_schedule(trip: dict) -> list[dict]:
    """여행 일정을 날짜별로 정리한다."""
    trip_start = date.fromisoformat(trip["start_date"])
    trip_end = date.fromisoformat(trip["end_date"])

    raw_events = get_trip_events(trip)
    schedule = []

    current_date = trip_start

    while current_date <= trip_end:
        day_start = datetime.combine(
            current_date, datetime.min.time(), tzinfo=KST
        )
        day_end = day_start + timedelta(days=1)

        day_events = []

        for event in raw_events:
            # 해당 날짜와 겹치는 일정만 포함
            event_start = max(event["start"], day_start)
            event_end = min(event["end"], day_end)

            if event_end <= event_start:
                continue

            day_event = {
                "id": event["id"],
                "title": event["title"],
                "start_time": event_start.strftime("%H:%M"),
                "end_time": event_end.strftime("%H:%M"),
                "walking_level": event.get("walking_level", "unknown"),
            }

            if "transport_mode" in event:
                day_event["transport_mode"] = event["transport_mode"]

            if "transport_distance_km" in event:
                day_event["transport_distance_km"] = event["transport_distance_km"]

            day_events.append(day_event)

        schedule.append({
            "date": current_date.isoformat(),
            "events": day_events,
        })

        current_date += timedelta(days=1)

    return schedule
