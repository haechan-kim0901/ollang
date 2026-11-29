# -*- coding: utf-8 -*-
"""주차 혼잡 예측(scripts/parking_predict.py) 결과를 앱이 읽는 docs/data/parking_live.json 으로 저장.

GitHub Actions 가 30분마다 실행합니다 (.github/workflows/update-parking.yml).
  1. 실시간 3문권역(동2+남2+북2) 합계를 받을 수 있으면 받음 (환경변수 PARKING_LIVE_URL, 없으면 건너뜀)
  2. parking_predict.predict() 로 지금부터 24시간을 10분 간격으로 예측
     (실시간 값이 있으면 그 값에서 출발, 없으면 2025년 이용 패턴 + 공연 일정만으로 예측)
  3. 앱용 형식으로 저장. 앱은 현재 시각에 가장 가까운 지점을 골라 보여 줌
     → Actions 가 몇 번 늦어져도 24시간 안이면 화면에 맞는 시각의 값이 나옴

문별 값은 parking_predict 의 문별 비중으로 나눈 '추정값'.
문별 공식 용량이 없어서, 문별 등급은 3문권역 기준(혼잡 1300, 만차 1900)을 문별 평균 비중만큼 나눈 값으로 매김.

실행: python scripts/build_parking_live.py
      실시간 값을 직접 넣을 때: PARKING_LIVE_USED=1026 python scripts/build_parking_live.py
"""
import json
import os
import sys
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import parking_predict as pp  # noqa: E402

OUT = HERE.parent / "docs" / "data" / "parking_live.json"
HORIZON_H = 24
STEP_MIN = 10
LEVEL_KEY = {"원활": "ok", "혼잡": "warn", "만차": "bad"}


def fetch_live():
    """실시간 3문권역 합계. PARKING_LIVE_USED(숫자) 또는 PARKING_LIVE_URL(JSON 응답에 parking_sum)이 있을 때만."""
    v = pp._num(os.environ.get("PARKING_LIVE_USED"))
    if v is not None:
        return v
    url = os.environ.get("PARKING_LIVE_URL")
    if not url:
        return None
    try:
        with urllib.request.urlopen(url, timeout=20) as r:
            d = json.loads(r.read().decode("utf-8"))
        if isinstance(d, list) and d:
            d = d[0]
        return pp._num(d.get("parking_sum")) if isinstance(d, dict) else None
    except Exception as e:  # 실시간 실패해도 과거 패턴 예측은 계속
        print("실시간 값 받기 실패, 과거 패턴만 씀:", e)
        return None


def main():
    live = fetch_live()
    res = pp.predict(live, horizon_h=HORIZON_H, step_min=STEP_MIN)
    thr = {g: [round(pp.THR[0] * pp.GATE_SHARE[g]), round(pp.THR[1] * pp.GATE_SHARE[g])] for g in pp.GATES}
    out = {
        "updated_at": res["as_of"],
        "mode": res["mode"],                       # anchored = 실시간 값 반영 / baseline_only = 과거 패턴만
        "live_used": None if res["live"] is None else res["live"]["used"],
        "official_cap": pp.OFFICIAL_CAP,           # 3문권역 공식 안내 용량
        "thresholds": list(pp.THR),                # 3문권역 혼잡/만차 시작
        "gate_thresholds": thr,                    # 문별 혼잡/만차 시작 (평균 비중으로 나눈 값)
        "gates": pp.GATES,
        "points": [{
            "t": p["time"][:16],
            "e": p["expected"], "lo": p["low"], "hi": p["high"],
            "lv": LEVEL_KEY[p["level"]],
            "g": [p["gates_estimate"][g] for g in pp.GATES],
        } for p in res["points"]],
        "notice": res["notice"],
    }
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(out, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    p0 = out["points"][0]
    print(f"✔ {OUT} ({res['mode']}, {len(out['points'])}개 지점) 지금 {p0['e']}대 {p0['lv']} 문별 {p0['g']}")


if __name__ == "__main__":
    main()
