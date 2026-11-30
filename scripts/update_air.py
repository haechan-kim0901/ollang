"""올림픽공원 실시간 미세먼지로 docs/data/air.json 을 새로 만드는 스크립트.

자료: 서울시 실시간 도시데이터 (올림픽공원). scripts/export_citydata.py 가 15분마다 받아 둔
docs/data/citydata.json 의 weather 부분(pm10, pm25)을 읽기만 합니다. 그래서 인증키가 필요 없습니다.
(서울시 값의 원자료는 한국환경공단 에어코리아 측정값)

  - 미세먼지(PM10), 초미세먼지(PM2.5) 농도로 환경부 기준 등급(좋음, 보통, 나쁨, 매우나쁨)을 계산
    PM10 : 0~30 좋음, 31~80 보통, 81~150 나쁨, 151 이상 매우나쁨 (단위 ㎍/㎥)
    PM2.5: 0~15 좋음, 16~35 보통, 36~75 나쁨, 76 이상 매우나쁨
  - 팀 확인용 결과 CSV: data/03_날씨/processed/air_now.csv (1줄)

처음에는 에어코리아 API(측정소별 실시간 측정정보)를 쓰려 했지만, 2026-11-30 확인 결과 그 기능이
'서비스 없음(NO_OPENAPI_SERVICE_ERROR)' 오류로 막혀 있어서 서울시 데이터만 쓰기로 했습니다.

GitHub Actions(refresh-loop.yml, update-weather.yml)가 실행합니다.
citydata.json 이 없거나 샘플, 오래된 값이면 기존 air.json 을 그대로 두고 오류로 끝납니다.
"""
import json
import sys
from pathlib import Path

from csv_out import WEATHER_DIR, write_csv

DATA = Path(__file__).resolve().parent.parent / "docs" / "data"
OUT = DATA / "air.json"
CITYDATA = DATA / "citydata.json"   # scripts/export_citydata.py 가 만드는 서울시 실시간 도시데이터

# 환경부 예보 등급 기준 (상한값 이하이면 그 등급)
PM10_CUT = [(30, 1), (80, 2), (150, 3)]
PM25_CUT = [(15, 1), (35, 2), (75, 3)]
GRADE_KO = {1: "좋음", 2: "보통", 3: "나쁨", 4: "매우나쁨"}
SOURCE = "서울시 실시간 도시데이터 (올림픽공원), 원자료 한국환경공단 에어코리아"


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
        return None   # '-' (점검 중) 등


def build():
    d = json.loads(CITYDATA.read_text(encoding="utf-8"))
    if d.get("sample") or d.get("stale"):
        raise RuntimeError("citydata.json 이 샘플이거나 오래된 값입니다.")
    w = d.get("weather") or {}
    pm10, pm25 = num(w.get("pm10")), num(w.get("pm25"))
    if pm10 is None and pm25 is None:
        raise RuntimeError("citydata.json 에 미세먼지 값이 없습니다.")
    g10, g25 = grade(pm10, PM10_CUT), grade(pm25, PM25_CUT)
    return {
        "_설명": "scripts/update_air.py 가 서울시 실시간 도시데이터(올림픽공원, docs/data/citydata.json)의 미세먼지 값으로 "
                 "자동 생성. 등급은 환경부 기준으로 계산 (1 좋음, 2 보통, 3 나쁨, 4 매우나쁨). fetched_at 은 서울시 자료 시각(KST).",
        "sample": False,
        "source": SOURCE,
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
        "측정시각": out["fetched_at"], "위치": out["station"],
        "미세먼지_PM10": out["pm10"], "PM10_등급": GRADE_KO.get(out["pm10_grade"], ""),
        "초미세먼지_PM25": out["pm25"], "PM25_등급": GRADE_KO.get(out["pm25_grade"], ""),
        "종합등급": GRADE_KO.get(out["grade"], ""), "출처": out["source"],
    }])
    print("결과 CSV 저장: data/03_날씨/processed/air_now.csv")


def main():
    try:
        out = build()
    except Exception as e:  # noqa: BLE001  실패해도 기존 파일은 그대로
        sys.exit(f"미세먼지 만들기 실패, 기존 air.json 유지: {e}")
    OUT.write_text(json.dumps(out, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print(f"저장: {out['fetched_at']} 올림픽공원 PM10 {out['pm10']}, PM2.5 {out['pm25']} -> {GRADE_KO[out['grade']]}")
    save_csv(out)


if __name__ == "__main__":
    main()
