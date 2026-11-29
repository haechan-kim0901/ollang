# -*- coding: utf-8 -*-
"""
올림픽공원 시간대별 평균 입차 대수 (공연일 vs 비공연일)

하는 일
  1. 원본 입출차 page_*.csv 전부 읽기 (DESCRIPTION 안의 입구·입차시간 추출)
  2. 정리: 날짜 오류, 결측, 중복, 다른 연도, 데이터가 빈 달 제거
  3. 날짜마다 '공연일 / 비공연 휴일 / 비공연 평일' 구분
     (공연 일정은 저장소의 05_주차장공연일정_날짜.csv 중 최신 파일 사용)
  4. 날짜 × 시간(0~23시) 입차 대수 표를 만든 뒤, 구분별 평균
  5. 저장
     - docs/data/parking_entry.json  : 앱 그래프가 읽는 파일 (기존 형식 그대로 + 추가 정보)
     - parking_entry_hourly.csv       : 0~23시 전체 표 (엑셀 확인용)
     - parking_entry_hourly.png       : 확인용 그래프

사용 (Colab)
  1) 드라이브 연결:  from google.colab import drive; drive.mount('/content/drive')
  2) 아래 RAW_DIR 를 parking_raw_10000 폴더 경로로 바꾸고, 이 파일 전체를 셀에 붙여 넣고 실행
     (공연 일정 05_주차장공연일정_날짜.csv 는 현재 폴더에 없으면 GitHub 에서 자동으로 받음)
  3) 만들어진 parking_entry.json 을 GitHub docs/data/ 에 올린다

주의
  · 원본에 입차 기록이 하나도 없는 날은 '차가 0대'가 아니라 '데이터 없음'으로 보고 뺍니다.
  · 2025년 8·9·12월은 데이터가 비거나 모자라서 기본으로 제외합니다(EXCLUDE_MONTHS).
"""
import os
import sys
import glob
import json
from datetime import datetime

import numpy as np
import pandas as pd

try:
    import holidays
except ImportError:
    import subprocess
    subprocess.check_call([sys.executable, "-m", "pip", "install", "-q", "holidays"])
    import holidays

# ───────────────────── 설정 (여기만 바꾸면 됨) ─────────────────────
# 원본 폴더: 드라이브 parking_backup/parking_raw_10000 (page_000001.csv ~ page_000242.csv)
#   Colab 예) from google.colab import drive; drive.mount('/content/drive')
#            RAW_DIR = "/content/drive/MyDrive/parking_backup/parking_raw_10000"
RAW_DIR = "/content/drive/MyDrive/parking_backup/parking_raw_10000"

# 터미널에서 'python parking_entry_hourly.py 폴더경로' 로 실행할 때만 인자를 씀
# (Colab/주피터는 '-f 커널파일' 인자가 자동으로 붙으므로 무시)
if len(sys.argv) > 1 and not sys.argv[1].startswith("-") and os.path.isdir(sys.argv[1]):
    RAW_DIR = sys.argv[1]
YEAR = 2025
EXCLUDE_MONTHS = [8, 9, 12]       # 데이터가 비거나 모자란 달 (예측설정 json 의 valid_data_months_2025 와 같게)
ZONES = None                      # 특정 구역만: ["동2문", "남2문", "북2문"] / 전체: None
APP_HOURS = list(range(10, 23))   # 앱 그래프에 보여줄 시간 (10~22시)
NORMAL_GROUP = "비공연 휴일"        # 앱 그래프의 '평소' 비교 대상: "비공연 휴일" 또는 "비공연 평일"

# 저장소 경로 (scripts/ 안에서 실행하면 자동, Colab 이면 현재 폴더)
HERE = os.path.dirname(os.path.abspath(__file__)) if "__file__" in globals() else os.getcwd()
REPO = os.path.dirname(HERE) if os.path.basename(HERE) == "scripts" else HERE
SCHEDULE_DIR = os.path.join(REPO, "data", "05_주차장", "processed")
APP_JSON = os.path.join(REPO, "docs", "data", "parking_entry.json") if os.path.isdir(os.path.join(REPO, "docs", "data")) else "parking_entry.json"
GROUPS = ["공연일", "비공연 휴일", "비공연 평일"]


# ───────────────────── 1. 읽기 ─────────────────────
FMT = "%Y-%m-%d %H:%M:%S"


def parse_page(path):
    """page_*.csv 하나: DESCRIPTION 글자 안의 '입구:…, 입차시간:…' 을 꺼낸다"""
    t = pd.read_csv(path, encoding="utf-8-sig", usecols=["LOCAL_ID", "DESCRIPTION"], dtype=str)
    d = t["DESCRIPTION"].fillna("")
    gate = d.str.extract(r"입구:([^,]*)")[0].str.strip()
    return pd.DataFrame({
        "LOCAL_ID": t["LOCAL_ID"],
        # 구역 이름 정리: '동2문입구#1 CMB' → '동2문'
        "zone": gate.str.replace(r"(입구|출구).*$", "", regex=True).str.replace("CMB", "", regex=False).str.strip(),
        "datetime": pd.to_datetime(d.str.extract(r"입차시간:([^,]*)")[0], format=FMT, errors="coerce"),
    })


DRIVE_ROOT = "/content/drive"


def find_raw_dir(raw_dir):
    """RAW_DIR 에 page_*.csv 가 없으면: Colab 드라이브 연결 → 드라이브 전체에서 parking_raw_10000 폴더 찾기"""
    if glob.glob(os.path.join(raw_dir, "page_*.csv")):
        return raw_dir
    # 1) Colab 인데 드라이브가 아직 연결 안 됐으면 연결
    if raw_dir.startswith(DRIVE_ROOT) and not os.path.isdir(os.path.join(DRIVE_ROOT, "MyDrive")):
        try:
            from google.colab import drive
            print("드라이브가 연결되어 있지 않아 연결합니다 (팝업에서 hd80882222@gmail.com 계정 선택)…")
            drive.mount(DRIVE_ROOT)
        except ImportError:
            pass
        if glob.glob(os.path.join(raw_dir, "page_*.csv")):
            return raw_dir
    # 2) 같은 이름 폴더를 드라이브(또는 현재 폴더)에서 찾기
    name = os.path.basename(raw_dir.rstrip("/")) or "parking_raw_10000"
    roots = [r for r in [os.path.join(DRIVE_ROOT, "MyDrive"), DRIVE_ROOT, os.getcwd()] if os.path.isdir(r)]
    for root in roots:
        for cur, dirs, _ in os.walk(root):
            if cur[len(root):].count(os.sep) >= 4:      # 너무 깊이는 안 봄
                dirs[:] = []
                continue
            dirs[:] = [d for d in dirs if not d.startswith(".")]
            if name in dirs and glob.glob(os.path.join(cur, name, "page_*.csv")):
                found = os.path.join(cur, name)
                print(f"RAW_DIR 를 찾았습니다: {found}")
                return found
    # 3) 못 찾으면 원인을 알 수 있게 보여 주기
    my = os.path.join(DRIVE_ROOT, "MyDrive")
    hint = (f"내 드라이브 맨 위 폴더: {sorted(os.listdir(my))[:30]}" if os.path.isdir(my)
            else "드라이브가 연결되어 있지 않습니다: from google.colab import drive; drive.mount('/content/drive')")
    raise FileNotFoundError(
        f"'{raw_dir}' 에 page_*.csv 가 없고, 드라이브에서도 '{name}' 폴더를 못 찾았습니다.\n"
        f"  · 드라이브 연결 때 page 파일이 있는 계정(hd80882222@gmail.com)을 골랐는지 확인하세요.\n"
        f"  · 왼쪽 📁 창에서 폴더를 우클릭 → '경로 복사' 한 값을 RAW_DIR 에 넣으세요.\n  · {hint}")


def load_entries(raw_dir):
    raw_dir = find_raw_dir(raw_dir)
    files = sorted(glob.glob(os.path.join(raw_dir, "page_*.csv")))
    print(f"✔ {raw_dir}: page 파일 {len(files)}개 읽는 중…")
    df = pd.concat((parse_page(f) for f in files), ignore_index=True)

    log = [("원본", len(df))]
    df = df.dropna(subset=["datetime"]);                     log.append(("입차시간 오류·결측 제거", len(df)))
    df = df.drop_duplicates(subset=["LOCAL_ID"]) if df["LOCAL_ID"].notna().all() else df.drop_duplicates()
    log.append(("중복(같은 LOCAL_ID) 제거", len(df)))
    df = df[df["datetime"].dt.year == YEAR];                 log.append((f"{YEAR}년만", len(df)))
    df = df[~df["datetime"].dt.month.isin(EXCLUDE_MONTHS)];  log.append((f"{EXCLUDE_MONTHS}월 제외", len(df)))
    if ZONES:
        df = df[df["zone"].isin(ZONES)];                     log.append((f"{ZONES}만", len(df)))
    for step, n in log:
        print(f"  {step:<20} {n:>10,}행")
    print("  구역별 입차:", df["zone"].value_counts().head(10).to_dict())
    if df.empty:
        raise ValueError("정리 후 남은 행이 없습니다. YEAR, EXCLUDE_MONTHS, ZONES 설정을 확인하세요.")
    df["date"] = df["datetime"].dt.normalize()
    df["hour"] = df["datetime"].dt.hour
    return df, log


# ───────────────────── 2. 날짜 구분 ─────────────────────
# 공연 일정 파일이 내 컴퓨터/Colab 에 없으면 팀 GitHub 저장소(승우 브랜치)에서 바로 읽음
SCHEDULE_URL = ("https://raw.githubusercontent.com/haechan-kim0901/olpark-onestop-guide/"
                "%EC%8A%B9%EC%9A%B0/data/05_%EC%A3%BC%EC%B0%A8%EC%9E%A5/processed/"
                "05_%EC%A3%BC%EC%B0%A8%EC%9E%A5%EA%B3%B5%EC%97%B0%EC%9D%BC%EC%A0%95_20261127.csv")


def load_schedule():
    files = sorted(glob.glob(os.path.join(SCHEDULE_DIR, "05_주차장공연일정_*.csv")) +
                   glob.glob("05_주차장공연일정_*.csv"), key=os.path.basename)
    if files:
        src, name = files[-1], os.path.basename(files[-1])
    else:
        src, name = SCHEDULE_URL, "05_주차장공연일정_20261127.csv (GitHub에서 받음)"
    try:
        sch = pd.read_csv(src, encoding="utf-8-sig")
    except Exception as e:
        raise FileNotFoundError(
            "공연 일정 파일을 못 읽었습니다. GitHub 저장소 data/05_주차장/processed/ 의 "
            f"05_주차장공연일정_20261127.csv 를 받아 Colab 왼쪽 📁 에 올려 주세요. (원인: {e})")
    need = {"date", "title", "venue", "grp"}
    if not need <= set(sch.columns):
        raise KeyError(f"공연 일정 파일에 {sorted(need - set(sch.columns))} 컬럼이 없습니다: {list(sch.columns)}")
    sch["date"] = pd.to_datetime(sch["date"], errors="coerce").dt.normalize()
    print(f"✔ 공연 일정 {name} → {len(sch)}건")
    return sch.dropna(subset=["date"])


def classify_days(park, sch):
    kr_hol = holidays.KR(years=[YEAR])
    days = pd.DataFrame({"date": sorted(park["date"].unique())})
    by_day = sch.groupby("date").agg(공연수=("title", "size"),
                                     공연장=("venue", lambda s: ", ".join(sorted(set(s)))),
                                     대형=("grp", lambda s: (s == "대형").any()))
    days = days.merge(by_day, left_on="date", right_index=True, how="left")
    days["공연수"] = days["공연수"].fillna(0).astype(int)
    days["대형"] = days["대형"].astype("boolean").fillna(False).astype(bool)
    days["휴일"] = (days["date"].dt.dayofweek >= 5) | days["date"].isin([pd.Timestamp(d) for d in kr_hol])
    days["구분"] = np.where(days["공연수"] > 0, "공연일",
                    np.where(days["휴일"], "비공연 휴일", "비공연 평일"))
    return days


# ───────────────────── 3. 시간대별 평균 ─────────────────────
def hourly_average(park, days):
    table = (park.groupby(["date", "hour"]).size().unstack(fill_value=0)
                 .reindex(columns=range(24), fill_value=0))
    out, counts = {}, {}
    for g in GROUPS:
        idx = days.loc[days["구분"] == g, "date"]
        counts[g] = len(idx)
        out[g] = table.loc[idx].mean() if len(idx) else pd.Series(np.nan, index=range(24))
    idx_big = days.loc[days["대형"], "date"]
    counts["대형 공연일"] = len(idx_big)
    out["대형 공연일"] = table.loc[idx_big].mean() if len(idx_big) else pd.Series(np.nan, index=range(24))
    res = pd.DataFrame(out).round(0)
    res.index.name = "시간"
    return res, counts


def to_int_list(s):
    return [int(v) if pd.notna(v) else 0 for v in s]


# ───────────────────── 4. 저장 ─────────────────────
def save(res, counts, log):
    hourly = res.copy()
    hourly["공연일/평소(배)"] = (res["공연일"] / res[NORMAL_GROUP].replace(0, np.nan)).round(1)
    hourly.reset_index().to_csv("parking_entry_hourly.csv", index=False, encoding="utf-8-sig")

    app = {
        "hours": APP_HOURS,
        "entry_show": to_int_list(res.loc[APP_HOURS, "공연일"]),
        "entry_norm": to_int_list(res.loc[APP_HOURS, NORMAL_GROUP]),
        "entry_big_show": to_int_list(res.loc[APP_HOURS, "대형 공연일"]),
        "entry_weekday": to_int_list(res.loc[APP_HOURS, "비공연 평일"]),
        "meta": {
            "year": YEAR,
            "excluded_months": EXCLUDE_MONTHS,
            "show_days": counts["공연일"],
            "big_show_days": counts["대형 공연일"],
            "normal_days": counts[NORMAL_GROUP],
            "weekday_days": counts["비공연 평일"],
            "normal_group": NORMAL_GROUP,
            "normal_weekend_only": NORMAL_GROUP == "비공연 휴일",
            "zones": ZONES or "전체",
            "rows_used": int(log[-1][1]),
            "sample_data": False,
            "created_at": datetime.now().strftime("%Y-%m-%d %H:%M"),
        },
    }
    with open(APP_JSON, "w", encoding="utf-8") as f:
        json.dump(app, f, ensure_ascii=False, indent=2)
    print(f"✔ 저장: {APP_JSON}, parking_entry_hourly.csv")

    try:
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
        fig, ax = plt.subplots(figsize=(10, 4))
        labels = {"공연일": "Show day", "대형 공연일": "Big show day",
                  "비공연 휴일": "No show (weekend/holiday)", "비공연 평일": "No show (weekday)"}
        colors = {"공연일": "#0f4c5c", "대형 공연일": "#e8a33a", "비공연 휴일": "#5fb3c6", "비공연 평일": "#b9c7cc"}
        for g in ["대형 공연일", "공연일", "비공연 휴일", "비공연 평일"]:
            ax.plot(res.index, res[g], marker="o", ms=3, label=f"{labels[g]} ({counts[g]}d)", color=colors[g])
        ax.set_xticks(range(24)); ax.set_xlabel("Hour"); ax.set_ylabel("Avg cars entering / hour")
        ax.set_title(f"Olympic Park parking entries by hour ({YEAR})"); ax.legend(); ax.grid(alpha=.3)
        plt.tight_layout(); plt.savefig("parking_entry_hourly.png", dpi=120)
        print("✔ 저장: parking_entry_hourly.png")
    except Exception as e:  # 그래프는 실패해도 결과 파일은 이미 저장됨
        print("그래프 생략:", e)


def main():
    park, log = load_entries(RAW_DIR)
    days = classify_days(park, load_schedule())
    print("날짜 구분:", days["구분"].value_counts().to_dict(), "| 대형 공연일", int(days["대형"].sum()))
    res, counts = hourly_average(park, days)
    print("\n시간대별 평균 입차 (대/시간)")
    print(res.astype("Int64").to_string())
    for g, n in counts.items():
        if n == 0:
            print(f"⚠ '{g}' 에 해당하는 날이 없습니다 → 그 값은 0으로 저장됩니다.")
    if counts["공연일"] and res["공연일"].notna().any():
        peak = int(res["공연일"].idxmax())
        norm = res.loc[peak, NORMAL_GROUP]
        print(f"\n공연일 최대: {peak}시 평균 {int(res.loc[peak, '공연일'])}대 "
              f"(같은 시간 {NORMAL_GROUP} {'없음' if pd.isna(norm) else f'{int(norm)}대'})")
    save(res, counts, log)
    return res


if __name__ == "__main__":
    main()
