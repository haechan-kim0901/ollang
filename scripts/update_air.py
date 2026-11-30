"""올림픽공원 근처(송파구 측정소) 실시간 미세먼지를 받아 docs/data/air.json 을 새로 만드는 스크립트.

날씨와 같이 GitHub Actions 가 실행합니다 (update-weather.yml, refresh-loop.yml).
사용 API: 한국환경공단_에어코리아_대기오염정보 (공공데이터포털)
  측정소별 실시간 측정정보 조회(getMsrstnAcctoRltmMesureInfo), 측정소 '송파구'
  - 미세먼지(PM10), 초미세먼지(PM2.5) 1시간 농도를 받아서
  - 환경부 기준으로 등급(좋음, 보통, 나쁨, 매우나쁨)을 직접 계산합니다.
    PM10 : 0~30 좋음, 31~80 보통, 81~150 나쁨, 151 이상 매우나쁨 (단위 ㎍/㎥)
    PM2.5: 0~15 좋음, 16~35 보통, 36~75 나쁨, 76 이상 매우나쁨
  - 측정기 점검 등으로 값이 '-' 이면 바로 전 시간 값을 씁니다.
  팀 확인용 CSV: data/03_날씨/raw/air_rltm.csv (원본), data/03_날씨/processed/air_now.csv (결과 1줄)

인증키는 날씨, 보관함과 같은 Secret(DATA_GO_KR_KEY)을 씁니다. 코드에는 절대 쓰지 않습니다.
공공데이터포털에서 '에어코리아 대기오염정보' 활용 신청이 승인되어야 동작합니다
(승인 직후 1~2시간은 SERVICE_KEY_IS_NOT_REGISTERED 오류가 날 수 있음).
2026-11-30 확인: 같은 서비스의 예보 기능은 되는데 실시간 측정 기능 2개(측정소별, 시도별)만
NO_OPENAPI_SERVICE_ERROR(서비스 없음) 로 막혀 있습니다. 그래서 에어코리아가 실패하면
서울시 실시간 도시데이터(docs/data/citydata.json, 올림픽공원, 15분마다 갱신)의 미세먼지 값으로 대신 만듭니다.
(서울시 값도 에어코리아 측정값을 받아 쓰는 것이라 숫자 기준은 같음. 등급은 여기서 같은 기준으로 다시 계산)
둘 다 실패하면 기존 air.json 을 그대로 두고 오류로 끝납니다.
"""
import json
import os
import sys
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

from csv_out import WEATHER_DIR, write_csv, write_raw_json

API = "https://apis.data.go.kr/B552584/ArpltnInforInqireSvc/getMsrstnAcctoRltmMesureInfo"
STATION = "송파구"   # 올림픽공원(방이동)에서 가장 가까운 도시대기 측정소 (송파구 송파동)
OUT = Path(__file__).resolve().parent.parent / "docs" / "data" / "air.json"
CITYDATA = OUT.parent / "citydata.json"   # scripts/export_citydata.py 가 만드는 서울시 실시간 도시데이터

# 환경부 예보 등급 기준 (상한값 이하이면 그 등급)
PM10_CUT = [(30, 1), (80, 2), (150, 3)]
PM25_CUT = [(15, 1), (35, 2), (75, 3)]
GRADE_KO = {1: "좋음", 2: "보통", 3: "나쁨", 4: "매우나쁨"}


def grade(v, cuts):
    if v is None:
        return None
    for top, g in cuts:
        if v <= top:
            return g
    return 4


def num(v):
    try:
        return float(v)
    except (TypeError, ValueError):
        return None   # '-' (점검, 통신 장애) 등


def fetch(key):
    params = {"serviceKey": key, "returnType": "json", "numOfRows": 3, "pageNo": 1,
              "stationName": STATION, "dataTerm": "DAILY", "ver": "1.3"}
    url = f"{API}?{urllib.parse.urlencode(params)}"
    try:
        with urllib.request.urlopen(url, timeout=30) as r:
            raw = r.read().decode("utf-8")
    except urllib.error.HTTPError as e:
        # 승인 전 키, 잘못된 요청 등. 응답 본문에 이유가 들어 있어 같이 보여 줌 (주소는 키가 있어 안 보여 줌)
        detail = e.read().decode("utf-8", "replace")[:300]
        raise RuntimeError(f"HTTP {e.code} {e.reason}: {detail}")
    try:
        body = json.loads(raw)["response"]
    except (ValueError, KeyError):
        # 인증키 미등록 등은 XML 로 옴 (예: SERVICE_KEY_IS_NOT_REGISTERED_ERROR)
        raise RuntimeError(f"JSON 이 아닌 응답 (활용 승인 전이거나 키 반영 대기 중일 수 있음): {raw[:300]}")
    head = body.get("header", {})
    if head.get("resultCode") != "00":
        raise RuntimeError(f"결과 코드 {head.get('resultCode')} {head.get('resultMsg')}")
    items = (body.get("body") or {}).get("items") or []
    return params, items


def first_value(items, key):
    """가장 최근 시간부터 보면서 값이 있는 첫 번째를 고름 (점검 중 '-' 건너뜀)."""
    for i in items:
        v = num(i.get(key))
        if v is not None:
            return v, i.get("dataTime", "")
    return None, ""


def build(items):
    if not items:
        raise RuntimeError("측정값이 비어 있습니다.")
    pm10, t10 = first_value(items, "pm10Value")
    pm25, t25 = first_value(items, "pm25Value")
    if pm10 is None and pm25 is None:
        raise RuntimeError("PM10, PM2.5 값이 모두 비어 있습니다 (측정기 점검 중일 수 있음).")
    g10, g25 = grade(pm10, PM10_CUT), grade(pm25, PM25_CUT)
    overall = max(g for g in (g10, g25) if g is not None)
    # dataTime 은 "2026-11-30 20:00" 형식. 자정은 "2026-11-30 24:00" 으로 와서 다음 날 00:00 으로 고침
    when = items[0].get("dataTime", "") or t10 or t25
    if when.endswith("24:00"):
        from datetime import datetime, timedelta
        d = datetime.strptime(when[:10], "%Y-%m-%d") + timedelta(days=1)
        when = d.strftime("%Y-%m-%d") + " 00:00"
    return {
        "_설명": "scripts/update_air.py 가 에어코리아 측정소별 실시간 측정정보(송파구)를 받아 자동 생성. "
                 "등급은 환경부 기준으로 계산 (1 좋음, 2 보통, 3 나쁨, 4 매우나쁨). fetched_at 은 측정 시각(KST).",
        "sample": False,
        "src": "airkorea",
        "source": "한국환경공단 에어코리아 대기오염정보, 측정소별 실시간 측정정보 (공공데이터포털)",
        "station": STATION,
        "fetched_at": when,
        "pm10": None if pm10 is None else int(pm10),
        "pm25": None if pm25 is None else int(pm25),
        "pm10_grade": g10,
        "pm25_grade": g25,
        "grade": overall,
    }


def from_citydata():
    """에어코리아 실패 시 대신: 서울시 실시간 도시데이터(올림픽공원)의 PM10, PM2.5."""
    d = json.loads(CITYDATA.read_text(encoding="utf-8"))
    w = d.get("weather") or {}
    if d.get("sample") or d.get("stale"):
        raise RuntimeError("citydata.json 이 샘플이거나 오래된 값입니다.")
    pm10, pm25 = num(w.get("pm10")), num(w.get("pm25"))
    if pm10 is None and pm25 is None:
        raise RuntimeError("citydata.json 에 미세먼지 값이 없습니다.")
    g10, g25 = grade(pm10, PM10_CUT), grade(pm25, PM25_CUT)
    return {
        "_설명": "scripts/update_air.py 가 만든 파일. 에어코리아 실시간 측정 기능이 막혀 있어 서울시 실시간 도시데이터"
                 "(올림픽공원) 미세먼지 값으로 대신 만듦. 등급은 환경부 기준으로 계산. fetched_at 은 서울시 자료 시각(KST).",
        "sample": False,
        "src": "seoul",
        "source": "서울시 실시간 도시데이터 (올림픽공원), 원자료 한국환경공단 에어코리아",
        "station": "올림픽공원",
        "fetched_at": w.get("time") or d.get("updated_at", ""),
        "pm10": None if pm10 is None else int(pm10),
        "pm25": None if pm25 is None else int(pm25),
        "pm10_grade": g10,
        "pm25_grade": g25,
        "grade": max(g for g in (g10, g25) if g is not None),
    }


def save_csv(out):
    write_csv(WEATHER_DIR / "processed" / "air_now.csv", [{
        "측정시각": out["fetched_at"], "측정소": out["station"],
        "미세먼지_PM10": out["pm10"], "PM10_등급": GRADE_KO.get(out["pm10_grade"], ""),
        "초미세먼지_PM25": out["pm25"], "PM25_등급": GRADE_KO.get(out["pm25_grade"], ""),
        "종합등급": GRADE_KO.get(out["grade"], ""), "출처": out["source"],
    }])
    print("결과 CSV 저장: data/03_날씨/processed/air_now.csv")


def main():
    if "--csv-only" in sys.argv:
        save_csv(json.loads(OUT.read_text(encoding="utf-8")))
        return
    key = urllib.parse.unquote(os.environ.get("DATA_GO_KR_KEY", "").strip())
    if not key:
        sys.exit("DATA_GO_KR_KEY 가 없습니다. 저장소 Settings > Secrets and variables > Actions 에 등록하세요.")
    try:
        params, items = fetch(key)
        out = build(items)
    except Exception as e:  # noqa: BLE001
        print(f"에어코리아 실패: {e}")
        try:
            out = from_citydata()
        except Exception as e2:  # noqa: BLE001  둘 다 실패해도 기존 파일은 그대로
            sys.exit(f"서울시 도시데이터도 실패, 기존 air.json 유지: {e2}")
        OUT.write_text(json.dumps(out, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
        print(f"대신 저장(서울시 도시데이터): {out['fetched_at']} PM10 {out['pm10']}, PM2.5 {out['pm25']} -> {GRADE_KO[out['grade']]}")
        save_csv(out)
        return
    OUT.write_text(json.dumps(out, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print(f"저장: {out['fetched_at']} {STATION} PM10 {out['pm10']}, PM2.5 {out['pm25']} -> {GRADE_KO[out['grade']]}")
    write_raw_json(WEATHER_DIR / "raw" / "air_rltm.json", "getMsrstnAcctoRltmMesureInfo (측정소별 실시간 측정정보)",
                   params, items, out["fetched_at"])
    write_csv(WEATHER_DIR / "raw" / "air_rltm.csv", items)
    save_csv(out)


if __name__ == "__main__":
    main()
