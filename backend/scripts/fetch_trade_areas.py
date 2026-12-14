"""
상권 영역 받기 — 소상공인시장진흥공단 상가(상권)정보 API (공공데이터포털 15012005)
  "전국 주요 상권 약 1,200곳"의 이름과 영역(다각형)을 서울·경기·인천만 받아 Postgres 표 trade_area 에 넣는다.
  다음 단계(나중): 건물마다 '가장 가까운 상권 이름·거리'를 그래프에 붙인다 (상가정보로 술집·음식점 수도 셈).

이용 조건: 무료 · 이용허락범위 제한 없음 → 받은 결과를 저장해도 된다 (카카오와 다름).

실행 (backend 디렉토리, 가상환경 켠 상태):
    python3 scripts/fetch_trade_areas.py --dry_run --sido 11     # 서울만, 저장 없이 건수·예시 확인
    python3 scripts/fetch_trade_areas.py                          # 서울·경기·인천 받아서 저장
"""
import argparse
import os
import sys
import time

import httpx
from psycopg2.extras import execute_values

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from dotenv import load_dotenv  # noqa: E402
load_dotenv(os.path.join(os.path.dirname(__file__), "../../.env"))
from scripts.load_seoul_rh import get_db_conn  # noqa: E402

# 공공데이터포털 인증키는 계정에 하나라, 국토부 실거래 키를 그대로 써도 된다 (이 API도 '활용신청'은 따로 해야 함)
API_KEY = os.getenv("SBIZ_API_KEY") or os.getenv("MOLIT_API_KEY", "")
SIDO = {"11": "서울", "41": "경기", "28": "인천"}     # 시도 코드 (행정표준코드 앞 2자리)


# ── (1) 주소와 기능 이름 ─────────────────────────────────────────────────
# 요청 주소 = BASE_URL + "/" + 기능 이름. 터미널에서 직접 불러 보고 확인한 값이다.
BASE_URL = "https://apis.data.go.kr/B553077/api/open/sdsc2"
OP_ZONE_BY_ADMIN = "storeZoneInAdmi"     # 행정구역 단위 상권 조회 (divId 로 '시도 단위'를 고름)


def call(operation: str, **params) -> dict:
    """(2) API 한 번 부르고, 성공했는지 확인한 뒤 응답(dict)을 돌려준다.

    operation : 기능 이름 (예: "storeZoneInAdmi")
    **params  : 조건들. 부르는 쪽에서 call(..., divId="ctprvnCd", key="11") 처럼 이름=값 으로 넘기면
                함수 안에서는 params = {"divId": "ctprvnCd", "key": "11"} 딕셔너리로 받는다.
    """
    url = f"{BASE_URL}/{operation}"          # f-문자열: { } 자리에 변수 값이 들어감 → ".../sdsc2/storeZoneInAdmi"

    # {**params, ...}: params 딕셔너리를 펼쳐 놓고 키·형식을 더한 '새 딕셔너리'를 만든다.
    #   → {"divId": "ctprvnCd", "key": "11", "serviceKey": API_KEY, "type": "json"}
    # httpx 가 이걸 주소 뒤에 ?divId=ctprvnCd&key=11&serviceKey=...&type=json 으로 붙여 보낸다 (키 인코딩도 알아서).
    query = {**params, "serviceKey": API_KEY, "type": "json"}

    for attempt in range(2):                 # 최대 2번 시도 (처음 + '짧은 시간 많은 요청'일 때 한 번 더)
        r = httpx.get(url, params=query, timeout=60)   # 60초 안에 답이 없으면 포기(에러)
        r.raise_for_status()                 # ① 통신 자체 실패(404 주소 틀림, 500 서버 고장)면 여기서 멈춤

        data = r.json()                      # 응답 글자(JSON) → 파이썬 딕셔너리 ("상자 안의 상자")
        header = data.get("header", {})      # data["header"] 와 같지만, 없으면 에러 대신 빈 {} 를 줌
        code = header.get("resultCode")      # "00" 이면 성공

        if code == "00":
            return data                      # 성공 → 응답 상자 통째로 돌려줌
        if code == "23" and attempt == 0:    # ② '초당 호출 한도 초과' → 1초 쉬고 다시
            time.sleep(1)
            continue
        # ③ 그 밖의 실패: 200(정상)으로 왔어도 API가 '실패'라고 답한 경우 → 이유를 담아 멈춤
        raise RuntimeError(f"API 실패: resultCode={code}, {header.get('resultMsg')}")
    raise RuntimeError("API 실패: 다시 시도해도 '짧은 시간 많은 요청'")


def fetch_sido(sido_cd: str) -> list[dict]:
    """(3) 시도 하나의 상권을 전부 받아 상권 목록(list)으로 돌려준다.

    응답 모양:  data["body"]["items"] = [ {상권1}, {상권2}, ... ]
    이 API는 numOfRows·pageNo 를 무시하고 한 번에 전부 준다 (직접 확인: 2개·1000개를 요청해도 늘 176곳)
    → 페이지 넘기기 반복문이 필요 없다.
    """
    data = call(OP_ZONE_BY_ADMIN, divId="ctprvnCd", key=sido_cd)   # divId="ctprvnCd" = 시도 코드로 찾겠다, key = 그 시도 코드
    return data.get("body", {}).get("items", [])                    # body 상자 → items 목록. 없으면 빈 목록 []


def to_row(item: dict) -> tuple:
    """(4) 상권 하나(dict) → 표에 넣을 한 줄 (trar_no, name, sido, sigungu, wkt)

    item 예시: {"trarNo": "10121", "mainTrarNm": "삼양사거리역1번 출구", "ctprvnNm": "서울특별시",
                "signguNm": "강북구", "coords": "POLYGON ((127.018 37.619, ...))", ...}
    튜플의 순서가 save() 의 VALUES (no, name, sido, sgg, wkt) 순서와 같아야 한다.
    coords 는 이미 WKT('POLYGON ((경도 위도, ...))') 라서 그대로 넘기면 save() 가 PostGIS 도형으로 바꾼다.
    """
    return (
        item["trarNo"],        # 상권번호
        item["mainTrarNm"],    # 상권명
        item["ctprvnNm"],      # 시도명
        item["signguNm"],      # 시군구명
        item["coords"],        # 영역 (WKT 문자열)
    )


# ── 여기부터는 완성되어 있음 ─────────────────────────────────────────────
DDL = """
CREATE TABLE IF NOT EXISTS trade_area (
    trar_no   TEXT PRIMARY KEY,          -- 상권번호
    name      TEXT,                      -- 상권명 (예: 신림역)
    sido      TEXT,
    sigungu   TEXT,
    geom      geometry(MultiPolygon, 4326)
);
CREATE INDEX IF NOT EXISTS trade_area_geom ON trade_area USING GIST (geom);
"""


def save(rows: list[tuple]) -> None:
    """같은 상권번호가 있으면 덮어쓴다 (다시 실행해도 중복 없음).
    ST_GeomFromText: WKT 문자열 → 도형 / ST_Multi: Polygon 도 MultiPolygon 으로 통일 (행정동 경계 때와 같은 방식)"""
    conn = get_db_conn()
    with conn.cursor() as cur:
        cur.execute(DDL)
        execute_values(cur, """
            INSERT INTO trade_area (trar_no, name, sido, sigungu, geom)
            SELECT v.no, v.name, v.sido, v.sgg, ST_Multi(ST_GeomFromText(v.wkt, 4326))
            FROM (VALUES %s) AS v(no, name, sido, sgg, wkt)
            ON CONFLICT (trar_no) DO UPDATE
              SET name = EXCLUDED.name, sido = EXCLUDED.sido, sigungu = EXCLUDED.sigungu, geom = EXCLUDED.geom""",
            rows, page_size=200)
        conn.commit()
        cur.execute("SELECT sido, count(*) FROM trade_area GROUP BY sido ORDER BY sido")
        print("[저장 완료]", ", ".join(f"{s} {n}곳" for s, n in cur.fetchall()))
    conn.close()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry_run", action="store_true", help="받기만 하고 저장하지 않음")
    ap.add_argument("--sido", choices=list(SIDO), help="시도 하나만 (11 서울, 41 경기, 28 인천)")
    a = ap.parse_args()
    if not API_KEY:
        raise SystemExit(".env 에 SBIZ_API_KEY(또는 MOLIT_API_KEY)가 없습니다.")

    rows = []
    for cd in ([a.sido] if a.sido else list(SIDO)):
        t0 = time.time()
        items = fetch_sido(cd)
        part = [to_row(it) for it in items]
        print(f"[{SIDO[cd]}] 상권 {len(part)}곳, {time.time() - t0:.1f}초  예시: {part[0][:4] if part else '-'}")
        rows += part

    if a.dry_run:
        print("(dry_run: 저장 안 함)")
        return
    save(rows)


if __name__ == "__main__":
    main()
