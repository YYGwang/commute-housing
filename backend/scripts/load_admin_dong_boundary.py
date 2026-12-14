"""
행정동 채우기 — 카카오 API(결과 저장 금지) 대신 '행정동 경계 지도'에 거래 좌표를 꽂아서 구한다.

경계 데이터: vuski/admdongkor (통계청 SGIS 행정동 경계를 가공, 2026-07 기준판)
  라이선스: CC BY 4.0 + 공공누리 제1유형 → 상업 이용 가능, 아래 출처 표시를 화면·문서에 남길 것
  "본 데이터는 통계청 통계지리정보서비스(SGIS)에서 공공누리 제1유형으로 개방한 행정동 경계를 가공한 것이며
   (가공: vuski/admdongkor), CC BY 4.0으로 배포됩니다."

순서
  1) 경계 GeoJSON 받기 (data/boundary/ 에 저장, 한 번만)
  2) 서울·인천·경기 행정동만 골라 표 admin_dong_boundary 에 넣기 (+ 공간 인덱스)
  3) 비교: 기존 거래(카카오로 채운 행정동)와 경계 방식 결과가 얼마나 같은지
  4) 채우기: 행정동이 빈 거래를 경계 방식으로 채움 (--overwrite 면 전부 경계 방식으로 통일)

실행 (backend 에서):
    python scripts/load_admin_dong_boundary.py              # 1~4 (빈 것만 채움)
    python scripts/load_admin_dong_boundary.py --overwrite  # 비교 결과가 좋으면: 전부 경계 방식으로 통일
"""
import argparse
import json
import os
import re
import sys
import time
import urllib.request

from psycopg2.extras import execute_values

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from scripts.load_seoul_rh import get_db_conn  # noqa: E402

VERSION = "ver20260701"
URL = f"https://raw.githubusercontent.com/vuski/admdongkor/master/{VERSION}/HangJeongDong_{VERSION}.geojson"
CACHE = os.path.join(os.path.dirname(__file__), f"../../data/boundary/HangJeongDong_{VERSION}.geojson")
SIDO_PREFIX = ("11", "28", "41")   # 행정기관코드 앞 2자리: 서울, 인천, 경기

DDL = """
CREATE TABLE IF NOT EXISTS admin_dong_boundary (
    code      VARCHAR(10) PRIMARY KEY,   -- 행정기관코드 10자리 (properties.admin_dong_code 와 같은 체계)
    full_name TEXT NOT NULL,             -- 예: "서울특별시 관악구 인헌동"
    sigungu   TEXT NOT NULL,             -- 예: "서울특별시 관악구"  (properties.admin_sigungu 형식)
    dong      TEXT NOT NULL,             -- 예: "인헌동"
    geom      geometry(MultiPolygon, 4326) NOT NULL
);
CREATE INDEX IF NOT EXISTS admin_dong_boundary_geom ON admin_dong_boundary USING gist (geom);
ALTER TABLE admin_dong_boundary ENABLE ROW LEVEL SECURITY;
"""


def load_geojson() -> dict:
    if not os.path.exists(CACHE):
        os.makedirs(os.path.dirname(CACHE), exist_ok=True)
        print(f"[1/4] 경계 파일 받는 중: {URL}")
        urllib.request.urlretrieve(URL, CACHE)
    else:
        print(f"[1/4] 받아 둔 경계 파일 사용: {os.path.basename(CACHE)}")
    with open(CACHE, encoding="utf-8") as f:
        return json.load(f)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--overwrite", action="store_true", help="기존(카카오) 행정동까지 전부 경계 방식으로 바꿈")
    a = ap.parse_args()

    gj = load_geojson()
    rows = []
    for ft in gj["features"]:
        p = ft["properties"]
        code = str(p.get("adm_cd2") or "")
        if not code.startswith(SIDO_PREFIX):
            continue
        full = p["adm_nm"].strip()
        sigungu, _, dong = full.rpartition(" ")        # 마지막 단어 = 행정동, 앞부분 = 시도 + 시군구
        # 경계 파일은 '성남시분당구'처럼 붙여 쓰는데, 주소·챗봇 도구는 '성남시 분당구'로 띄어 쓴다 → 띄어쓰기로 통일
        sigungu = re.sub(r"(\S+시)(\S+구)$", r"\1 \2", sigungu)
        full = f"{sigungu} {dong}"
        rows.append((code, full, sigungu, dong, json.dumps(ft["geometry"])))
    print(f"[2/4] 서울·인천·경기 행정동 {len(rows):,}개 → 표에 넣기")

    conn = get_db_conn()
    t0 = time.time()
    with conn.cursor() as cur:
        cur.execute(DDL)
        cur.execute("TRUNCATE admin_dong_boundary")
        # ST_GeomFromGeoJSON: GeoJSON 문자열 → PostGIS 도형 / ST_Multi: Polygon 도 MultiPolygon 으로 통일
        execute_values(cur, """
            INSERT INTO admin_dong_boundary (code, full_name, sigungu, dong, geom)
            SELECT v.code, v.full_name, v.sigungu, v.dong, ST_Multi(ST_SetSRID(ST_GeomFromGeoJSON(v.gj), 4326))
            FROM (VALUES %s) AS v(code, full_name, sigungu, dong, gj)""", rows, page_size=200)
        conn.commit()

        # ── 3) 비교: 카카오로 채운 기존 행정동 vs 경계 방식 ──────────────────────────
        # ★ 핵심: ST_Contains(경계, 점) = "이 점이 이 동네 다각형 안에 있나" (Point-in-Polygon).
        #   b.geom 에 GIST 인덱스가 있어서, DB 가 점 근처의 동네 후보만 먼저 추린 뒤 정확히 검사한다.
        cur.execute("""
            SELECT count(*) AS n,
                   count(*) FILTER (WHERE b.code = p.admin_dong_code) AS same,
                   count(*) FILTER (WHERE b.code IS NULL) AS no_hit
            FROM properties p
            LEFT JOIN admin_dong_boundary b ON ST_Contains(b.geom, p.geom)
            WHERE p.admin_dong_code IS NOT NULL""")
        n, same, no_hit = cur.fetchone()
        print(f"[3/4] 비교 (기존 카카오 행정동 {n:,}건): 같은 동 {same:,}건 ({same / max(n, 1):.1%}), "
              f"경계 밖 {no_hit:,}건, {time.time() - t0:.0f}초")

        # ── 4) 채우기 ───────────────────────────────────────────────────────────────
        # 경계선 위에 딱 걸린 점은 두 동네에 다 속할 수 있다 → DISTINCT ON 으로 한 곳만 (코드가 작은 쪽)
        where = "" if a.overwrite else "WHERE p.admin_dong_code IS NULL"
        # Supabase 기본 statement_timeout(몇 분)에 46.7만 건 UPDATE가 걸려 취소됨 → 이 연결에서만 제한 해제
        cur.execute("SET statement_timeout = 0")
        cur.execute(f"""
            UPDATE properties p
            SET admin_dong = m.dong, admin_dong_code = m.code, admin_sigungu = m.sigungu
            FROM (
                SELECT DISTINCT ON (p.id) p.id, b.dong, b.code, b.sigungu
                FROM properties p
                JOIN admin_dong_boundary b ON ST_Contains(b.geom, p.geom)
                {where}
                ORDER BY p.id, b.code
            ) m
            WHERE p.id = m.id
              -- ★ 값이 실제로 바뀌는 행만 쓴다. 코드뿐 아니라 이름(동·시군구)까지 비교해야 한다.
              --   (코드만 비교했더니 코드는 같고 이름만 카카오 표기인 8,401건이 그대로 남았음)
              AND (p.admin_dong_code IS DISTINCT FROM m.code
                   OR p.admin_dong    IS DISTINCT FROM m.dong
                   OR p.admin_sigungu IS DISTINCT FROM m.sigungu)""")
        updated = cur.rowcount
        conn.commit()
        cur.execute("SELECT count(*) FROM properties WHERE admin_dong_code IS NULL")
        left = cur.fetchone()[0]
    conn.close()
    print(f"[4/4] {'전부 통일' if a.overwrite else '빈 것 채움'}: {updated:,}건 / 아직 빈 거래 {left:,}건, {time.time() - t0:.0f}초")


if __name__ == "__main__":
    main()
