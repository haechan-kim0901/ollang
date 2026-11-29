"""소영 공중화장실 CSV를 지도용 docs/data/restrooms.json 으로 바꾼다.

실행: python scripts/build_restrooms.py
- 읽는 파일: data/02_공중화장실/processed/ 안의 02_restroom_*.csv 중 가장 최근 것 (_SAMPLE 제외)
- 만드는 파일: docs/data/restrooms.json (지도 '화장실' 버튼이 읽음)
- 이름 번역은 아래 NAMES 표에 있음. 표에 없는 새 화장실은 한국어 이름을 그대로 씀.
"""
import csv
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SRC_DIR = ROOT / "data" / "02_공중화장실" / "processed"
OUT = ROOT / "docs" / "data" / "restrooms.json"

# 한국어 이름(building) → 영어, 일본어, 중국어
NAMES = {
    "올림픽공원-토성(옥외화장실)": ("Olympic Park, Mongchon Fortress (outdoor)", "オリンピック公園 夢村土城（屋外）", "奥林匹克公园 梦村土城（户外）"),
    "올림픽공원-장자목(옥외화장실)": ("Olympic Park, Jangjamok (outdoor)", "オリンピック公園 長者木（屋外）", "奥林匹克公园 长者木（户外）"),
    "올림픽공원-88호수(옥외화장실)": ("Olympic Park, 88 Lake (outdoor)", "オリンピック公園 88湖（屋外）", "奥林匹克公园 88湖（户外）"),
    "올림픽공원-지구촌(옥외화장실)": ("Olympic Park, Global Village (outdoor)", "オリンピック公園 地球村（屋外）", "奥林匹克公园 地球村（户外）"),
    "올림픽공원-서울백제어린이박물관": ("Olympic Park, Seoul Baekje Children's Museum", "オリンピック公園 ソウル百済子ども博物館", "奥林匹克公园 首尔百济儿童博物馆"),
    "올림픽공원-피크닉장(옥외화장실)": ("Olympic Park, Picnic Area (outdoor)", "オリンピック公園 ピクニック場（屋外）", "奥林匹克公园 野餐区（户外）"),
    "올림픽공원-소마미술관": ("Olympic Park, SOMA Museum of Art", "オリンピック公園 SOMA美術館", "奥林匹克公园 SOMA美术馆"),
    "올림픽공원-평화의광장A-1동(옥외화장실)": ("Olympic Park, Peace Plaza A-1 (outdoor)", "オリンピック公園 平和の広場A-1棟（屋外）", "奥林匹克公园 和平广场A-1栋（户外）"),
    "송파구여성축구장 화장실": ("Songpa Women's Football Field", "松坡区女子サッカー場", "松坡区女子足球场"),
    "올림픽공원-평화의광장A-2동(옥외화장실)": ("Olympic Park, Peace Plaza A-2 (outdoor)", "オリンピック公園 平和の広場A-2棟（屋外）", "奥林匹克公园 和平广场A-2栋（户外）"),
    "올림픽공원-북2문(옥외화장실)": ("Olympic Park, North Gate 2 (outdoor)", "オリンピック公園 北2門（屋外）", "奥林匹克公园 北2门（户外）"),
    "올림픽공원-한성백제박물관": ("Olympic Park, Seoul Baekje Museum", "オリンピック公園 漢城百済博物館", "奥林匹克公园 汉城百济博物馆"),
    "올림픽공원-만남의광장A-2동(옥외화장실)": ("Olympic Park, Meeting Plaza A-2 (outdoor)", "オリンピック公園 出会いの広場A-2棟（屋外）", "奥林匹克公园 相遇广场A-2栋（户外）"),
    "올림픽공원-남2문(옥외화장실)": ("Olympic Park, South Gate 2 (outdoor)", "オリンピック公園 南2門（屋外）", "奥林匹克公园 南2门（户外）"),
    "성내유수지체육시설공원": ("Seongnae Reservoir Sports Park", "城内遊水池体育施設公園", "城内蓄水池体育设施公园"),
    "진양주유소": ("Jinyang Gas Station", "ジニャンガソリンスタンド", "晋阳加油站"),
    "올림픽공원-P1(옥외화장실)": ("Olympic Park, P1 Parking (outdoor)", "オリンピック公園 P1駐車場（屋外）", "奥林匹克公园 P1停车场（户外）"),
    "아트홀제이(금복빌딩)": ("Art Hall J (Geumbok Bldg)", "アートホールJ（クムボクビル）", "Art Hall J（金福大厦）"),
    "올림픽파크리움": ("Olympic Parkrium", "オリンピックパークリウム", "奥林匹克Parkrium"),
    "잠실4동주민센터 화장실": ("Jamsil 4-dong Community Center", "蚕室4洞住民センター", "蚕室4洞居民中心"),
    "8호선 몽촌토성역(개찰구 밖)": ("Mongchontoseong Stn, Line 8 (outside gates)", "8号線 夢村土城駅（改札外）", "8号线 梦村土城站（检票口外）"),
    "잠실세무서": ("Jamsil Tax Office", "蚕室税務署", "蚕室税务署"),
    "올림픽공원-장미(옥외화장실)": ("Olympic Park, Rose Garden (outdoor)", "オリンピック公園 バラ園（屋外）", "奥林匹克公园 玫瑰园（户外）"),
    "5호선 올림픽공원역(개찰구 안, 밖)": ("Olympic Park Stn, Line 5 (inside and outside gates)", "5号線 オリンピック公園駅（改札内外）", "5号线 奥林匹克公园站（检票口内外）"),
    "송파세무서": ("Songpa Tax Office", "松坡税務署", "松坡税务署"),
    "하나로성내점": ("Hanaro Mart Seongnae", "ハナロマート城内店", "Hanaro超市城内店"),
    "강동구의회": ("Gangdong-gu Council", "江東区議会", "江东区议会"),
}


def yes(v):
    return str(v).strip().lower() == "true"


def hours(r):
    """운영 시간 문구 (한, 영, 일, 중)"""
    if yes(r["park_hours"]):
        return ("올림픽공원 개방 시간", "Park opening hours", "公園の開園時間", "公园开放时间")
    if yes(r["business_hours"]):
        return ("지하철 운행 시간", "Subway operating hours", "地下鉄の運行時間", "地铁运营时间")
    h = r["open_hours"].strip().replace("-", "~")
    if h == "00:00~24:00":
        return ("24시간", "Open 24 hours", "24時間", "24小时")
    if not h:
        return ("운영 시간 확인 필요", "Hours not listed", "営業時間未確認", "开放时间未确认")
    if yes(r["weekdays_only"]):
        return (f"평일 {h}", f"Weekdays {h}", f"平日 {h}", f"工作日 {h}")
    return (h, h, h, h)


def features(r):
    """편의 시설 문구 (한, 영, 일, 중) 목록"""
    out = []
    if yes(r["accessible"]):
        out.append(("장애인 화장실", "accessible", "多機能トイレ", "无障碍"))
    if yes(r["diaper"]):
        out.append(("기저귀 교환대", "diaper table", "おむつ台", "尿布台"))
    if yes(r["emergency_bell"]):
        out.append(("비상벨", "emergency bell", "非常ベル", "紧急铃"))
    return out


def pick_csv():
    files = sorted(f for f in SRC_DIR.glob("02_restroom_*.csv") if "_SAMPLE" not in f.name)
    if not files:
        raise SystemExit(f"{SRC_DIR} 에 02_restroom_*.csv 가 없습니다.")
    return files[-1]


def main():
    src = pick_csv()
    rows = list(csv.DictReader(open(src, encoding="utf-8-sig")))
    items = []
    for r in rows:
        try:
            lat, lon = float(r["lat"]), float(r["lon"])
        except ValueError:
            print(f"좌표 없음, 건너뜀: {r['id']} {r['building']}")
            continue
        ko = r["building"].strip()
        en, ja, zh = NAMES.get(ko, (ko, ko, ko))
        h = hours(r)
        f = features(r)
        desc = {}
        for i, lang in enumerate(["ko", "en", "ja", "zh"]):
            sep = ", "
            desc[lang] = h[i] + (" | " + sep.join(x[i] for x in f) if f else "")
        items.append({
            "id": r["id"], "lat": lat, "lon": lon,
            "name": {"ko": ko, "en": en, "ja": ja, "zh": zh},
            "desc": desc,
            "open_type": r["open_type"], "tel": r["tel"].strip(),
        })
    kst = timezone(timedelta(hours=9))
    data = {
        "_about": "scripts/build_restrooms.py 가 data/02_공중화장실/processed/ 의 CSV 로 만든 파일. 직접 고치지 말고 CSV 를 고치세요.",
        "source": src.name,
        "updated": datetime.now(kst).strftime("%Y-%m-%d %H:%M"),
        "sample": False,
        "restrooms": items,
    }
    OUT.write_text(json.dumps(data, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print(f"{src.name} → docs/data/restrooms.json: {len(items)}곳")


if __name__ == "__main__":
    main()
