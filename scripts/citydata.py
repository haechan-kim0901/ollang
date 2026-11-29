"""
11. 서울 실시간 도시데이터 – 올림픽공원(POI127)

citydata_preprocessing.ipynb의 0~5단계를 그대로 옮긴 모듈이에요.
다른 코드에서 이렇게 불러 써요.

    from citydata import get_olympic_park_status
    status = get_olympic_park_status()
    status["crowd"]["level"]   # "여유"

노트북은 검증(6단계)과 설명용으로 그대로 두고, 앱·스크립트는 이 파일을 써요.
"""
import os, re, json, time, copy
from datetime import datetime, timezone, timedelta

import requests

try:
    from dotenv import load_dotenv
    load_dotenv()
except ImportError:
    pass

# ── 0. 설정 ───────────────────────────────────────────────
SEOUL_API_KEY = os.getenv("SEOUL_API_KEY")
AREA_CD = "POI127"                      # 올림픽공원
BASE_URL = "http://openapi.seoul.go.kr:8088"
KST = timezone(timedelta(hours=9))

CACHE_TTL_SEC = 180                     # 3분 동안은 API를 다시 부르지 않음
FAIL_RETRY_SEC = 60                     # 실패 후 60초 동안은 다시 부르지 않음
SAMPLE_PATH = os.getenv("CITYDATA_SAMPLE_PATH", "data/08_인구밀집도/raw/citydata_SAMPLE.json")   # 내 작업 폴더에서는 CITYDATA_SAMPLE_PATH=raw/citydata_sample.json
USE_SAMPLE = os.getenv("CITYDATA_USE_SAMPLE") == "1"   # 1이면 API 대신 샘플 파일 사용


# ── 1. API 호출 ───────────────────────────────────────────
class CityDataError(Exception):
    pass


def _mask(text):
    """오류 메시지 속 인증키를 ***로 가림"""
    text = str(text)
    return text.replace(SEOUL_API_KEY, "***") if SEOUL_API_KEY else text


def fetch_citydata(area=AREA_CD, timeout=15):
    if USE_SAMPLE:
        with open(SAMPLE_PATH, encoding="utf-8") as f:
            data = json.load(f)
    else:
        if not SEOUL_API_KEY:
            raise CityDataError("SEOUL_API_KEY가 없어요 (.env 확인)")
        url = f"{BASE_URL}/{SEOUL_API_KEY}/json/citydata/1/5/{area}"
        try:
            r = requests.get(url, timeout=timeout)
            r.raise_for_status()
            data = r.json()
        except requests.RequestException as e:
            raise CityDataError(f"네트워크 오류: {_mask(e)}") from None
        except ValueError:
            raise CityDataError(f"JSON이 아닌 응답: {_mask(r.text[:200])}") from None

    if not isinstance(data, dict):
        raise CityDataError("응답 형식이 올바르지 않아요")
    result = data.get("RESULT") or {}
    code = result.get("RESULT.CODE") or result.get("CODE")
    msg = result.get("RESULT.MESSAGE") or result.get("MESSAGE")
    if code != "INFO-000":
        raise CityDataError(f"API 오류 {code}: {msg}")
    city = data.get("CITYDATA")
    if not isinstance(city, dict):
        raise CityDataError("응답에 CITYDATA가 없어요")
    return city


# ── 3. 공통 도우미 ────────────────────────────────────────
def to_int(v):
    try:
        return int(float(str(v).strip()))
    except (TypeError, ValueError):
        return None


def to_float(v):
    try:
        return float(str(v).strip())
    except (TypeError, ValueError):
        return None


def to_time(v, fmt="%Y-%m-%d %H:%M"):
    """'2026-11-23 15:45' 또는 '202611231700' → '2026-11-23 15:45'"""
    if not v:
        return None
    s = str(v).strip()
    for f in (fmt, "%Y%m%d%H%M", "%Y-%m-%d %H:%M:%S", "%Y%m%d"):
        try:
            d = datetime.strptime(s, f)
            return d.strftime("%Y-%m-%d %H:%M") if f != "%Y%m%d" else d.strftime("%Y-%m-%d")
        except ValueError:
            continue
    return s


def clean_text(v):
    if v is None:
        return None
    s = str(v).replace("，", ",").strip()
    s = re.sub(r"\s+", " ", s)
    return s or None


def as_list(v):
    return v if isinstance(v, list) else []


def to_https(url):
    url = clean_text(url)
    return re.sub(r"^http://", "https://", url) if url else None


# ── 4-1. crowd ────────────────────────────────────────────
CONGEST_RANK = {"여유": 1, "보통": 2, "약간 붐빔": 3, "붐빔": 4}
CONGEST_I18N = {   # 초안: 팀 용어집 확정되면 교체
    "여유":     {"ko": "여유",     "en": "Not crowded",      "ja": "空いている", "zh": "人少"},
    "보통":     {"ko": "보통",     "en": "Moderate",         "ja": "普通",       "zh": "一般"},
    "약간 붐빔": {"ko": "약간 붐빔", "en": "Slightly crowded", "ja": "やや混雑",   "zh": "略拥挤"},
    "붐빔":     {"ko": "붐빔",     "en": "Crowded",          "ja": "混雑",       "zh": "拥挤"},
}


def parse_crowd(city):
    items = as_list(city.get("LIVE_PPLTN_STTS"))
    p = items[0] if items else {}
    level = clean_text(p.get("AREA_CONGEST_LVL"))
    forecast = []
    for f in as_list(p.get("FCST_PPLTN")):
        lv = clean_text(f.get("FCST_CONGEST_LVL"))
        forecast.append({
            "time": to_time(f.get("FCST_TIME")),
            "level": lv,
            "level_rank": CONGEST_RANK.get(lv),
            "population_min": to_int(f.get("FCST_PPLTN_MIN")),
            "population_max": to_int(f.get("FCST_PPLTN_MAX")),
        })
    return {
        "level": level,
        "level_rank": CONGEST_RANK.get(level),
        "level_i18n": CONGEST_I18N.get(level),
        "message": clean_text(p.get("AREA_CONGEST_MSG")),
        "population_min": to_int(p.get("AREA_PPLTN_MIN")),
        "population_max": to_int(p.get("AREA_PPLTN_MAX")),
        "non_resident_rate": to_float(p.get("NON_RESNT_PPLTN_RATE")),
        "time": to_time(p.get("PPLTN_TIME")),
        "forecast": sorted(forecast, key=lambda x: x["time"] or ""),
    }


# ── 4-2. weather ──────────────────────────────────────────
def parse_weather(city):
    items = as_list(city.get("WEATHER_STTS"))
    w = items[0] if items else {}
    forecast = [{
        "time": to_time(f.get("FCST_DT")),
        "temp": to_float(f.get("TEMP")),
        "rain_chance": to_int(f.get("RAIN_CHANCE")),
        "precip_type": clean_text(f.get("PRECPT_TYPE")),
        "sky": clean_text(f.get("SKY_STTS")),
    } for f in as_list(w.get("FCST24HOURS"))]
    return {
        "time": to_time(w.get("WEATHER_TIME")),
        "temp": to_float(w.get("TEMP")),
        "humidity": to_int(w.get("HUMIDITY")),
        "wind": to_float(w.get("WIND_SPD")),          # 12번 날씨와 같은 이름 (11/29, 명세 점검 11-2)
        "precip_type": clean_text(w.get("PRECPT_TYPE")),
        "precip_message": clean_text(w.get("PCP_MSG")),
        "pm10": to_int(w.get("PM10")),
        "pm10_level": clean_text(w.get("PM10_INDEX")),
        "pm25": to_int(w.get("PM25")),
        "pm25_level": clean_text(w.get("PM25_INDEX")),
        "air_level": clean_text(w.get("AIR_IDX")),
        "air_message": clean_text(w.get("AIR_MSG")),
        "uv_level": clean_text(w.get("UV_INDEX_LVL")),
        "sunset": clean_text(w.get("SUNSET")),
        "forecast": forecast,
    }


# ── 4-3. subway ───────────────────────────────────────────
ELEVATOR_TYPE = {"EV": "elevator", "ES": "escalator"}
NEXT_PER_DIR = 2


def arrival_rank(a):
    """정렬용 대략적인 도착 순서(분). 화면에는 쓰지 않음"""
    if a["eta_min"] is not None:
        return a["eta_min"]
    msg = a["message"] or ""
    m = re.search(r"\[(\d+)\]번째 전역", msg)
    if m:
        return int(m.group(1)) * 2
    if "전역" in msg:
        return 1.5
    if "도착" in msg or "진입" in msg:
        return 0
    return 99


def parse_subway(city):
    stations = []
    for s in as_list(city.get("SUB_STTS")):
        arrivals = []
        for a in as_list(s.get("SUB_DETAIL")):
            sec = to_int(a.get("SUB_ARVTIME"))
            arrivals.append({
                "line": clean_text(a.get("SUB_LINE")),
                "direction": clean_text(a.get("SUB_DIR")),
                "route": clean_text(a.get("SUB_ROUTE_NM")),
                "terminal": clean_text(a.get("SUB_TERMINAL")),
                "eta_min": round(sec / 60, 1) if sec else None,
                "status": clean_text(a.get("SUB_ARVINFO")),
                "message": clean_text(a.get("SUB_ARMG1")),
            })
        arrivals.sort(key=arrival_rank)
        elevators = [{
            "type": ELEVATOR_TYPE.get(e.get("ELVTR_SE"), e.get("ELVTR_SE")),
            "location": clean_text(e.get("INSTL_PSTN")),
            "section": clean_text(e.get("OPR_SEC")),
            "available": e.get("USE_YN") == "사용가능",
        } for e in as_list(s.get("SUB_FACIINFO"))]
        next_by_dir = {}
        for a in arrivals:
            msg = a["message"] or ""
            if "출발" in msg and "전역" not in msg:     # 이 역을 떠난 열차는 제외
                continue
            trains = next_by_dir.setdefault(a["direction"], [])
            if len(trains) < NEXT_PER_DIR:
                trains.append(a)
        stations.append({
            "station": clean_text(s.get("SUB_STN_NM")),
            "line": clean_text(s.get("SUB_STN_LINE")),
            "lat": to_float(s.get("SUB_STN_Y")),
            "lon": to_float(s.get("SUB_STN_X")),
            "arrivals": arrivals,
            "next_by_direction": next_by_dir,
            "elevators": elevators,
            "elevators_out_of_service": sum(not e["available"] for e in elevators),
        })
    return stations


# ── 4-4. bus ──────────────────────────────────────────────
def parse_bus(city):
    stops = [{
        "stop": clean_text(b.get("BUS_STN_NM")),
        "ars_id": clean_text(b.get("BUS_ARS_ID")),
        "lat": to_float(b.get("BUS_STN_Y")),
        "lon": to_float(b.get("BUS_STN_X")),
    } for b in as_list(city.get("BUS_STN_STTS"))]

    p = city.get("LIVE_BUS_PPLTN") or {}

    def rng(key):
        lo, hi = to_int(p.get(f"BUS_{key}_PPLTN_MIN")), to_int(p.get(f"BUS_{key}_PPLTN_MAX"))
        return None if lo is None and hi is None else {"min": lo, "max": hi}

    ridership = {
        "last_5min":  {"board": rng("5WTHN_GTON"),  "alight": rng("5WTHN_GTOFF")},
        "last_30min": {"board": rng("30WTHN_GTON"), "alight": rng("30WTHN_GTOFF")},
        "today":      {"board": rng("ACML_GTON"),   "alight": rng("ACML_GTOFF")},
        "stop_count": to_int(p.get("BUS_STN_CNT")),
    }
    return {"stops": stops, "ridership": ridership}


# ── 4-5. bike ─────────────────────────────────────────────
def bike_status(n):
    if n is None:
        return None
    return "없음" if n == 0 else ("적음" if n <= 2 else "여유")


def parse_bike(city):
    spots = []
    for b in as_list(city.get("SBIKE_STTS")):
        raw_name = clean_text(b.get("SBIKE_SPOT_NM")) or ""
        m = re.match(r"^(\d+)\.\s*(.*)$", raw_name)
        bikes = to_int(b.get("SBIKE_PARKING_CNT"))
        spots.append({
            "spot": m.group(2) if m else raw_name,
            "spot_no": m.group(1) if m else None,
            "spot_id": clean_text(b.get("SBIKE_SPOT_ID")),
            "bikes": bikes,
            "racks": to_int(b.get("SBIKE_RACK_CNT")),
            "status": bike_status(bikes),
            "lat": to_float(b.get("SBIKE_Y")),
            "lon": to_float(b.get("SBIKE_X")),
        })
    return spots


# ── 4-6. events ───────────────────────────────────────────
def parse_period(s):
    parts = [p.strip() for p in str(s or "").split("~")]
    start = parts[0] if parts and parts[0] else None
    end = parts[1] if len(parts) > 1 and parts[1] else start
    return start, end


def parse_events(city, today=None):
    today = today or datetime.now(KST).strftime("%Y-%m-%d")
    events = []
    for e in as_list(city.get("EVENT_STTS")):
        start, end = parse_period(e.get("EVENT_PERIOD"))
        if start and end and not (start <= today <= end):
            continue
        pay = e.get("PAY_YN")
        events.append({
            "name": clean_text(e.get("EVENT_NM")),
            "place": clean_text(e.get("EVENT_PLACE")),
            "start_date": start,
            "end_date": end,
            "is_free": True if pay == "N" else (False if pay == "Y" else None),
            "lat": to_float(e.get("EVENT_Y")),
            "lon": to_float(e.get("EVENT_X")),
            "thumbnail": to_https(e.get("THUMBNAIL")),
            "url": to_https(e.get("URL")),
        })
    return sorted(events, key=lambda x: x["end_date"] or "")


# ── 4-7. alerts ───────────────────────────────────────────
def parse_alerts(city):
    alerts = []
    for a in as_list(city.get("ACDNT_CNTRL_STTS")):
        alerts.append({"type": "traffic_control", "raw": a})
    for a in as_list(city.get("LIVE_DST_MESSAGE")):
        alerts.append({"type": "disaster_message", "raw": a})
    return alerts


# ── 5. 하나로 묶기 + 캐시 + 오류 처리 ─────────────────────
PARSERS = {
    "crowd": parse_crowd, "weather": parse_weather, "subway": parse_subway,
    "bus": parse_bus, "bike": parse_bike, "events": parse_events, "alerts": parse_alerts,
}
EMPTY = {k: fn({}) for k, fn in PARSERS.items()}


def build_status(city):
    """CITYDATA → 앱용 dict. 항목 하나가 실패해도 나머지는 계속"""
    status, errors = {}, {}
    for key, fn in PARSERS.items():
        try:
            status[key] = fn(city)
        except Exception as e:
            status[key] = copy.deepcopy(EMPTY[key])
            errors[key] = f"{type(e).__name__}: {e}"
    status["data_time"] = {
        "crowd": status["crowd"].get("time"),
        "weather": status["weather"].get("time"),
    }
    status["area"] = {"name": city.get("AREA_NM"), "code": city.get("AREA_CD")}
    if errors:
        status["parse_errors"] = errors
    return status


_cache = {"at": 0.0, "status": None, "fail_at": 0.0, "error": None}


def _fallback(err):
    """실패했을 때: 직전 결과가 있으면 그것, 없으면 빈 결과"""
    if _cache["status"]:
        return dict(_cache["status"], stale=True, error=err)
    empty = copy.deepcopy(EMPTY)
    empty.update(area={"name": None, "code": AREA_CD}, updated_at=None,
                 data_time={"crowd": None, "weather": None}, stale=True, error=err)
    return empty


def get_olympic_park_status(force=False, fetch=None):
    fetch = fetch or fetch_citydata
    now = time.time()
    if not force:
        if _cache["status"] and now - _cache["at"] < CACHE_TTL_SEC:
            return _cache["status"]
        if _cache["fail_at"] and now - _cache["fail_at"] < FAIL_RETRY_SEC:
            return _fallback(_cache["error"])
    try:
        status = build_status(fetch())
    except Exception as e:
        err = str(e) if isinstance(e, CityDataError) else f"예상 못한 오류: {type(e).__name__}"
        _cache.update(fail_at=now, error=err)
        return _fallback(err)
    status["updated_at"] = datetime.now(KST).strftime("%Y-%m-%d %H:%M")   # 팀 규칙: 초 없이 (11/29, 11-1)
    status["stale"] = False
    _cache.update(at=now, status=status, fail_at=0.0, error=None)
    return status
