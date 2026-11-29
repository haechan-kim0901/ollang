# 02. 공중화장실

- **담당**: 조소영
- **출처**: 서울시 공중화장실 위치정보 API
- **갱신**: 261129
- **샘플 여부**: 샘플 없음

| 폴더 | 들어가는 것 |
|---|---|
| `raw/` | 전처리 전, 받은 그대로 |
| `processed/` | 전처리 후, 화면이나 기획서에 쓰는 표 |

| 파일 | 내용 |
|---|---|
|`processed/02_restroom_20261129.csv` | 정리한 결과 |
|`processed/02_venue_master_20261129.csv` | 공연장 정리 결과 |

## 화면 연결
- 지도 '화장실' 버튼은 `processed/02_restroom_*.csv` 중 가장 최근 파일을 씀.
- CSV 를 고쳐서 main 에 합치면 GitHub Actions 가 `scripts/build_restrooms.py` 로 `docs/data/restrooms.json` 을 새로 만듦.
- 새 화장실의 영어, 일본어, 중국어 이름은 `scripts/build_restrooms.py` 의 NAMES 표에 추가 (없으면 한국어 이름 그대로 나옴).
- 소영 데이터에 없는 공연장 주변 4곳(KSPO DOME 2곳, 물레방아, 만남의광장)은 `docs/data/park_poi.json`(2021년 공원 자료)에서 가져와 덧붙임. 목록은 index.html 의 PARK_TOILET_EXTRA.
