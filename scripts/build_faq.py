"""자주 묻는 질문 CSV → 웹 데모용 docs/data/faq.json 만들기.

쓰는 법
  python scripts/build_faq.py
  (GitHub 에서 data/09_자주 묻는 질문/ 에 CSV 를 올리거나 고치면 Actions 가 자동으로 실행합니다.)

- data/09_자주 묻는 질문/ 안의 CSV 중 이름순으로 가장 마지막 파일 하나를 읽습니다.
  진짜 파일(_SAMPLE 이 없는 것)이 있으면 그걸 먼저 씁니다.
- 꼭 있어야 하는 열: doc_id, question_ko, answer_ko
- 없어도 되는 열: topic, reg_date, needs_check(YES 면 화면에 '바뀌었을 수 있어요' 표시), question_en, answer_en
  나중에 question_ja, answer_ja, question_zh, answer_zh 열을 추가하면 그 언어로도 바로 보입니다.
  (없는 언어는 화면에서 영어 → 한국어 순으로 대신 보여 줍니다.)
- 순서: 공연 날 관객이 많이 찾는 질문(SHOW_DAY)을 맨 앞에, 나머지는 TOPIC_ORDER 순서로.
- 원본 CSV 는 고치지 않습니다. 화면에서 읽기 쉽도록 문장 사이 띄어쓰기, 목록 기호 줄바꿈만 손봅니다.
"""
import csv
import json
import re
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SRC_DIR = ROOT / "data" / "09_자주 묻는 질문"
OUT = ROOT / "docs" / "data" / "faq.json"
LANGS = ["ko", "en", "ja", "zh"]

# 공연 날 관객이 가장 많이 찾을 질문 (이 순서대로 맨 앞에 보임)
SHOW_DAY = ["faq_19019", "faq_19021", "faq_18989", "faq_18987", "faq_18998", "faq_19008",
            "faq_19018", "faq_19023", "faq_18985", "faq_19030"]
# 나머지 질문의 주제 순서 (없는 주제는 맨 뒤)
TOPIC_ORDER = ["parking", "transportation", "location", "lost_found", "restroom", "hours", "concessions",
               "facilities", "regulations", "pets", "bicycle", "events", "rose_garden", "rental_reservation",
               "filming", "safety_report", "operations", "leasing"]
# 주제별로 함께 보여 줄 앱 안의 화면 (답 아래 '○○ 탭 보기' 버튼)
TOPIC_GO = {"parking": "parking", "transportation": "map", "location": "map", "restroom": "map"}


def pick_csv():
    files = sorted(SRC_DIR.glob("*.csv"))
    real = [f for f in files if "_SAMPLE" not in f.name]
    return (real or files or [None])[-1]


def tidy(text, lang):
    """화면용 다듬기: 공백 정리, 목록 기호(○, ㅇ, ·, #) 앞 줄바꿈, 한국어 문장 끝 뒤 띄어쓰기."""
    t = re.sub(r"\s+", " ", str(text or "")).strip()
    if not t:
        return ""
    if lang == "ko":
        t = re.sub(r"(니다|세요)\s*(?=[^\s.,)!?:\-만])", r"\1. ", t)   # '부과됩니다경차' → '부과됩니다. 경차'
        t = re.sub(r"(니다|세요)$", r"\1.", t)
        t = re.sub(r"\s*ㅇ\s*", "\n○ ", t)
        t = re.sub(r"\s*#\s*", "\n", t)
    t = re.sub(r"\s*○\s*", "\n○ ", t)
    t = re.sub(r"\s*·\s+", "\n· ", t)       # 목록용 '· ' 만 줄바꿈 ('정산·지불' 은 그대로)
    return t.strip()


def main():
    src = pick_csv()
    if not src:
        sys.exit(f"CSV 가 없습니다: {SRC_DIR}")
    with open(src, encoding="utf-8-sig", newline="") as f:
        rows = list(csv.DictReader(f))
    need = {"doc_id", "question_ko", "answer_ko"}
    if not rows or not need <= set(rows[0]):
        sys.exit(f"꼭 필요한 열이 없습니다: {sorted(need)}")

    items = []
    for r in rows:
        if not (r.get("question_ko") or "").strip():
            continue
        topic = (r.get("topic") or "").strip()
        it = {"id": r["doc_id"].strip(), "topic": topic, "date": (r.get("reg_date") or "").strip(),
              "check": (r.get("needs_check") or "").strip().upper() == "YES",
              "q": {}, "a": {}}
        for lang in LANGS:
            q, a = (r.get(f"question_{lang}") or "").strip(), tidy(r.get(f"answer_{lang}"), lang)
            if q and a:
                it["q"][lang], it["a"][lang] = q, a
        if TOPIC_GO.get(topic):
            it["go"] = TOPIC_GO[topic]
        items.append(it)

    def order(it):
        if it["id"] in SHOW_DAY:
            return (0, SHOW_DAY.index(it["id"]), "")
        t = TOPIC_ORDER.index(it["topic"]) if it["topic"] in TOPIC_ORDER else len(TOPIC_ORDER)
        return (1, t, it["id"])
    items.sort(key=order)

    out = {
        "_설명": "scripts/build_faq.py 가 data/09_자주 묻는 질문/ 의 CSV 로 만든 파일. 직접 고치지 말고 CSV 를 고치세요.",
        "source": src.name,
        "updated": datetime.now(timezone(timedelta(hours=9))).strftime("%Y-%m-%d %H:%M"),
        "show_day": len([i for i in items if i["id"] in SHOW_DAY]),
        "items": items,
    }
    OUT.write_text(json.dumps(out, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print(f"{src.name} → {OUT.relative_to(ROOT)} ({len(items)}개)")


if __name__ == "__main__":
    main()
