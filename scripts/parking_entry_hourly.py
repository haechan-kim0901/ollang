# -*- coding: utf-8 -*-
"""
올림픽공원 시간대별 평균 입차 대수 (공연일 / 공연 없는 날, 평일·휴일 따로)  — v3
  v3: 앱 그래프용 '공연 있는 휴일(show_off) / 공연 있는 평일(show_wd)' 추가

왜 이렇게 계산하나 (2025 원본 2,411,225건을 직접 점검한 결과)
  · 8·9월: 날마다 기록은 있지만 하루 약 2,100건으로 평소(약 9,600건)의 22%뿐 → 일부만 뽑힌 표본이라 통째로 뺌
  · 11·12월: API 가 달마다 65,534건에서 잘라서 1~6일만 온전, 7일은 중간에 끊김 → 끊긴 날은 뺌
  · 각 달 마지막 날은 API 에 없음 (있는 날만 씀)
  · 설·추석 연휴는 평소보다 60~70% 적음 → '명절'로 따로 빼서 비교에 안 씀
  · 2025년 주말은 거의 다 공연이 있어서 '공연 없는 휴일'은 7일뿐(그중 주말은 1월 4·5일 이틀)
    → 공연 효과는 '같은 요일유형끼리'만 비교한다: 평일은 공연 평일 vs 공연 없는 평일
    → 휴일은 공연일 패턴만 믿을 만하고, 공연 없는 휴일 값은 표본이 적다고 표시한다
  · 평균마다 며칠 기준인지(n)와 90% 신뢰구간(부트스트랩)을 같이 저장한다

하는 일
  1. 원본 page_*.csv 전부 읽기 (DESCRIPTION 안의 입구·입차시간 추출, LOCAL_ID 로 중복 제거)
  2. 날짜별 품질 점검: 표본만 있는 달, 중간에 끊긴 날, 명절 → 제외 (이유를 표로 저장)
  3. 공연 일정과 맞춰 날짜 구분: 대형 공연일(KSPO DOME) / 중소형 공연일 / 공연 없는 날 × 휴일·평일
  4. 구분별 시간대(0~23시) 평균 입차, 중앙값, 90% 신뢰구간, 날 수
  5. 대형 공연일은 '공연 시작 몇 시간 전'에 차가 몰리는지도 계산
  6. 저장
     - docs/data/parking_entry.json      : 앱 그래프용 (옛 형식 hours/entry_show/entry_norm 도 유지)
     - data/05_주차장/processed/ (저장소 밖이면 현재 폴더)
       05_주차장시간대별입차_날짜.csv      : 구분 × 시간 표 (평균, 중앙값, 신뢰구간, 날 수)
       05_주차장입차날짜구분_날짜.csv      : 날짜마다 구분, 하루 입차, 사용 여부와 제외 이유
     - 현재 폴더 (확인용, 저장소에 안 올림)
       05_주차장공연시작기준입차_날짜.csv  : 대형 공연 시작 시각 기준 시간대별 평균
       05_주차장시간대별입차_날짜.png      : 평일·휴일 비교 그래프

사용
  Colab: from google.colab import drive; drive.mount('/content/drive') 후 이 파일 전체를 셀에 붙여 넣고 실행
         (RAW_DIR 은 아래 기본값, 공연 일정은 현재 폴더에 없으면 GitHub 에서 자동으로 받음)
  터미널: python scripts/parking_entry_hourly.py <page_*.csv 폴더>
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
RAW_DIR = "/content/drive/MyDrive/parking_backup/parking_raw_10000"
# 터미널에서 'python parking_entry_hourly.py 폴더경로' 로 실행할 때만 인자를 씀 (Colab 의 '-f 커널파일' 인자는 무시)
if len(sys.argv) > 1 and not sys.argv[1].startswith("-") and os.path.isdir(sys.argv[1]):
    RAW_DIR = sys.argv[1]

YEAR = 2025
ZONES = ["동2문", "남2문", "북2문"]   # 앱의 주차장 3곳(3문권역). 전체 입구: None
APP_HOURS = list(range(10, 23))       # 앱 그래프에 보여줄 시간 (10~22시)
SAMPLE_MONTH_RATIO = 0.4              # 한 달의 하루 입차 중앙값이 1년 중앙값의 40% 미만이면 '일부만 뽑힌 달'로 보고 뺌
CUT_HOUR = 22                         # 그날 마지막 입차가 22시 전이면 '중간에 끊긴 날'로 보고 뺌
N_BOOT = 1000                         # 신뢰구간 계산 반복 횟수
SMALL_N = 10                          # 날 수가 이보다 적으면 '참고용' 표시
# 설·추석 연휴 (공휴일 앞뒤 주말 포함). 평소보다 훨씬 적어서 비교에서 뺌
MYEONGJEOL = ["2025-01-25", "2025-01-26", "2025-01-27", "2025-01-28", "2025-01-29", "2025-01-30",
              "2025-10-03", "2025-10-04", "2025-10-05", "2025-10-06", "2025-10-07", "2025-10-08", "2025-10-09"]
BIG_VENUES = ["KSPO_DOME"]            # 대형 공연장 (공연 일정의 venue 값)

# 공연 일정 파일이 현재 폴더/저장소에 없으면 팀 GitHub 저장소(승우 브랜치)에서 바로 읽음
SCHEDULE_URL = ("https://raw.githubusercontent.com/haechan-kim0901/olpark-onestop-guide/"
                "%EC%8A%B9%EC%9A%B0/data/05_%EC%A3%BC%EC%B0%A8%EC%9E%A5/processed/"
                "05_%EC%A3%BC%EC%B0%A8%EC%9E%A5%EA%B3%B5%EC%97%B0%EC%9D%BC%EC%A0%95_20261127.csv")

HERE = os.path.dirname(os.path.abspath(__file__)) if "__file__" in globals() else os.getcwd()
REPO = os.path.dirname(HERE) if os.path.basename(HERE) == "scripts" else HERE
SCHEDULE_DIR = os.path.join(REPO, "data", "05_주차장", "processed")
APP_JSON = (os.path.join(REPO, "docs", "data", "parking_entry.json")
            if os.path.isdir(os.path.join(REPO, "docs", "data")) else "parking_entry.json")
# 결과 표(csv, png)는 저장소 안이면 data/05_주차장/processed/, 아니면 현재 폴더에 '번호_데이터명_날짜' 이름으로 저장
OUT_DIR = SCHEDULE_DIR if os.path.isdir(SCHEDULE_DIR) else os.getcwd()
STAMP = datetime.now().strftime("%Y%m%d")
OUT_HOURLY = os.path.join(OUT_DIR, f"05_주차장시간대별입차_{STAMP}.csv")
OUT_DAYS = os.path.join(OUT_DIR, f"05_주차장입차날짜구분_{STAMP}.csv")
# 확인용 파일(공연 시작 기준 표, 그래프)은 저장소에 올리지 않도록 현재 폴더에 저장
OUT_START = os.path.join(os.getcwd(), f"05_주차장공연시작기준입차_{STAMP}.csv")
OUT_PNG = os.path.join(os.getcwd(), f"05_주차장시간대별입차_{STAMP}.png")
DRIVE_ROOT = "/content/drive"
FMT = "%Y-%m-%d %H:%M:%S"

# 결과 구분 (앱이 쓰는 키 → 이름)
GROUPS = {
    "big_off":    "대형 공연 휴일",
    "big_wd":     "대형 공연 평일",
    "mid":        "중소형 공연일",
    "noshow_off": "공연 없는 휴일",
    "noshow_wd":  "공연 없는 평일",
    # 앱 그래프용: 공연장 크기와 관계없이 '공연이 있는 날' 전체를 휴일/평일로 나눈 평균
    "show_off":   "공연 있는 휴일",
    "show_wd":    "공연 있는 평일",
}


def group_index(used, key):
    """구분 key 에 해당하는 날짜. show_off/show_wd 는 대형+중소형 공연일을 휴일/평일로 나눔"""
    if key in ("show_off", "show_wd"):
        off = used["휴일"] if key == "show_off" else ~used["휴일"]
        return used.index[(used["공연"] != "없음") & off]
    return used.index[used["구분"] == key]


# ───────────────────── 1. 원본 읽기 ─────────────────────
def find_raw_dir(raw_dir):
    """RAW_DIR 에 page_*.csv 가 없으면: Colab 드라이브 연결 → 드라이브에서 같은 이름 폴더 찾기"""
    if glob.glob(os.path.join(raw_dir, "page_*.csv")):
        return raw_dir
    if raw_dir.startswith(DRIVE_ROOT) and not os.path.isdir(os.path.join(DRIVE_ROOT, "MyDrive")):
        try:
            from google.colab import drive
            print("드라이브가 연결되어 있지 않아 연결합니다 (팝업에서 page 파일이 있는 계정 선택)…")
            drive.mount(DRIVE_ROOT)
        except ImportError:
            pass
        if glob.glob(os.path.join(raw_dir, "page_*.csv")):
            return raw_dir
    name = os.path.basename(raw_dir.rstrip("/")) or "parking_raw_10000"
    roots = [r for r in [os.path.join(DRIVE_ROOT, "MyDrive"), DRIVE_ROOT, os.getcwd()] if os.path.isdir(r)]
    for root in roots:
        for cur, dirs, _ in os.walk(root):
            if cur[len(root):].count(os.sep) >= 4:
                dirs[:] = []
                continue
            dirs[:] = [d for d in dirs if not d.startswith(".")]
            if name in dirs and glob.glob(os.path.join(cur, name, "page_*.csv")):
                found = os.path.join(cur, name)
                print(f"RAW_DIR 를 찾았습니다: {found}")
                return found
    my = os.path.join(DRIVE_ROOT, "MyDrive")
    hint = (f"내 드라이브 맨 위 폴더: {sorted(os.listdir(my))[:30]}" if os.path.isdir(my)
            else "드라이브가 연결되어 있지 않습니다: from google.colab import drive; drive.mount('/content/drive')")
    raise FileNotFoundError(
        f"'{raw_dir}' 에 page_*.csv 가 없고, 드라이브에서도 '{name}' 폴더를 못 찾았습니다.\n"
        f"  · 드라이브 연결 때 page 파일이 있는 계정을 골랐는지 확인하세요.\n"
        f"  · 왼쪽 📁 창에서 폴더를 우클릭 → '경로 복사' 한 값을 RAW_DIR 에 넣으세요.\n  · {hint}")


def parse_page(path):
    t = pd.read_csv(path, encoding="utf-8-sig", usecols=["LOCAL_ID", "DESCRIPTION"], dtype=str)
    d = t["DESCRIPTION"].fillna("")
    gate = d.str.extract(r"입구:([^,]*)")[0].str.strip()
    return pd.DataFrame({
        "LOCAL_ID": t["LOCAL_ID"],
        "zone": gate.str.replace(r"(입구|출구).*$", "", regex=True).str.replace("CMB", "", regex=False).str.strip(),
        "datetime": pd.to_datetime(d.str.extract(r"입차시간:([^,]*)")[0], format=FMT, errors="coerce"),
    })


def load_entries(raw_dir):
    raw_dir = find_raw_dir(raw_dir)
    files = sorted(glob.glob(os.path.join(raw_dir, "page_*.csv")))
    print(f"✔ {raw_dir}: page 파일 {len(files)}개 읽는 중…")
    df = pd.concat((parse_page(f) for f in files), ignore_index=True)
    n0 = len(df)
    df = df.dropna(subset=["datetime"])
    n1 = len(df)
    df = df.drop_duplicates(subset=["LOCAL_ID"]) if df["LOCAL_ID"].notna().all() else df.drop_duplicates()
    n2 = len(df)
    df = df[df["datetime"].dt.year == YEAR].copy()
    print(f"  원본 {n0:,}행 → 입차시간 오류 제거 {n1:,} → 중복 제거 {n2:,} → {YEAR}년 {len(df):,}행")
    if df.empty:
        raise ValueError("남은 행이 없습니다. YEAR 설정을 확인하세요.")
    df["date"] = df["datetime"].dt.normalize()
    df["hour"] = df["datetime"].dt.hour
    return df


# ───────────────────── 2. 날짜 품질 점검 ─────────────────────
def check_days(df):
    """전체 입구 기준으로 날짜마다 온전한지 판단. 반환: 날짜 표(하루입차, 마지막입차, 사용, 제외이유)"""
    day = df.groupby("date").agg(하루입차=("LOCAL_ID", "size"), 마지막입차=("datetime", "max"))
    day["월"] = day.index.month
    overall = day["하루입차"].median()
    month_med = day.groupby("월")["하루입차"].median()
    sample_months = [int(m) for m, v in month_med.items() if v < SAMPLE_MONTH_RATIO * overall]
    last_h = day["마지막입차"].dt.hour + day["마지막입차"].dt.minute / 60
    reason = pd.Series("", index=day.index)
    reason[day["월"].isin(sample_months)] = "일부만 뽑힌 달"
    reason[(reason == "") & (last_h < CUT_HOUR)] = f"{CUT_HOUR}시 전에 끊김"
    reason[(reason == "") & day.index.isin(pd.to_datetime(MYEONGJEOL))] = "명절 연휴"
    day["사용"] = reason == ""
    day["제외이유"] = reason

    rows = []
    for m, g in day.groupby("월"):
        rows.append({"월": m, "입차건수": int(g["하루입차"].sum()), "데이터 있는 날": len(g),
                     "하루 중앙값": int(g["하루입차"].median()), "평균에 쓴 날": int(g["사용"].sum()),
                     "비고": ", ".join(sorted(set(g.loc[~g["사용"], "제외이유"])))})
    print(f"\n[월별 데이터 현황] (1년 하루 입차 중앙값 {int(overall):,}건)")
    print(pd.DataFrame(rows).set_index("월").to_string())
    return day, sample_months


# ───────────────────── 3. 날짜 구분 ─────────────────────
def load_schedule():
    files = sorted(glob.glob(os.path.join(SCHEDULE_DIR, "05_주차장공연일정_*.csv")) +
                   glob.glob("05_주차장공연일정_*.csv"), key=os.path.basename)
    src, name = (files[-1], os.path.basename(files[-1])) if files else \
                (SCHEDULE_URL, "05_주차장공연일정_20261127.csv (GitHub에서 받음)")
    try:
        sch = pd.read_csv(src, encoding="utf-8-sig")
    except Exception as e:
        raise FileNotFoundError("공연 일정 파일을 못 읽었습니다. GitHub data/05_주차장/processed/ 의 "
                                f"05_주차장공연일정_20261127.csv 를 Colab 왼쪽 📁 에 올려 주세요. (원인: {e})")
    need = {"date", "title", "venue", "start_time"}
    if not need <= set(sch.columns):
        raise KeyError(f"공연 일정 파일에 {sorted(need - set(sch.columns))} 컬럼이 없습니다: {list(sch.columns)}")
    sch["date"] = pd.to_datetime(sch["date"], errors="coerce").dt.normalize()
    sch = sch.dropna(subset=["date"])
    print(f"✔ 공연 일정 {name} → {len(sch)}건 ({YEAR}년 {int((sch['date'].dt.year == YEAR).sum())}건)")
    return sch


def classify(day, sch):
    kr = holidays.KR(years=[YEAR])
    big_dates = set(sch.loc[sch["venue"].isin(BIG_VENUES), "date"])
    show_dates = set(sch["date"])
    d = day.copy()
    d["요일"] = d.index.dayofweek.map(dict(enumerate("월화수목금토일")))
    d["휴일"] = (d.index.dayofweek >= 5) | d.index.isin([pd.Timestamp(x) for x in kr])
    d["공연"] = np.where(d.index.isin(list(big_dates)), "대형",
                       np.where(d.index.isin(list(show_dates)), "중소형", "없음"))
    d["구분"] = np.select(
        [d["공연"] == "대형", d["공연"] == "중소형", d["휴일"]],
        [np.where(d["휴일"], "big_off", "big_wd"), "mid", "noshow_off"], "noshow_wd")
    d.loc[d["제외이유"] == "명절 연휴", "구분"] = "myeongjeol"
    d["구분이름"] = d["구분"].map({**GROUPS, "myeongjeol": "명절"})
    used = d[d["사용"]]
    print("\n[평균에 쓴 날 구분]")
    print(pd.Series({name: len(group_index(used, key)) for key, name in GROUPS.items()}).to_string())
    return d


# ───────────────────── 4. 시간대별 평균 + 신뢰구간 ─────────────────────
def hourly_table(df, day):
    x = df if not ZONES else df[df["zone"].isin(ZONES)]
    used = day[day["사용"]]
    return (x[x["date"].isin(used.index)].groupby(["date", "hour"]).size().unstack(fill_value=0)
             .reindex(columns=range(24), fill_value=0).reindex(used.index, fill_value=0))


def summarize(t, day):
    rng = np.random.default_rng(0)
    used = day[day["사용"]]
    rows, series = [], {}
    for key, name in GROUPS.items():
        idx = group_index(used, key)
        m = t.loc[idx].to_numpy(dtype=float)
        n = len(idx)
        mean = m.mean(axis=0) if n else np.full(24, np.nan)
        med = np.median(m, axis=0) if n else np.full(24, np.nan)
        if n >= 2:
            boots = np.stack([m[rng.integers(0, n, n)].mean(axis=0) for _ in range(N_BOOT)])
            lo, hi = np.percentile(boots, 5, axis=0), np.percentile(boots, 95, axis=0)
        else:
            lo = hi = np.full(24, np.nan)
        for h in range(24):
            rows.append({"구분": name, "key": key, "시간": h, "날수": n, "평균": round(float(mean[h]), 1),
                         "중앙값": float(med[h]), "90%구간_하한": round(float(lo[h]), 1),
                         "90%구간_상한": round(float(hi[h]), 1)})
        series[key] = {"label": name, "n": int(n), "small": bool(n < SMALL_N),
                       "mean": [int(round(mean[h])) if n else 0 for h in APP_HOURS],
                       "lo": [int(round(lo[h])) if n >= 2 else None for h in APP_HOURS],
                       "hi": [int(round(hi[h])) if n >= 2 else None for h in APP_HOURS]}
    return pd.DataFrame(rows), series


def start_profile(t, day, sch):
    """대형 공연일: 공연 시작 시각 기준 -7 ~ +3시간 평균 입차 (휴일/평일 따로)"""
    used = day[day["사용"] & day["구분"].isin(["big_off", "big_wd"])]
    st = sch[sch["venue"].isin(BIG_VENUES)].copy()
    st["sh"] = pd.to_numeric(st["start_time"].astype(str).str[:2], errors="coerce")
    first = st.dropna(subset=["sh"]).groupby("date")["sh"].min()
    rows = []
    for d, r in used.iterrows():
        if d not in first.index:
            continue
        for rel in range(-7, 4):
            h = int(first[d]) + rel
            if 0 <= h < 24:
                rows.append({"key": r["구분"], "구분": r["구분이름"], "시작기준": rel, "입차": t.loc[d, h]})
    p = pd.DataFrame(rows)
    if p.empty:
        return p, {}
    prof = p.groupby(["key", "구분", "시작기준"])["입차"].agg(["mean", "size"]).reset_index()
    prof.columns = ["key", "구분", "시작기준(시간)", "평균입차", "날수"]
    prof["평균입차"] = prof["평균입차"].round(1)
    peaks = {k: int(s.loc[s["평균입차"].idxmax(), "시작기준(시간)"]) for k, s in prof.groupby("key")}
    return prof, peaks


# ───────────────────── 5. 저장 ─────────────────────
def save(hourly, series, day, prof, peaks, sample_months):
    hourly.to_csv(OUT_HOURLY, index=False, encoding="utf-8-sig")
    out = day.reset_index().rename(columns={"index": "date"})
    out["date"] = out["date"].dt.strftime("%Y-%m-%d")
    out["마지막입차"] = out["마지막입차"].dt.strftime("%H:%M")
    out[["date", "요일", "휴일", "공연", "구분이름", "하루입차", "마지막입차", "사용", "제외이유"]] \
        .to_csv(OUT_DAYS, index=False, encoding="utf-8-sig")
    if not prof.empty:
        prof.to_csv(OUT_START, index=False, encoding="utf-8-sig")

    def wavg(keys):
        ns = [series[k]["n"] for k in keys]
        if sum(ns) == 0:
            return [0] * len(APP_HOURS)
        return [int(round(sum(series[k]["mean"][i] * series[k]["n"] for k in keys) / sum(ns)))
                for i in range(len(APP_HOURS))]

    used = day[day["사용"]]
    app = {
        # 옛 앱 형식 (그대로 둠): entry_show = 공연일 전체 평균, entry_norm = 공연 없는 휴일 평균
        "hours": APP_HOURS,
        "entry_show": wavg(["big_off", "big_wd", "mid"]),
        "entry_norm": series["noshow_off"]["mean"],
        "entry_big_show": wavg(["big_off", "big_wd"]),
        "entry_weekday": series["noshow_wd"]["mean"],
        # 새 형식: 구분별 평균, 90% 신뢰구간, 날 수
        "series": series,
        "start_peak": peaks,   # 대형 공연: 시작 기준 입차가 가장 많은 시각 (-2 = 시작 2시간 전)
        "meta": {
            "year": YEAR,
            "zones": ZONES or "전체",
            "days_used": int(used.shape[0]),
            "excluded": {r: int(n) for r, n in day.loc[~day["사용"], "제외이유"].value_counts().items()},
            "sample_months_excluded": sample_months,
            "method": "같은 요일유형(평일/휴일)끼리 비교. 일부만 뽑힌 달·끊긴 날·명절 제외. 평균과 90% 부트스트랩 신뢰구간",
            "sample_data": False,
            "created_at": datetime.now().strftime("%Y-%m-%d %H:%M"),
        },
    }
    with open(APP_JSON, "w", encoding="utf-8") as f:
        json.dump(app, f, ensure_ascii=False, indent=2)
    print(f"\n✔ 저장: {APP_JSON}")
    for f in [OUT_HOURLY, OUT_DAYS, OUT_START]:
        print(f"✔ 저장: {f}")

    try:
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
        fig, axes = plt.subplots(1, 2, figsize=(12, 4), sharey=True)
        style = {"big_wd": ("#0f4c5c", "Big show day"), "noshow_wd": ("#9aa9ae", "No show"),
                 "big_off": ("#0f4c5c", "Big show day"), "noshow_off": ("#9aa9ae", "No show")}
        hrs = list(range(24))
        for ax, keys, title in [(axes[0], ["big_wd", "noshow_wd"], "Weekdays"),
                                (axes[1], ["big_off", "noshow_off"], "Weekends / holidays")]:
            for k in keys:
                s = hourly[hourly["key"] == k]
                c, lab = style[k]
                ax.plot(hrs, s["평균"], color=c, marker="o", ms=3, label=f"{lab} (n={int(s['날수'].iloc[0])} days)")
                ax.fill_between(hrs, s["90%구간_하한"], s["90%구간_상한"], color=c, alpha=.15)
            ax.set_title(title); ax.set_xticks(range(0, 24, 2)); ax.grid(alpha=.3); ax.legend(); ax.set_xlabel("Hour")
        axes[0].set_ylabel("Avg cars entering per hour" + (" (3 gates)" if ZONES else ""))
        plt.tight_layout(); plt.savefig(OUT_PNG, dpi=120)
        print(f"✔ 저장: {OUT_PNG}")
    except Exception as e:
        print("그래프 생략:", e)


def main():
    df = load_entries(RAW_DIR)
    day, sample_months = check_days(df)
    sch = load_schedule()
    day = classify(day, sch)
    t = hourly_table(df, day)
    hourly, series = summarize(t, day)
    prof, peaks = start_profile(t, day, sch)

    print("\n[시간대별 평균 입차 (대/시간)" + (f", {'+'.join(ZONES)}" if ZONES else "") + "]")
    wide = hourly.pivot(index="시간", columns="구분", values="평균").reindex(columns=list(GROUPS.values()))
    print(wide.loc[APP_HOURS].round(0).astype("Int64").to_string())
    for s in series.values():
        if s["small"]:
            print(f"⚠ '{s['label']}' 은 {s['n']}일뿐이라 참고용입니다.")
    if peaks:
        print("대형 공연일 입차가 가장 많은 때:",
              {GROUPS[k]: (f"공연 시작 {-v}시간 전" if v < 0 else f"공연 시작 후 {v}시간") for k, v in peaks.items()})
    save(hourly, series, day, prof, peaks, sample_months)
    return hourly


if __name__ == "__main__":
    main()
