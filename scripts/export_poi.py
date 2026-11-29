"""
9번 TourAPI 주변 관광정보 → nearby_poi.json (+ 제외·누락 기록 excluded_poi.csv)

두 가지로 실행할 수 있어요.
  1) 변환만 (기본):  있는 nearby_poi.csv → nearby_poi.json
  2) --fetch:        TourAPI를 새로 불러 nearby_poi.csv를 다시 만들고 → 이어서 nearby_poi.json까지
                     (9번 노트북 tourapi_preprocessing.ipynb 1~8단계를 그대로 옮김. 주 1회 자동 갱신용)

변환할 때:
- 검수용 칼럼(content_id_{언어}, match_m_{언어}, match_by_{언어})은 뺌
- walk_min(도보 시간)도 뺌: 직선거리 기반 어림값이라 화면에 보여주지 않기로 함 (11/28)
- 언어별 이름·소개글은 {"ko": ..., "en": ..., "ja": ..., "zh": ...}로 묶음
- 빈 칸은 null (웹에서 "정보 없음" 처리)
- 칸 이름은 팀 명세에 맞춤 (11/29, 명세 점검 11-1): 파일 nearby_poi.json, ID content_id, 거리 dist_to_KSPO_DOME

자동 갱신용 규칙 (11/28 결정, 사람이 검수하지 않아도 멈추지 않게):
- ID나 좌표가 없는 장소 → nearby_poi.json에서 뺌 (지도에 찍을 수 없음)
- 외국어 이름이 없는 장소 → 한국어 기준으로 남기고 그 언어만 null (번역 담당이 채울 수 있게)
- 위 두 경우 모두 excluded_poi.csv에 기록 → 담당자가 보고 보충
- --fetch가 실패하면(인증키·네트워크·국문 0건) 기존 nearby_poi.csv를 덮어쓰지 않음

실행:  python scripts/export_poi.py
       python scripts/export_poi.py --fetch                  (환경 변수 TOUR_API_KEY 또는 DATA_GO_KR_KEY 필요)
       python scripts/export_poi.py --csv processed/nearby_poi.csv --out docs/docs/data/nearby_poi.json
       python scripts/export_poi.py --excluded processed/excluded_poi.csv --data/07_주변관광정보/raw-dir data/07_주변관광정보/raw

변환만 할 때는 표준 라이브러리만 써요. --fetch는 requests, pandas, numpy가 필요해요.
"""
import argparse, csv, json, os, sys
from datetime import datetime, timezone, timedelta

LANGS = ["ko", "en", "ja", "zh"]
LANG_KO = {"ko": "국문", "en": "영문", "ja": "일문", "zh": "중문"}
CENTER = {"name": "KSPO DOME", "lat": 37.5192, "lon": 127.1274}   # 거리 기준점
KST = timezone(timedelta(hours=9))


# ══════════════════════════════════════════════════════════
# A. --fetch: TourAPI → nearby_poi.csv  (9번 노트북 1~8단계)
# ══════════════════════════════════════════════════════════

# ── 1. 설정값 (노트북과 같음) ─────────────────────────────
CENTER_LAT, CENTER_LON = CENTER["lat"], CENTER["lon"]
RADIUS_M = 3000            # 최대 20000
WALK_DETOUR = 1.3          # 직선거리 → 실제 보행거리 보정 (대략값). CSV의 walk_min용 (JSON에는 안 넣음)
WALK_M_PER_MIN = 67        # 도보 약 4km/h

SVC_LANGS = {"kor": "ko", "eng": "en", "jpn": "ja", "chs": "zh"}   # 서비스 코드 → 칼럼 접미어
BASE_LANG = "kor"
SERVICES = {"kor": "KorService2", "eng": "EngService2", "jpn": "JpnService2", "chs": "ChsService2"}
BASE = "https://apis.data.go.kr/B551011/"
CATEGORY_CODES = {
    "kor":     {39: "restaurant", 12: "attraction", 14: "culture"},
    "foreign": {82: "restaurant", 76: "attraction", 78: "culture"},
}
AREA_FILTERS = [   # 서울 송파구, 강동구  ※ 반경을 넓히면 구를 더 추가
    {"new": {"lDongRegnCd": "11", "lDongSignguCd": "710"}, "old": {"areaCode": 1, "sigunguCode": 18}},
    {"new": {"lDongRegnCd": "11", "lDongSignguCd": "740"}, "old": {"areaCode": 1, "sigunguCode": 2}},
]
MATCH_MAX_M = 30           # 외국어 이름에 한글이 없을 때, 좌표만으로 같은 장소로 보는 거리(m)
NAME_MATCH_MAX_M = 500     # 한글 이름이 일부만 같을 때 기준 거리(m). 완전히 같으면 3배(1,500m)
EXCLUDE_KEYWORDS = ["병원", "의원", "안과", "치과", "피부과", "성형", "클리닉"]

SERVICE_KEY = None         # fetch_nearby_poi()에서 채움
FETCH_DROPPED = []         # --fetch 중 좌표가 없어 뺀 장소 (data/07_주변관광정보/raw/fetch_dropped.csv → excluded_poi.csv)
DROPPED_FIELDS = ["content_id", "name_ko", "action", "reason"]


def cat_codes(lang):
    return CATEGORY_CODES["kor" if lang == "kor" else "foreign"]


# ── 2. API 호출 함수 ──────────────────────────────────────
class TourAPIError(RuntimeError):
    def __init__(self, message, code=None):
        super().__init__(message)
        self.code = code


def _mask(text):
    text = str(text)
    return text.replace(SERVICE_KEY, "***") if SERVICE_KEY else text


def call_api(lang, operation, **params):
    import requests
    url = f"{BASE}{SERVICES[lang]}/{operation}"
    q = {"serviceKey": SERVICE_KEY, "MobileOS": "ETC", "MobileApp": "KConcertGuide",
         "_type": "json", **params}
    try:
        r = requests.get(url, params=q, timeout=15)
        r.raise_for_status()
    except requests.RequestException as e:
        raise TourAPIError(f"네트워크 오류: {_mask(e)}") from None      # ← 키 가림
    try:
        data = r.json()
    except ValueError:
        raise TourAPIError(f"JSON이 아닌 응답 (인증키/활용신청 확인): {_mask(r.text[:300])}")
    header = data["response"]["header"]
    code = header.get("resultCode")
    if code != "0000":
        raise TourAPIError(f"API 오류 {code}: {header.get('resultMsg')}", code=code)
    return data["response"]["body"]


def items_of(body):
    items = body.get("items")
    if not items:
        return []
    item = items.get("item", [])
    return [item] if isinstance(item, dict) else item


def _is_param_error(e):
    return str(e.code or "").lstrip("0") == "10" or "INVALID" in str(e).upper()


# ── 3. 언어별 목록 수집 (위치기반 + 지역기반) ────────────
def collect_paged(lang, operation, num_rows=100, sleep=0.2, **params):
    import time
    rows, page = [], 1
    while True:
        body = call_api(lang, operation, numOfRows=num_rows, pageNo=page, **params)
        items = items_of(body)
        rows.extend(items)
        if not items or len(rows) >= int(body.get("totalCount", 0)):
            return rows
        page += 1
        time.sleep(sleep)


def collect_area(lang, type_id, f):
    """법정동 코드로 먼저 시도하고, 파라미터 오류면 구버전 지역코드로 재시도"""
    try:
        return collect_paged(lang, "areaBasedList2", arrange="A", contentTypeId=type_id, **f["new"])
    except TourAPIError as e:
        if _is_param_error(e):
            return collect_paged(lang, "areaBasedList2", arrange="A", contentTypeId=type_id, **f["old"])
        raise


def haversine(lat1, lon1, lat2, lon2):
    """두 좌표 배열 사이 거리(m). 브로드캐스팅으로 행렬 계산 가능"""
    import numpy as np
    R = 6371000
    p1, p2 = np.radians(lat1), np.radians(lat2)
    dp, dl = p2 - p1, np.radians(lon2) - np.radians(lon1)
    a = np.sin(dp / 2) ** 2 + np.cos(p1) * np.cos(p2) * np.sin(dl / 2) ** 2
    return 2 * R * np.arcsin(np.sqrt(a))


def collect_lists(data/07_주변관광정보/raw_dir):
    import pandas as pd
    data/07_주변관광정보/raw_list = {}
    for lang in SVC_LANGS:
        rows = []
        for type_id, cat in cat_codes(lang).items():
            got_loc, got_area = [], []
            try:
                got_loc = collect_paged(lang, "locationBasedList2", arrange="E", mapX=CENTER_LON,
                                        mapY=CENTER_LAT, radius=RADIUS_M, contentTypeId=type_id)
            except Exception as e:
                print(f"[{lang}] {cat} 위치기반 실패 → {e}")
            for f in AREA_FILTERS:
                try:
                    got_area += collect_area(lang, type_id, f)
                except Exception as e:
                    print(f"[{lang}] {cat} 지역기반 실패 → {e}")
            rows += got_loc + got_area
            print(f"[{lang}] {cat}: 위치기반 {len(got_loc)}건 + 지역기반 {len(got_area)}건")

        d = pd.DataFrame(rows)
        if not d.empty:
            d = d.drop_duplicates(subset="contentid").copy()
            d.to_csv(os.path.join(data/07_주변관광정보/raw_dir, f"data/07_주변관광정보/raw_list_all_{lang}.csv"), index=False, encoding="utf-8-sig")
            d["dist"] = haversine(CENTER_LAT, CENTER_LON,
                                  pd.to_numeric(d["mapy"], errors="coerce"),
                                  pd.to_numeric(d["mapx"], errors="coerce"))
            for _, r in d[d["dist"].isna()].iterrows():   # 좌표가 없어 거리 계산이 안 되는 장소 → 기록하고 뺌
                FETCH_DROPPED.append({"content_id": str(r.get("contentid", "")),
                                      "name_ko": str(r.get("title", "")) if lang == "kor" else "",
                                      "action": "제외",
                                      "reason": f"좌표 없음 ({LANG_KO[SVC_LANGS[lang]]} TourAPI 원본, 이름: {r.get('title', '')})"})
            d = d[d["dist"] <= RADIUS_M].reset_index(drop=True)
            d.to_csv(os.path.join(data/07_주변관광정보/raw_dir, f"data/07_주변관광정보/raw_list_{lang}.csv"), index=False, encoding="utf-8-sig")
        print(f"→ [{lang}] 중복 제거 후 반경 {RADIUS_M}m 안: {len(d)}건")
        data/07_주변관광정보/raw_list[lang] = d
    return data/07_주변관광정보/raw_list


# ── 4. 언어별 소개글 수집 (캐시 사용) ────────────────────
def fetch_overview(lang, content_id):
    try:
        body = call_api(lang, "detailCommon2", contentId=content_id)
    except TourAPIError as e:
        if _is_param_error(e):
            body = call_api(lang, "detailCommon2", contentId=content_id, defaultYN="Y", overviewYN="Y")
        else:
            raise
    items = items_of(body)
    return items[0].get("overview", "") if items else ""


def collect_overviews(lang, ids, data/07_주변관광정보/raw_dir, sleep=0.1):
    """받은 소개글은 data/07_주변관광정보/raw/overview_cache_{언어}.json에 저장. 다음 실행 때는 새 장소만 받음"""
    import time
    path = os.path.join(data/07_주변관광정보/raw_dir, f"overview_cache_{lang}.json")
    cache = json.load(open(path, encoding="utf-8")) if os.path.exists(path) else {}
    todo = [i for i in ids if str(i) not in cache]
    print(f"[{lang}] 소개글 {len(ids)}건 중 새로 받을 것 {len(todo)}건")
    for n, cid in enumerate(todo, 1):
        try:
            cache[str(cid)] = fetch_overview(lang, cid)
        except Exception as e:
            print(f"  {cid} 실패 → {e}")
        if n % 50 == 0:
            json.dump(cache, open(path, "w", encoding="utf-8"), ensure_ascii=False)
        time.sleep(sleep)
    json.dump(cache, open(path, "w", encoding="utf-8"), ensure_ascii=False)
    return cache


# ── 5. 언어별 정리 ────────────────────────────────────────
def clean_html(text):
    import re, html
    import numpy as np
    if not isinstance(text, str) or not text.strip():
        return np.nan
    text = re.sub(r"<br\s*/?>", "\n", text, flags=re.I)
    text = re.sub(r"<[^>]+>", "", text)
    text = html.unescape(text)
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\n\s*\n+", "\n", text).strip()
    return text or np.nan


def tidy_lang(lang, d_list, d_over=None):
    import numpy as np, pandas as pd
    d = d_list.copy()
    str_cols = d.select_dtypes(include=["object", "string"]).columns
    d[str_cols] = d[str_cols].apply(lambda s: s.str.strip())
    d = d.replace("", np.nan)

    d["lat"] = pd.to_numeric(d["mapy"], errors="coerce")
    d["lon"] = pd.to_numeric(d["mapx"], errors="coerce")
    ok = d["title"].notna() & d["lat"].between(33, 39) & d["lon"].between(124, 132)
    for _, r in d[~ok].iterrows():          # 좌표가 없거나 이상한 장소는 빼고 기록 (excluded_poi.csv로 감)
        FETCH_DROPPED.append({"content_id": str(r.get("contentid", "")),
                              "name_ko": str(r.get("title", "")) if lang == "kor" else "",
                              "action": "제외",
                              "reason": f"좌표 없음 ({LANG_KO[SVC_LANGS[lang]]} TourAPI 원본, 이름: {r.get('title', '')})"})
    d = d[ok]

    d["category"] = pd.to_numeric(d["contenttypeid"], errors="coerce").map(cat_codes(lang))
    d = d.dropna(subset=["category"])

    d["contentid"] = d["contentid"].astype(str)
    d = d.drop_duplicates(subset="contentid")

    if d_over is not None and not d_over.empty:
        ov = d_over.assign(contentid=d_over["contentid"].astype(str))
        d = d.merge(ov[["contentid", "overview"]], on="contentid", how="left")
    else:
        d["overview"] = np.nan
    d["overview"] = d["overview"].map(clean_html)

    d["image"] = d.get("firstimage", pd.Series(np.nan, index=d.index)).fillna(
                 d.get("firstimage2", pd.Series(np.nan, index=d.index)))
    d["image"] = d["image"].astype("string").str.replace(r"^http://", "https://", regex=True).astype(object)
    d["image"] = d["image"].where(d["image"].notna(), np.nan)

    out = d[["contentid", "category", "title", "lat", "lon", "image", "overview"]]
    return out.rename(columns={"contentid": "content_id", "title": "name"}).reset_index(drop=True)


# ── 6. 4개 언어 합치기 (이름 우선 + 좌표 보조 매칭) ─────
def norm_ko(s):
    """비교용 한글 이름: 공백·기호 제거, 앞의 '서울' 제거"""
    import re
    if not isinstance(s, str):
        return None
    s = re.sub(r"[^\w]", "", s)
    s = re.sub(r"^서울", "", s)
    return s or None


def ko_part(name):
    """외국어 이름에 같이 적힌 한글 부분 추출: 'Olympic Park (올림픽공원)' → '올림픽공원'"""
    import re
    if not isinstance(name, str):
        return None
    m = re.search(r"[가-힣].*", name)
    return norm_ko(m.group(0)) if m else None


def name_score(a, b):
    """2: 이름 같음 / 1: 한쪽이 다른 쪽을 포함 / 0: 다름"""
    if not a or not b:
        return 0
    if a == b:
        return 2
    if min(len(a), len(b)) >= 2 and (a in b or b in a):
        return 1
    return 0


def match_pairs(f_keys, m_keys, D, coord_max, name_max):
    """후보 만들기 → 좋은 후보부터 1:1 확정"""
    cands = []
    for i, fk in enumerate(f_keys):
        for j, mk in enumerate(m_keys):
            d = D[i, j]
            if fk:
                sc = name_score(fk, mk)
                limit = name_max * 3 if sc == 2 else name_max
                if sc and d <= limit:
                    cands.append((-sc, d, i, j, "name"))
            elif d <= coord_max:
                cands.append((0, d, i, j, "coord"))
    cands.sort()
    used_i, used_j, pairs = set(), set(), []
    for _, d, i, j, how in cands:
        if i not in used_i and j not in used_j:
            used_i.add(i); used_j.add(j)
            pairs.append((i, j, d, how))
    return pairs


def merge_languages(per_lang, base=BASE_LANG, coord_max=MATCH_MAX_M, name_max=NAME_MATCH_MAX_M):
    import numpy as np, pandas as pd
    sfx = SVC_LANGS
    b = per_lang[base]
    master = pd.DataFrame({
        "content_id": b["content_id"], "category": b["category"],
        "lat": b["lat"], "lon": b["lon"], "image": b["image"],
        f"name_{sfx[base]}": b["name"], f"overview_{sfx[base]}": b["overview"],
        f"content_id_{base}": b["content_id"], f"match_m_{base}": 0.0, f"match_by_{base}": "base",
        "_key": b["name"].map(norm_ko),
    })

    for lang, d in per_lang.items():
        if lang == base:
            continue
        s = sfx[lang]
        d = d.assign(_k=d["name"].map(ko_part))
        has_k = d["_k"].notna()
        dedup = d[has_k].sort_values("overview", na_position="last").drop_duplicates(["category", "_k"])
        if len(dedup) < has_k.sum():
            print(f"[{lang}] 같은 이름 중복 {has_k.sum() - len(dedup)}건 제거")
        d = pd.concat([dedup, d[~has_k]]).drop(columns="_k").reset_index(drop=True)
        for col in [f"name_{s}", f"overview_{s}", f"content_id_{lang}", f"match_by_{lang}"]:
            master[col] = pd.Series([None] * len(master), index=master.index, dtype=object)
        master[f"match_m_{lang}"] = np.nan
        new_rows, n_name, n_coord = [], 0, 0
        for cat in d["category"].unique():
            f = d[d["category"] == cat].reset_index(drop=True)
            m_idx = master.index[master["category"] == cat]
            matched_f = set()
            if len(m_idx):
                D = haversine(f["lat"].values[:, None], f["lon"].values[:, None],
                              master.loc[m_idx, "lat"].values[None, :],
                              master.loc[m_idx, "lon"].values[None, :])
                f_keys = [ko_part(n) for n in f["name"]]
                m_keys = master.loc[m_idx, "_key"].tolist()
                for i, j, dist, how in match_pairs(f_keys, m_keys, D, coord_max, name_max):
                    row = m_idx[j]
                    master.at[row, f"name_{s}"] = f.at[i, "name"]
                    master.at[row, f"overview_{s}"] = f.at[i, "overview"]
                    master.at[row, f"content_id_{lang}"] = f.at[i, "content_id"]
                    master.at[row, f"match_m_{lang}"] = round(float(dist), 1)
                    master.at[row, f"match_by_{lang}"] = how
                    if pd.isna(master.at[row, "image"]):
                        master.at[row, "image"] = f.at[i, "image"]
                    if master.at[row, "_key"] is None:
                        master.at[row, "_key"] = ko_part(f.at[i, "name"])
                    matched_f.add(i)
                    n_name += how == "name"; n_coord += how == "coord"
            for i in range(len(f)):
                if i not in matched_f:   # 기준 언어에 없는 장소 → 새 행
                    new_rows.append({
                        "content_id": f"{lang}_{f.at[i, 'content_id']}", "category": cat,
                        "lat": f.at[i, "lat"], "lon": f.at[i, "lon"], "image": f.at[i, "image"],
                        f"name_{s}": f.at[i, "name"], f"overview_{s}": f.at[i, "overview"],
                        f"content_id_{lang}": f.at[i, "content_id"], f"match_m_{lang}": np.nan,
                        f"match_by_{lang}": "new", "_key": ko_part(f.at[i, "name"]),
                    })
        if new_rows:
            master = pd.concat([master, pd.DataFrame(new_rows)], ignore_index=True)
        print(f"[{lang}] 이름 매칭 {n_name}건 / 좌표 매칭 {n_coord}건 / 새 장소 {len(new_rows)}건")

    master["has_image"] = master["image"].notna()
    master["distance_m"] = haversine(CENTER_LAT, CENTER_LON, master["lat"], master["lon"]).round(0).astype(int)
    master["walk_min"] = np.ceil(master["distance_m"] * WALK_DETOUR / WALK_M_PER_MIN).astype(int)
    master["n_langs"] = master[[f"name_{s}" for s in sfx.values() if f"name_{s}" in master]].notna().sum(axis=1)

    names = [f"name_{s}" for s in sfx.values()]
    overviews = [f"overview_{s}" for s in sfx.values()]
    trace = [c for l in sfx for c in (f"content_id_{l}", f"match_m_{l}", f"match_by_{l}")]
    cols = ["content_id", "category", *names, "lat", "lon", "image", "has_image",
            *overviews, "distance_m", "walk_min", "n_langs", *trace]
    for c in cols:
        if c not in master:
            master[c] = np.nan
    return master[cols].sort_values(["category", "distance_m"]).reset_index(drop=True)


# ── 6-1. 무관한 장소 제외 ─────────────────────────────────
def drop_unrelated(poi):
    name_cols = [c for c in poi if c.startswith("name_")]
    all_names = poi[name_cols].fillna("").astype(str).agg(" ".join, axis=1)
    mask = all_names.str.contains("|".join(EXCLUDE_KEYWORDS))
    print(f"병원·의원 등 제외 {int(mask.sum())}건")
    return poi[~mask].reset_index(drop=True)


# ── 7. 검증 (노트북과 달리 멈추지 않고 경고만) ──────────
def soft_validate(df):
    checks = {
        "content_id 중복 없음":      not df["content_id"].duplicated().any(),
        "카테고리는 3종만":           set(df["category"]) <= {"restaurant", "attraction", "culture"},
        f"거리 ≤ {RADIUS_M}m (+50m)": (df["distance_m"] <= RADIUS_M + 50).all(),
        "모든 행에 이름 최소 1개":     (df["n_langs"] >= 1).all(),
    }
    for k, ok in checks.items():
        print("✅" if ok else "⚠️ ", k)
    # 좌표 없는 행은 여기서 멈추지 않고, 변환 단계에서 빼고 excluded_poi.csv에 기록해요


# ── 1~8단계 묶음 ─────────────────────────────────────────
def fetch_nearby_poi(csv_path, data/07_주변관광정보/raw_dir):
    """TourAPI를 불러 nearby_poi.csv를 새로 만듦. 실패하면 예외 (기존 CSV는 그대로)"""
    global SERVICE_KEY
    import pandas as pd
    try:
        from dotenv import load_dotenv
        load_dotenv()
    except ImportError:
        pass
    # 키 이름은 팀에서 정하는 중 (명세 점검 11-4). 둘 중 있는 쪽을 씀
    SERVICE_KEY = os.getenv("TOUR_API_KEY") or os.getenv("DATA_GO_KR_KEY")
    if not SERVICE_KEY:
        raise TourAPIError("TOUR_API_KEY(또는 DATA_GO_KR_KEY)가 없어요 (.env 또는 저장소 Secrets 확인)")
    pd.set_option("future.no_silent_downcasting", True)
    os.makedirs(data/07_주변관광정보/raw_dir, exist_ok=True)

    data/07_주변관광정보/raw_list = collect_lists(data/07_주변관광정보/raw_dir)                                   # 3단계
    if data/07_주변관광정보/raw_list.get(BASE_LANG) is None or data/07_주변관광정보/raw_list[BASE_LANG].empty:
        raise TourAPIError("국문 목록이 0건이에요. 기존 CSV를 그대로 둘게요")

    data/07_주변관광정보/raw_overview = {}                                                    # 4단계
    for lang, d in data/07_주변관광정보/raw_list.items():
        if d.empty:
            continue
        cache = collect_overviews(lang, d["contentid"].astype(str).unique().tolist(), data/07_주변관광정보/raw_dir)
        data/07_주변관광정보/raw_overview[lang] = pd.DataFrame({"contentid": list(cache), "overview": list(cache.values())})

    per_lang = {lang: tidy_lang(lang, d, data/07_주변관광정보/raw_overview.get(lang))        # 5단계
                for lang, d in data/07_주변관광정보/raw_list.items() if not d.empty}
    poi = drop_unrelated(merge_languages(per_lang))                      # 6단계
    soft_validate(poi)                                                   # 7단계
    if poi.empty:
        raise TourAPIError("합친 결과가 0건이에요. 기존 CSV를 그대로 둘게요")

    with open(os.path.join(data/07_주변관광정보/raw_dir, "fetch_dropped.csv"), "w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=DROPPED_FIELDS)
        w.writeheader()
        w.writerows(FETCH_DROPPED)
    print(f"TourAPI 원본에서 좌표가 없어 뺀 장소 {len(FETCH_DROPPED)}건")

    os.makedirs(os.path.dirname(csv_path) or ".", exist_ok=True)         # 8단계
    tmp = csv_path + ".tmp"
    poi.to_csv(tmp, index=False, encoding="utf-8-sig")
    os.replace(tmp, csv_path)          # 다 쓴 뒤에 바꿔치기 → 중간에 끊겨도 기존 파일이 깨지지 않음
    print(f"저장: {csv_path} {poi.shape}")


# ══════════════════════════════════════════════════════════
# B. 변환: nearby_poi.csv → nearby_poi.json + excluded_poi.csv
# ══════════════════════════════════════════════════════════
def blank_to_none(v):
    v = (v or "").strip()
    return v or None


def to_num(v, cast=float):
    try:
        return cast(float(v))
    except (TypeError, ValueError):
        return None


def convert_row(r):
    return {
        "content_id": blank_to_none(r.get("content_id")),   # 팀 명세 이름 그대로
        "category": blank_to_none(r.get("category")),          # restaurant / attraction / culture
        "name": {l: blank_to_none(r.get(f"name_{l}")) for l in LANGS},
        "overview": {l: blank_to_none(r.get(f"overview_{l}")) for l in LANGS},
        "lat": to_num(r.get("lat")),
        "lon": to_num(r.get("lon")),
        "image": blank_to_none(r.get("image")),
        "dist_to_KSPO_DOME": to_num(r.get("distance_m"), int),   # KSPO DOME까지 직선거리(m). 화면 표시 X, 정렬·거르기용
        # walk_min은 넣지 않음 (11/28 결정: 도보 시간은 표시하지 않고 카카오맵 길찾기 링크로 안내)
        "langs": [l for l in LANGS if blank_to_none(r.get(f"name_{l}"))],
    }


def check_row(p):
    """빼야 하는 이유(drop)와, 남기되 기록할 이유(notes)를 돌려줌"""
    drop = []
    if not p["content_id"]:
        drop.append("ID 없음")
    if p["lat"] is None or p["lon"] is None:
        drop.append("좌표 없음")
    notes = [f"{LANG_KO[l]} 이름 없음" for l in LANGS if l not in p["langs"]]
    return drop, notes


def convert(csv_path, out_path, excluded_path, data/07_주변관광정보/raw_dir=None):
    now = datetime.now(KST).strftime("%Y-%m-%d %H:%M")

    # 문자열 그대로 읽기 때문에 ID가 1751182.0처럼 바뀌지 않아요
    with open(csv_path, encoding="utf-8-sig", newline="") as f:
        rows = [convert_row(r) for r in csv.DictReader(f)]

    places, log = [], []
    for p in rows:
        drop, notes = check_row(p)
        base = {"content_id": p["content_id"] or "", "name_ko": p["name"]["ko"] or "", "checked_at": now}
        if drop:
            log.append({**base, "action": "제외", "reason": ", ".join(drop)})
            continue                                   # 멈추지 않고 이 장소만 뺌
        if notes:
            log.append({**base, "action": "유지", "reason": ", ".join(notes)})
        places.append(p)

    # --fetch 때 TourAPI 원본에서 이미 뺀 장소도 같은 기록에 합침 (CSV에 없어서 위에서는 안 보임)
    fd = os.path.join(data/07_주변관광정보/raw_dir, "fetch_dropped.csv") if data/07_주변관광정보/raw_dir else None
    if fd and os.path.exists(fd):
        with open(fd, encoding="utf-8-sig", newline="") as f:
            log += [{**r, "checked_at": now} for r in csv.DictReader(f)]

    dropped = sum(1 for x in log if x["action"] == "제외")
    out = {
        "source": "한국관광공사 TourAPI (국문·영문·일문·중문)",
        "center": CENTER,
        "generated_at": now,
        "count": len(places),
        "excluded_count": dropped,                    # ID·좌표가 없어 뺀 장소 수 (자세한 내용은 excluded_poi.csv)
        "places": places,
    }
    os.makedirs(os.path.dirname(out_path) or ".", exist_ok=True)
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, indent=1)

    # 팀 약속: CSV는 UTF-8 BOM. 실행할 때마다 새로 씀 (비어 있으면 머리줄만)
    os.makedirs(os.path.dirname(excluded_path) or ".", exist_ok=True)
    with open(excluded_path, "w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=["content_id", "name_ko", "action", "reason", "checked_at"])
        w.writeheader()
        w.writerows(log)

    by_cat = {}
    for p in places:
        by_cat[p["category"]] = by_cat.get(p["category"], 0) + 1
    print(f"저장: {out_path} ({len(places)}곳) {by_cat}")
    print("  언어별 이름:", {l: sum(1 for p in places if p["name"][l]) for l in LANGS})
    print(f"  제외 {dropped}곳, 외국어 누락 {len(log) - dropped}곳 → {excluded_path}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--fetch", action="store_true", help="TourAPI를 새로 불러 CSV부터 다시 만들기")
    ap.add_argument("--csv", default="processed/nearby_poi.csv")
    ap.add_argument("--out", default="docs/data/nearby_poi.json")
    ap.add_argument("--excluded", default=None,
                    help="제외·누락 기록 파일 (기본: 입력 CSV와 같은 폴더의 excluded_poi.csv)")
    ap.add_argument("--data/07_주변관광정보/raw-dir", default=None,
                    help="--fetch 원본·소개글 캐시 폴더 (기본: CSV 폴더 옆의 data/07_주변관광정보/raw/)")
    args = ap.parse_args()
    csv_dir = os.path.dirname(args.csv) or "."
    excluded_path = args.excluded or os.path.join(csv_dir, "excluded_poi.csv")
    data/07_주변관광정보/raw_dir = args.data/07_주변관광정보/raw_dir or os.path.join(os.path.dirname(os.path.abspath(csv_dir)), "data/07_주변관광정보/raw")

    if args.fetch:
        try:
            fetch_nearby_poi(args.csv, data/07_주변관광정보/raw_dir)
        except Exception as e:
            msg = _mask(e)
            if not os.path.exists(args.csv):
                sys.exit(f"TourAPI 갱신 실패, 기존 CSV도 없어요: {msg}")
            print(f"⚠️ TourAPI 갱신 실패 → 기존 CSV로 변환만 해요: {msg}")
            convert(args.csv, args.out, excluded_path, data/07_주변관광정보/raw_dir)
            sys.exit(1)            # GitHub Actions에서 빨간불로 알림 (JSON은 기존 CSV 기준으로 유지)

    convert(args.csv, args.out, excluded_path, data/07_주변관광정보/raw_dir)


if __name__ == "__main__":
    main()
