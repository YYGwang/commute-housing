"""
상권(TradeArea)을 그래프에 넣고, 건물마다 가장 가까운 상권을 잇는다 (docs/ontology.md R16).

  (:TradeArea {trar_no, name, sido, sigungu, area_m2, poi_<업종>...})   상권 영역 안 업종별 가게 수
  (:Building)-[:NEAR_AREA {distance_m}]->(:TradeArea)                  가장 가까운 상권 1곳 (영역 안이면 0m)

데이터
  - 상권 영역: Postgres trade_area (scripts/fetch_trade_areas.py 로 받은 소상공인 주요상권 528곳)
  - 가게:     소상공인 상가정보 CSV (load_poi_counts_neo4j.py 와 같은 파일·같은 업종 표)

선행: fetch_trade_areas.py, load_buildings_neo4j.py

실행 (backend 디렉토리에서, Neo4j Docker 켠 상태):
    python3 scripts/load_trade_areas_neo4j.py --dry-run   # 계산만 하고 결과 요약 출력 (Neo4j에 안 씀)
    python3 scripts/load_trade_areas_neo4j.py
"""
import argparse
import json
import os
import sys
import time

import numpy as np
import psycopg2
from psycopg2.extras import execute_values

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from dotenv import load_dotenv  # noqa: E402
load_dotenv(os.path.join(os.path.dirname(__file__), "../../.env"))

from app.core.ontology_rules import POI_CATEGORIES  # noqa: E402
from scripts.load_poi_counts_neo4j import read_shops  # noqa: E402  같은 CSV·같은 업종 표
from scripts.load_seoul_rh import get_db_conn  # noqa: E402

BATCH = 5000


def fetch_areas() -> list[dict]:
    """Postgres trade_area → 상권 목록 (영역은 GeoJSON 으로 받아 파이썬에서 다룬다)"""
    conn = get_db_conn()
    with conn.cursor() as cur:
        cur.execute("""SELECT trar_no, name, sido, sigungu, round(ST_Area(geom::geography))::int, ST_AsGeoJSON(geom)
                       FROM trade_area ORDER BY trar_no""")
        rows = cur.fetchall()
    conn.close()
    return [{"trar_no": n, "name": nm, "sido": sd, "sigungu": sg, "area_m2": a, "geom": json.loads(g)}
            for n, nm, sd, sg, a, g in rows]


def inside(px: np.ndarray, py: np.ndarray, rings: list) -> np.ndarray:
    """점들이 다각형 안에 있나 (Point-in-Polygon, 짝홀 규칙).
    ★ 점에서 오른쪽으로 반직선을 그어 경계와 몇 번 만나는지 센다: 홀수면 안, 짝수면 밖.
      모든 고리(바깥 테두리 + 구멍)를 같이 세면 구멍 안의 점은 두 번 만나서 '밖'이 된다.
      PostGIS 의 ST_Contains 와 같은 일을 numpy 로 한 것 (가게 44만 곳을 DB에 올리지 않으려고)."""
    res = np.zeros(len(px), dtype=bool)
    for ring in rings:
        xs, ys = np.asarray(ring)[:, 0], np.asarray(ring)[:, 1]
        for i in range(len(xs) - 1):
            x1, y1, x2, y2 = xs[i], ys[i], xs[i + 1], ys[i + 1]
            crosses = (y1 > py) != (y2 > py)                                   # 이 변이 점의 높이를 가로지르나
            with np.errstate(divide="ignore", invalid="ignore"):
                x_at = x1 + (py - y1) * (x2 - x1) / (y2 - y1)                  # 가로지르는 지점의 x
            res ^= crosses & (px < x_at)                                        # 점보다 오른쪽이면 한 번 만남 → 뒤집기
    return res


def count_in_areas(areas: list[dict]) -> None:
    """상권마다 영역 안 업종별 가게 수 → area['poi'] = {업종키: 개수}"""
    shops = read_shops()
    lat, lng, mask = shops.lat.to_numpy(), shops.lng.to_numpy(), shops.attrs["mask"]
    for a in areas:
        g = a["geom"]
        polys = g["coordinates"] if g["type"] == "MultiPolygon" else [g["coordinates"]]
        rings = [r for p in polys for r in p]
        allp = np.vstack([np.asarray(r) for r in rings])
        # 먼저 사각형(bbox)으로 후보를 좁히고, 그 안에서만 정확히 검사 (공간 인덱스와 같은 발상)
        cand = np.where((lng >= allp[:, 0].min()) & (lng <= allp[:, 0].max()) &
                        (lat >= allp[:, 1].min()) & (lat <= allp[:, 1].max()))[0]
        hit = cand[inside(lng[cand], lat[cand], rings)]
        counts = mask[hit].sum(axis=0)
        a["poi"] = {key: int(counts[j]) for j, (key, *_) in enumerate(POI_CATEGORIES)}
        a["shops"] = int(len(hit))


def nearest_area(bld: list[dict]) -> dict:
    """건물마다 가장 가까운 상권과 직선거리(m). 영역 안이면 0.
    ★ <-> 는 PostGIS 의 '가까운 순' 연산자: GIST 인덱스로 가까운 후보부터 꺼내 LIMIT 1 이 빠르다.
      거리는 geography 로 바꿔 미터로 잰다 (위경도 그대로 재면 '도' 단위라 의미가 없음)."""
    def connect():
        c = get_db_conn()
        with c.cursor() as cur:
            cur.execute("SET statement_timeout = 0")
        return c

    conn = connect()
    out = {}
    for i in range(0, len(bld), BATCH):
        # ★ 한 연결로 오래 일하면 Supabase 쪽에서 연결을 끊을 때가 있다 (2026-12 실제로 마지막 묶음에서 끊김)
        #   → 끊기면 새로 연결해서 '그 묶음만' 다시 보낸다. 이미 받은 결과(out)는 그대로 둔다. 최대 3번.
        for attempt in range(3):
            try:
                with conn.cursor() as cur:
                    rows = _nearest_batch(cur, bld[i:i + BATCH])
                break
            except psycopg2.OperationalError as e:
                print(f"    [연결 끊김] {i}번째 묶음 다시 시도 ({attempt + 1}/3): {str(e).splitlines()[0]}")
                try:
                    conn.close()
                except Exception:
                    pass
                time.sleep(3)
                conn = connect()
        else:
            raise SystemExit("DB 연결이 계속 끊깁니다. 잠시 후 다시 실행해 주세요.")
        out.update({k: (no, d) for k, no, d in rows})
        print(f"    가까운 상권 {min(i + BATCH, len(bld))}/{len(bld)}")
    conn.close()
    return out


def _nearest_batch(cur, part: list[dict]) -> list:
    """건물 한 묶음 → [(building_key, 상권번호, 거리 m)]"""
    return execute_values(cur, """
                SELECT v.k, t.trar_no,
                       round(ST_Distance(t.geom::geography, ST_SetSRID(ST_MakePoint(v.lng, v.lat), 4326)::geography))::int
                FROM (VALUES %s) AS v(k, lat, lng)
                CROSS JOIN LATERAL (
                    SELECT trar_no, geom FROM trade_area
                    ORDER BY geom <-> ST_SetSRID(ST_MakePoint(v.lng, v.lat), 4326) LIMIT 1
                ) t""", [(b["k"], float(b["lat"]), float(b["lng"])) for b in part],
                template="(%s, %s::float8, %s::float8)", page_size=BATCH, fetch=True)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()

    t0 = time.time()
    areas = fetch_areas()
    print(f"[상권] {len(areas)}곳")
    count_in_areas(areas)
    top = sorted(areas, key=lambda a: -a["shops"])[:5]
    print("  가게가 가장 많은 상권:", ", ".join(f"{a['name']}({a['sigungu']}) {a['shops']}곳" for a in top))
    print(f"  영역 안 가게가 0곳인 상권: {sum(a['shops'] == 0 for a in areas)}곳  ({time.time() - t0:.0f}초)")

    from neo4j import GraphDatabase
    from app.core.config import settings
    driver = GraphDatabase.driver(settings.NEO4J_URI, auth=(settings.NEO4J_USER, settings.NEO4J_PASSWORD))
    try:
        with driver.session() as s:
            bld = [dict(r) for r in s.run("MATCH (b:Building) RETURN b.building_key AS k, b.lat AS lat, b.lng AS lng")]
            if not bld:
                raise SystemExit("Building이 없습니다. load_buildings_neo4j.py를 먼저 실행하세요.")
            print(f"[계산] 건물 {len(bld)}개 → 가장 가까운 상권")
            near = nearest_area(bld)
            d = np.array([v[1] for v in near.values()])
            print(f"  상권 영역 안 건물 {int((d == 0).sum())} / 500m 안 {int((d <= 500).sum())} / 1km 안 {int((d <= 1000).sum())} "
                  f"(전체 {len(d)}, 가장 먼 건물 {int(d.max())}m)")
            if args.dry_run:
                print("(dry-run: Neo4j에 안 씀)")
                return

            s.run("CREATE CONSTRAINT trade_area_no IF NOT EXISTS FOR (t:TradeArea) REQUIRE t.trar_no IS UNIQUE")
            # 다시 돌려도 같은 결과가 되도록: 상권 노드는 MERGE(있으면 갱신), 건물→상권 관계는 지우고 새로
            s.run("""UNWIND $rows AS r MERGE (t:TradeArea {trar_no: r.trar_no})
                     SET t.name = r.name, t.sido = r.sido, t.sigungu = r.sigungu, t.area_m2 = r.area_m2,
                         t.shops = r.shops, t += r.poi""",
                  rows=[{k: a[k] for k in ("trar_no", "name", "sido", "sigungu", "area_m2", "shops")} |
                        {"poi": {f"poi_{key}": v for key, v in a["poi"].items()}} for a in areas])
            s.run("MATCH (:Building)-[r:NEAR_AREA]->() CALL (r) { DELETE r } IN TRANSACTIONS OF 10000 ROWS")
            rows = [{"k": k, "no": no, "d": dist} for k, (no, dist) in near.items()]
            for i in range(0, len(rows), BATCH):
                s.run("""UNWIND $rows AS r MATCH (b:Building {building_key: r.k}), (t:TradeArea {trar_no: r.no})
                         CREATE (b)-[:NEAR_AREA {distance_m: r.d}]->(t)""", rows=rows[i:i + BATCH])
            r = s.run("RETURN COUNT { (:TradeArea) } AS areas, COUNT { ()-[:NEAR_AREA]->() } AS rels").single()
            print(f"[Neo4j 적재] TradeArea {r['areas']} / NEAR_AREA {r['rels']}  ({time.time() - t0:.0f}초)")
    finally:
        driver.close()


if __name__ == "__main__":
    main()
