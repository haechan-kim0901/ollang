"""
11번 서울 실시간 도시데이터(올림픽공원) → 웹 화면이 읽는 JSON 2개 + 팀 확인용 CSV

get_olympic_park_status()를 한 번 불러서 아래 파일을 만들어요.
  docs/data/crowd.json      대시보드 '주변 인구 밀집도' 카드가 읽는 파일 (화면이 기대하는 형식 그대로)
  docs/data/citydata.json   지하철·버스·도로 통제/재난문자 등 전체 결과 (대중교통 카드용)
  data/08_인구밀집도/processed/crowd_now.csv, crowd_forecast.csv   팀 확인용 (엑셀에서 바로 열림)

웹페이지는 인증키 없이 이 파일만 읽어요.
GitHub Actions(.github/workflows/update-crowd.yml)가 15분마다 이 파일을 실행해요.

실행:  python scripts/export_citydata.py                         (저장소 맨 위 폴더에서)
       CITYDATA_USE_SAMPLE=1 python scripts/export_citydata.py   (키 없이 샘플로 연습)

인증키(SEOUL_API_KEY)가 없으면 아무것도 바꾸지 않고 정상 종료해요 (화면은 샘플 값 그대로).
API가 실패하면 기존 파일을 그대로 두고 오류로 끝나요 (Actions에서 빨간불).
"""
import argparse, csv, json, os, sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))   # 같은 폴더의 citydata.py를 찾게 함
import citydata
from citydata import get_olympic_park_status

CROWD_LEVELS = ["여유", "보통", "약간 붐빔", "붐빔"]   # docs/index.html의 CROWD_LEVELS와 같은 순서
FORECAST_MAX = 12


def hm(t):
    """'2026-11-29 17:00' → '17:00' (화면의 예측 막대 라벨 형식)"""
    return str(t)[-5:] if t else ""


def to_crowd_json(status):
    """citydata.py의 crowd → 화면(docs/index.html)이 읽는 crowd.json 형식"""
    c = status.get("crowd") or {}
    lvl = c.get("level") or ""
    return {
        "_설명": "scripts/export_citydata.py 가 서울시 실시간 도시데이터(citydata, 올림픽공원 POI127)의 인구 항목으로 "
                 "자동 생성 (GitHub Actions 15분마다). fetched_at 은 서울시 자료 기준 시각(KST).",
        "sample": bool(citydata.USE_SAMPLE),
        "area": (status.get("area") or {}).get("name") or "올림픽공원",
        "fetched_at": c.get("time") or status.get("updated_at") or "",
        "level": lvl,
        "level_idx": CROWD_LEVELS.index(lvl) if lvl in CROWD_LEVELS else None,
        "message": c.get("message") or "",
        "min": c.get("population_min"),
        "max": c.get("population_max"),
        "forecast": [{"time": hm(f.get("time")), "level": f.get("level") or "",
                      "min": f.get("population_min"), "max": f.get("population_max")}
                     for f in (c.get("forecast") or [])][:FORECAST_MAX],
    }


def write_json(path, obj):
    """다 쓴 뒤에 바꿔치기 → 중간에 끊겨도 기존 파일이 깨지지 않음"""
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=1)
        f.write("\n")
    os.replace(tmp, path)


def write_csv(path, rows, columns):
    """팀 약속: UTF-8 BOM (엑셀에서 한글 안 깨짐)"""
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    with open(path, "w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=columns, extrasaction="ignore")
        w.writeheader()
        for r in rows:
            w.writerow({k: ("" if r.get(k) is None else r.get(k)) for k in columns})


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="docs/data/citydata.json", help="전체 결과 (대중교통 카드용)")
    ap.add_argument("--crowd-out", default="docs/data/crowd.json", help="인구 밀집도 카드용")
    ap.add_argument("--csv-dir", default="data/08_인구밀집도/processed", help="팀 확인용 CSV 폴더")
    args = ap.parse_args()

    if not citydata.USE_SAMPLE and not citydata.SEOUL_API_KEY:
        print("SEOUL_API_KEY 가 없어 건너뜁니다. 저장소 Settings > Secrets and variables > Actions 에 "
              "서울 열린데이터광장 인증키를 등록하면 실제 값으로 바뀝니다.")
        return 0

    status = get_olympic_park_status(force=True)

    # 실패하면 기존 파일을 덮어쓰지 않음 (좋은 데이터를 빈 데이터로 바꾸지 않기 위해)
    if status.get("error"):
        print("⚠️ 실패해서 기존 파일을 그대로 둬요:", status["error"])
        if not os.path.exists(args.out):          # 처음 실행이면 오류 내용만 담은 파일을 남김
            write_json(args.out, status)
        return 1

    crowd = to_crowd_json(status)
    write_json(args.out, status)
    write_json(args.crowd_out, crowd)
    write_csv(os.path.join(args.csv_dir, "crowd_now.csv"),
              [{"기준시각": crowd["fetched_at"], "장소": crowd["area"], "혼잡도": crowd["level"],
                "최소인구": crowd["min"], "최대인구": crowd["max"], "안내": crowd["message"]}],
              ["기준시각", "장소", "혼잡도", "최소인구", "최대인구", "안내"])
    write_csv(os.path.join(args.csv_dir, "crowd_forecast.csv"),
              [{"예측시각": f["time"], "혼잡도": f["level"], "최소인구": f["min"], "최대인구": f["max"]}
               for f in crowd["forecast"]],
              ["예측시각", "혼잡도", "최소인구", "최대인구"])

    print(f"저장: {args.out}, {args.crowd_out}")
    print(f"  혼잡도 {crowd['level']} ({crowd['fetched_at']} 기준, {crowd['min']}~{crowd['max']}명), "
          f"예측 {len(crowd['forecast'])}개, 역 {len(status['subway'])}곳, "
          f"정류장 {len(status['bus']['stops'])}곳, 행사 {len(status['events'])}개")
    if status.get("parse_errors"):
        print("  ⚠️ 일부 항목 정리 실패:", status["parse_errors"])
    return 0


if __name__ == "__main__":
    sys.exit(main())
