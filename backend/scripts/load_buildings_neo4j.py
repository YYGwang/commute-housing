"""
건물(Building)을 Neo4j에 적재하고 행정동·역·버스정류장과 잇는 스크립트 (docs/ontology.md v0.4).
v0.4: 관악구만 → 매물 데이터 전체(서울·인접 경기). 역은 GTFS 승강장(Stop)으로 바뀜.

  (:Building {building_key, lat, lng, address, sigungu, house_type, build_year, slope_pct, slope_label})
  (:Building)-[:IN_DONG]->(:Dong)                        R5: 좌표의 행정동 (admin_dong_code)
  (:Building)-[:NEAR {distance_m}]->(:Stop)              R3: 직선거리 NEAR_RADIUS_M 이내 철도 승강장 전부
  (:Building)-[:NEAR_BUS {distance_m}]->(:BusStop)       R12: 직선거리 BUS_NEAR_RADIUS_M 이내 버스정류장 전부

규칙:
  R1 같은 좌표의 거래들 = Building 하나. 식별자 building_key = "위도,경도"
  R6 가격은 넣지 않는다 (가격은 Transaction 노드)
  거리는 직선거리(구면). 가까운 후보는 파이썬에서 격자로 먼저 고른 뒤 정확한 거리로 거른다.

선행 조건:
  - Postgres properties에 admin_dong_code 채워짐 (load_admin_dong_boundary.py)
  - Neo4j에 Dong(load_admin_dong_neo4j.py), Stop·BusStop(load_transit_graph_neo4j.py) 적재됨

실행 (backend 디렉토리에서):
    python3 scripts/load_buildings_neo4j.py --dry-run   # Postgres 집계 결과만 확인
    python3 scripts/load_buildings_neo4j.py             # 실제 적재
"""
import argparse
import os
import sys
from collections import defaultdict

import numpy as np
import psycopg2

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from dotenv import load_dotenv
load_dotenv(os.path.join(os.path.dirname(__file__), "../../.env"))

from app.core.ontology_rules import BUS_NEAR_RADIUS_M, NEAR_RADIUS_M, STATION_AREA_M

BATCH = 5000

# 같은 좌표에 여러 거래가 있으므로 주소·주택유형·건축연도는 가장 많이 나온 값(MODE)을 쓴다.
BUILDINGS_SQL = """
SELECT lat, lng,
       MODE() WITHIN GROUP (ORDER BY full_address)    AS address,
       MODE() WITHIN GROUP (ORDER BY sigungu)         AS sigungu,
       MODE() WITHIN GROUP (ORDER BY house_type)      AS house_type,
       MODE() WITHIN GROUP (ORDER BY build_year)      AS build_year,
       MAX(slope_pct)                                 AS slope_pct,
       MAX(slope_label)                               AS slope_label,
       MODE() WITHIN GROUP (ORDER BY admin_dong_code) AS admin_code
FROM properties
WHERE lat IS NOT NULL AND lng IS NOT NULL
GROUP BY lat, lng
"""


def get_db_conn():
    db_url = os.getenv("DATABASE_URL", "")
    db_url = db_url.replace("postgresql+asyncpg://", "postgresql://")
    db_url = db_url.replace("postgresql+psycopg2://", "postgresql://")
    return psycopg2.connect(db_url, sslmode="require")


def haversine_m(lat1, lon1, lat2, lon2):
    p1, p2 = np.radians(lat1), np.radians(lat2)
    dp, dl = p2 - p1, np.radians(lon2 - lon1)
    h = np.sin(dp / 2) ** 2 + np.cos(p1) * np.cos(p2) * np.sin(dl / 2) ** 2
    return 2 * 6_371_000 * np.arcsin(np.sqrt(h))


def pairs_within(a_lat, a_lng, b_lat, b_lng, radius_m):
    """a 지점들 × b 지점들 중 직선거리 radius_m 이내인 (a 번호, b 번호, 거리 m).
    radius 크기의 격자 칸에 b를 넣고, a마다 주변 3×3 칸만 정확한 거리로 확인한다."""
    lat0 = np.radians(np.mean(a_lat))
    cy, cx = radius_m / 111_320.0, radius_m / (111_320.0 * np.cos(lat0))
    cells = defaultdict(list)
    for j, (la, lo) in enumerate(zip((b_lat // cy).astype(int), (b_lng // cx).astype(int))):
        cells[(la, lo)].append(j)
    out = []
    for i, (la, lo) in enumerate(zip((a_lat // cy).astype(int), (a_lng // cx).astype(int))):
        cand = [j for dy in (-1, 0, 1) for dx in (-1, 0, 1) for j in cells.get((la + dy, lo + dx), ())]
        if not cand:
            continue
        cand = np.array(cand)
        d = haversine_m(a_lat[i], a_lng[i], b_lat[cand], b_lng[cand])
        for j, dist in zip(cand[d <= radius_m], d[d <= radius_m]):
            out.append((i, int(j), int(round(float(dist)))))
    return out


def fetch_buildings() -> list[dict]:
    conn = get_db_conn()
    with conn.cursor() as cur:
        cur.execute(BUILDINGS_SQL)
        rows = cur.fetchall()
    conn.close()

    buildings = []
    for lat, lng, address, sigungu, house_type, build_year, slope_pct, slope_label, admin_code in rows:
        lat, lng = float(lat), float(lng)
        b = {
            "building_key": f"{lat},{lng}",
            "lat": lat,
            "lng": lng,
            "address": address,
            "sigungu": sigungu,
            "house_type": house_type,
            "build_year": int(build_year) if build_year not in (None, "") and str(build_year).isdigit() else None,
            "slope_pct": None if slope_pct is None else round(float(slope_pct), 1),
            "slope_label": slope_label,
        }
        buildings.append({"props": {k: v for k, v in b.items() if v is not None}, "admin_code": admin_code})
    return buildings


def near_edges(buildings, stops, radius_m):
    """stops: [{stop_id, lat, lng}] → [{building_key, stop_id, distance_m}]"""
    a_lat = np.array([b["props"]["lat"] for b in buildings])
    a_lng = np.array([b["props"]["lng"] for b in buildings])
    b_lat = np.array([s["lat"] for s in stops])
    b_lng = np.array([s["lng"] for s in stops])
    return [{"building_key": buildings[i]["props"]["building_key"], "stop_id": stops[j]["stop_id"], "distance_m": d}
            for i, j, d in pairs_within(a_lat, a_lng, b_lat, b_lng, radius_m)]


def write_neo4j(buildings: list[dict]):
    from neo4j import GraphDatabase
    from app.core.config import settings

    def batched(s, query, rows, label):
        for i in range(0, len(rows), BATCH):
            s.run(query, rows=rows[i:i + BATCH])
            if (i // BATCH) % 20 == 0:
                print(f"    {label} {min(i + BATCH, len(rows))}/{len(rows)}")

    driver = GraphDatabase.driver(settings.NEO4J_URI, auth=(settings.NEO4J_USER, settings.NEO4J_PASSWORD))
    try:
        driver.verify_connectivity()
        with driver.session() as s:
            s.run("CREATE CONSTRAINT building_key IF NOT EXISTS FOR (b:Building) REQUIRE b.building_key IS UNIQUE")
            s.run("CREATE POINT INDEX building_location IF NOT EXISTS FOR (b:Building) ON (b.location)")

            # 교통 노드 좌표는 그래프에서 읽는다 (load_transit_graph_neo4j.py가 넣은 것과 같은 값)
            stops = [dict(r) for r in s.run("MATCH (n:Stop) RETURN n.stop_id AS stop_id, n.lat AS lat, n.lng AS lng")]
            bus = [dict(r) for r in s.run("MATCH (n:BusStop) RETURN n.stop_id AS stop_id, n.lat AS lat, n.lng AS lng")]
            if not stops or not bus:
                raise SystemExit("Stop/BusStop이 없습니다. load_transit_graph_neo4j.py를 먼저 실행하세요.")
            print(f"[거리 계산] 건물 {len(buildings)} × 철도 승강장 {len(stops)} / 버스정류장 {len(bus)}")
            near = near_edges(buildings, stops, NEAR_RADIUS_M)
            near_bus = near_edges(buildings, bus, BUS_NEAR_RADIUS_M)
            print(f"  NEAR {len(near)}개, NEAR_BUS {len(near_bus)}개")

            # 다시 돌려도 결과가 같도록: Building과 그 관계만 지우고 새로 만든다 (Transaction의 OF도 지워짐 → 거래 적재를 다시 돌릴 것)
            print("[정리] 기존 Building 삭제")
            s.run("MATCH (b:Building) CALL { WITH b DETACH DELETE b } IN TRANSACTIONS OF 5000 ROWS")

            batched(s, """UNWIND $rows AS r CREATE (b:Building) SET b = r.props,
                          b.location = point({latitude: r.props.lat, longitude: r.props.lng})""", buildings, "Building")
            batched(s, """
                UNWIND $rows AS r
                MATCH (b:Building {building_key: r.props.building_key}), (d:Dong {admin_code: r.admin_code})
                CREATE (b)-[:IN_DONG]->(d)
            """, [r for r in buildings if r["admin_code"]], "IN_DONG")
            batched(s, """UNWIND $rows AS r
                MATCH (b:Building {building_key: r.building_key}), (st:Stop {stop_id: r.stop_id})
                CREATE (b)-[:NEAR {distance_m: r.distance_m}]->(st)""", near, "NEAR")
            batched(s, """UNWIND $rows AS r
                MATCH (b:Building {building_key: r.building_key}), (st:BusStop {stop_id: r.stop_id})
                CREATE (b)-[:NEAR_BUS {distance_m: r.distance_m}]->(st)""", near_bus, "NEAR_BUS")

            r = s.run("""
                RETURN
                  COUNT { (:Building) } AS buildings,
                  COUNT { (:Building)-[:IN_DONG]->() } AS in_dong,
                  COUNT { (:Building)-[:NEAR]->() } AS near,
                  COUNT { (:Building)-[:NEAR_BUS]->() } AS near_bus,
                  COUNT { (b:Building) WHERE NOT (b)-[:NEAR]->() } AS no_station,
                  COUNT { (b:Building) WHERE NOT (b)-[:NEAR_BUS]->() } AS no_bus,
                  COUNT { (b:Building) WHERE EXISTS { (b)-[n:NEAR]->() WHERE n.distance_m <= $area } } AS station_area
            """, area=STATION_AREA_M).single()
            print("\n[Neo4j 적재 결과]")
            print(f"  Building {r['buildings']} / IN_DONG {r['in_dong']} / NEAR {r['near']} / NEAR_BUS {r['near_bus']}")
            print(f"  역세권({STATION_AREA_M}m 이내 승강장 있음) 건물 {r['station_area']}")
            print(f"  {NEAR_RADIUS_M}m 안에 역이 없는 건물 {r['no_station']}")
            print(f"  {BUS_NEAR_RADIUS_M}m 안에 버스정류장이 없는 건물 {r['no_bus']}")
    finally:
        driver.close()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()

    buildings = fetch_buildings()
    no_dong = sum(1 for b in buildings if not b["admin_code"])
    print(f"[Postgres 집계] 건물 {len(buildings)}개 (행정동 코드 없음 {no_dong})")
    print("[예시]", buildings[0]["props"] if buildings else "없음")

    if args.dry_run:
        return
    write_neo4j(buildings)


if __name__ == "__main__":
    main()
