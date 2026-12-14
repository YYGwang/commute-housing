"""
수도권 교통 그래프 적재 (docs/ontology.md v0.4). 통근 계산기와 같은 GTFS 데이터를 쓴다.
예전 load_subway_graph_neo4j.py(서울교통공사 노선만)를 대체한다.

  철도
  (:Stop {stop_id, name, lat, lng, location})          승강장(노선별 역). GTFS 철도 정류장
  (:Station {station_key, name})                        같은 역 이름의 승강장 묶음
  (:Line {name})                                        "서울2호선", "경의중앙선" 등 (route_short_name)
  (:Stop)-[:PART_OF]->(:Station)
  (:Stop)-[:ON_LINE]->(:Line)
  (:Stop)-[:NEXT {line, express}]->(:Stop)              시각표에서 바로 다음 정차역 (시간은 넣지 않음)
                                                        express=true: 급행 열차로만 이어지는 구간 (중간 역을 건너뜀)
  (:Stop)-[:TRANSFER {seconds}]->(:Stop)                GTFS transfers.txt 최소 환승 시간
  (:Stop)-[:LOCATED_IN]->(:Dong)                        승강장 좌표의 행정동 (통계청 경계, admin_dong_boundary)

  버스
  (:BusStop {stop_id, name, lat, lng, location})
  (:BusRoute {route_id, number, region, long_name})
  (:BusStop)-[:SERVED_BY]->(:BusRoute)                  그 정류장에 서는 노선

규칙:
  R11 Station 묶기: 역 이름에서 괄호 부분을 뺀 이름이 같고, 서로 1.5km 안이면 한 Station.
      (도봉산 1호선·7호선은 1.1km 떨어져 있어도 같은 역. 양평 5호선·경의중앙선은 53km라 다른 역)
      Station에는 대표 좌표를 두지 않는다. 거리 계산은 승강장(Stop) 좌표로 한다.
  - 역 사이 걸리는 시간은 넣지 않는다 (회차마다 다름 → 통근 계산기가 시각표로 처리)

실행 (backend 디렉토리에서):
    python3 scripts/load_transit_graph_neo4j.py --dry-run     # GTFS만 읽어서 건수 확인 (Neo4j·DB 안 씀)
    python3 scripts/load_transit_graph_neo4j.py               # 적재 (승강장 행정동은 Postgres 경계 표로 한 번에)
    python3 scripts/load_transit_graph_neo4j.py --skip-dong   # 행정동 연결 생략
    python3 scripts/load_transit_graph_neo4j.py --next-only   # NEXT 관계만 다시 만들기 (다른 노드·관계는 그대로)
"""
import argparse
import os
import sys

import numpy as np
import pandas as pd

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from dotenv import load_dotenv
load_dotenv(os.path.join(os.path.dirname(__file__), "../../.env"))

GTFS_DIR = os.path.join(os.path.dirname(__file__), "../../data/gtfs/capital_202503")
STATION_GROUP_M = 1500
BATCH = 5000


def haversine_m(lat1, lon1, lat2, lon2):
    p1, p2 = np.radians(lat1), np.radians(lat2)
    dp, dl = p2 - p1, np.radians(lon2 - lon1)
    h = np.sin(dp / 2) ** 2 + np.cos(p1) * np.cos(p2) * np.sin(dl / 2) ** 2
    return 2 * 6_371_000 * np.arcsin(np.sqrt(h))


def read(name, **kw):
    return pd.read_csv(os.path.join(GTFS_DIR, f"{name}.csv.gz"), dtype=str, **kw)


def build():
    stops = read("stops")
    stops["lat"] = stops.stop_lat.astype(float)
    stops["lng"] = stops.stop_lon.astype(float)
    routes = read("routes")
    trips = read("trips")[["route_id", "trip_id"]]
    rail_route_ids = set(routes.loc[routes.route_type_std == "1", "route_id"])
    # 노선 이름에 "급행"이 있으면 급행 (예: "서울1호선(용산-동인천급행)", "서울9호선(급행)")
    express_route_ids = set(routes.loc[routes.route_long_name.str.contains("급행", na=False), "route_id"])
    trip_route = trips.set_index("trip_id").route_id
    line_of_route = routes.set_index("route_id").route_short_name

    # stop_times에서 필요한 것만: (정류장, 노선) 쌍, 철도 연속 정차 쌍
    stop_route, rail_rows = set(), []
    for ch in read("stop_times", usecols=["trip_id", "stop_id", "stop_sequence"], chunksize=2_000_000):
        ch["route_id"] = trip_route.reindex(ch.trip_id).values
        stop_route.update(zip(ch.stop_id, ch.route_id))
        rail_rows.append(ch[ch.route_id.isin(rail_route_ids)])
    sr = pd.DataFrame(list(stop_route), columns=["stop_id", "route_id"])
    sr["is_rail"] = sr.route_id.isin(rail_route_ids)

    # ── 철도 ──
    rail_ids = set(sr.loc[sr.is_rail, "stop_id"])
    rs = stops[stops.stop_id.isin(rail_ids)].copy()
    rs["base"] = rs.stop_name.str.replace(r"\(.*\)$", "", regex=True).str.strip()

    # R11: 같은 이름 + 1.5km 안 → 한 Station (이름별로 거리 기준 묶음)
    station_of = {}
    for base, g in rs.groupby("base"):
        idx = list(g.index)
        group = {i: i for i in idx}

        def find(i):
            while group[i] != i:
                i = group[i]
            return i
        for a in range(len(idx)):
            for b in range(a + 1, len(idx)):
                ia, ib = idx[a], idx[b]
                if haversine_m(rs.at[ia, "lat"], rs.at[ia, "lng"], rs.at[ib, "lat"], rs.at[ib, "lng"]) <= STATION_GROUP_M:
                    group[find(ib)] = find(ia)
        roots = {find(i) for i in idx}
        for i in idx:
            # 이름이 같은 다른 역이 있으면(예: 양평) 원래 정류장 이름으로 구분
            station_of[rs.at[i, "stop_id"]] = base if len(roots) == 1 else rs.at[find(i), "stop_name"]

    rail_stops = [{"stop_id": r.stop_id, "name": r.stop_name, "lat": r.lat, "lng": r.lng,
                   "station_key": station_of[r.stop_id],
                   "station_name": r.base}
                  for r in rs.itertuples()]
    stations = {}
    for s in rail_stops:
        stations[s["station_key"]] = {"station_key": s["station_key"], "name": s["station_name"]}

    on_line = sr[sr.is_rail].assign(line=lambda d: line_of_route.reindex(d.route_id).values)[["stop_id", "line"]] \
        .drop_duplicates().to_dict("records")

    rst = pd.concat(rail_rows)
    rst["seq"] = rst.stop_sequence.astype(int)
    rst = rst.sort_values(["trip_id", "seq"])
    rst["nxt"] = rst.groupby("trip_id").stop_id.shift(-1)
    rst["line"] = line_of_route.reindex(rst.route_id).values
    rst["express"] = rst.route_id.isin(express_route_ids)
    nxt = rst.dropna(subset=["nxt"])
    nxt = nxt[nxt.stop_id != nxt.nxt]
    # 같은 구간을 일반 열차도 다니면 express=false. 급행으로만 이어지는 구간만 true
    nxt = nxt.groupby(["stop_id", "nxt", "line"], as_index=False).express.all()
    next_edges = [{"a": a, "b": b, "line": l, "express": bool(e)} for a, b, l, e in nxt.itertuples(index=False)]

    tf = read("transfers")
    tf = tf[tf.from_stop_id.isin(rail_ids) & tf.to_stop_id.isin(rail_ids) & (tf.from_stop_id != tf.to_stop_id)]
    transfer_edges = [{"a": a, "b": b, "seconds": int(t)}
                      for a, b, t in tf[["from_stop_id", "to_stop_id", "min_transfer_time"]].itertuples(index=False)]

    # ── 버스 ──
    bus_sr = sr[~sr.is_rail]
    bs = stops[stops.stop_id.isin(set(bus_sr.stop_id))]
    bus_stops = [{"stop_id": r.stop_id, "name": r.stop_name, "lat": r.lat, "lng": r.lng} for r in bs.itertuples()]
    br = routes[~routes.route_id.isin(rail_route_ids)]
    bus_routes = [{"route_id": r.route_id, "number": r.route_short_name, "region": r.region_name,
                   "long_name": r.route_long_name} for r in br.itertuples()]
    served_by = bus_sr[["stop_id", "route_id"]].to_dict("records")

    return {
        "rail_stops": rail_stops, "stations": list(stations.values()), "on_line": on_line,
        "lines": sorted({r["line"] for r in on_line}),
        "next": next_edges, "transfer": transfer_edges,
        "bus_stops": bus_stops, "bus_routes": bus_routes, "served_by": served_by,
    }


def boundary_admin_codes(points):
    """승강장 좌표 → 행정동 (코드, 이름, 시군구).
    ★ 매물과 같은 방법: Postgres admin_dong_boundary(통계청 경계)에 점을 꽂아 찾는다 (ST_Contains).
      예전엔 카카오 API를 800번 불러 결과를 Neo4j에 저장했는데, 카카오 결과는 저장 금지(약관)이고
      매물 쪽 기준과도 달라서 바꿨다. 쿼리 한 번이면 끝난다.
    선행: load_admin_dong_boundary.py 실행 (admin_dong_boundary 표)"""
    import psycopg2
    from psycopg2.extras import execute_values
    conn = psycopg2.connect(os.getenv("DATABASE_URL", ""))
    try:
        with conn.cursor() as cur:
            rows = execute_values(cur, """
                SELECT DISTINCT ON (v.sid) v.sid, b.code, b.dong, b.sigungu
                FROM (VALUES %s) AS v(sid, lat, lng)
                JOIN admin_dong_boundary b
                  ON ST_Contains(b.geom, ST_SetSRID(ST_MakePoint(v.lng::float8, v.lat::float8), 4326))
                ORDER BY v.sid, b.code""", points, page_size=len(points) or 1, fetch=True)
    finally:
        conn.close()
    print(f"    경계 안에 든 승강장 {len(rows)}/{len(points)}")
    return {sid: {"admin_code": code, "name": dong, "sigungu": sigungu} for sid, code, dong, sigungu in rows}


NEXT_CYPHER = """UNWIND $rows AS r MATCH (a:Stop {stop_id: r.a}), (b:Stop {stop_id: r.b})
    CREATE (a)-[:NEXT {line: r.line, express: r.express}]->(b)"""


def write_next_only(g):
    """NEXT 관계만 지우고 다시 만든다. Stop을 지우지 않으므로 건물의 NEAR 등은 그대로 남는다."""
    from neo4j import GraphDatabase
    from app.core.config import settings

    driver = GraphDatabase.driver(settings.NEO4J_URI, auth=(settings.NEO4J_USER, settings.NEO4J_PASSWORD))
    try:
        with driver.session() as s:
            s.run("MATCH (:Stop)-[n:NEXT]->(:Stop) DELETE n")
            for i in range(0, len(g["next"]), BATCH):
                s.run(NEXT_CYPHER, rows=g["next"][i:i + BATCH])
            r = s.run("""MATCH (:Stop)-[n:NEXT]->(:Stop)
                RETURN count(n) AS total, count(CASE WHEN n.express THEN 1 END) AS express""").single()
            print(f"[NEXT 다시 만듦] 전체 {r['total']} / 급행 전용 {r['express']}")
    finally:
        driver.close()


def write_neo4j(g, skip_dong: bool):
    from neo4j import GraphDatabase
    from app.core.config import settings

    def batched(s, query, rows, **kw):
        for i in range(0, len(rows), BATCH):
            s.run(query, rows=rows[i:i + BATCH], **kw)

    driver = GraphDatabase.driver(settings.NEO4J_URI, auth=(settings.NEO4J_USER, settings.NEO4J_PASSWORD))
    try:
        driver.verify_connectivity()
        with driver.session() as s:
            for stmt in [
                "CREATE CONSTRAINT stop_id IF NOT EXISTS FOR (n:Stop) REQUIRE n.stop_id IS UNIQUE",
                "CREATE CONSTRAINT station_key IF NOT EXISTS FOR (n:Station) REQUIRE n.station_key IS UNIQUE",
                "CREATE CONSTRAINT line_name IF NOT EXISTS FOR (n:Line) REQUIRE n.name IS UNIQUE",
                "CREATE CONSTRAINT busstop_id IF NOT EXISTS FOR (n:BusStop) REQUIRE n.stop_id IS UNIQUE",
                "CREATE CONSTRAINT busroute_id IF NOT EXISTS FOR (n:BusRoute) REQUIRE n.route_id IS UNIQUE",
                "CREATE CONSTRAINT dong_admin_code IF NOT EXISTS FOR (n:Dong) REQUIRE n.admin_code IS UNIQUE",
                "CREATE POINT INDEX stop_location IF NOT EXISTS FOR (n:Stop) ON (n.location)",
                "CREATE POINT INDEX busstop_location IF NOT EXISTS FOR (n:BusStop) ON (n.location)",
            ]:
                s.run(stmt)

            # 다시 돌려도 결과가 같도록 교통 노드만 지우고 새로 만든다 (건물의 NEAR도 같이 지워짐 → 건물 적재를 다시 돌릴 것)
            print("[정리] 기존 교통 노드 삭제")
            for label in ("Stop", "Station", "Line", "BusStop", "BusRoute"):
                s.run(f"MATCH (n:{label}) CALL {{ WITH n DETACH DELETE n }} IN TRANSACTIONS OF 10000 ROWS")

            print("[철도] 노드")
            batched(s, """UNWIND $rows AS r
                CREATE (n:Stop {stop_id: r.stop_id, name: r.name, lat: r.lat, lng: r.lng,
                                location: point({latitude: r.lat, longitude: r.lng})})""", g["rail_stops"])
            batched(s, "UNWIND $rows AS r CREATE (:Station {station_key: r.station_key, name: r.name})", g["stations"])
            s.run("UNWIND $names AS n CREATE (:Line {name: n})", names=g["lines"])
            print("[철도] 관계")
            batched(s, """UNWIND $rows AS r MATCH (a:Stop {stop_id: r.stop_id}), (b:Station {station_key: r.station_key})
                CREATE (a)-[:PART_OF]->(b)""", g["rail_stops"])
            batched(s, """UNWIND $rows AS r MATCH (a:Stop {stop_id: r.stop_id}), (l:Line {name: r.line})
                CREATE (a)-[:ON_LINE]->(l)""", g["on_line"])
            batched(s, NEXT_CYPHER, g["next"])
            batched(s, """UNWIND $rows AS r MATCH (a:Stop {stop_id: r.a}), (b:Stop {stop_id: r.b})
                CREATE (a)-[:TRANSFER {seconds: r.seconds}]->(b)""", g["transfer"])

            print("[버스] 노드·관계")
            batched(s, """UNWIND $rows AS r
                CREATE (n:BusStop {stop_id: r.stop_id, name: r.name, lat: r.lat, lng: r.lng,
                                   location: point({latitude: r.lat, longitude: r.lng})})""", g["bus_stops"])
            batched(s, """UNWIND $rows AS r CREATE (:BusRoute {route_id: r.route_id, number: r.number,
                region: r.region, long_name: r.long_name})""", g["bus_routes"])
            batched(s, """UNWIND $rows AS r MATCH (a:BusStop {stop_id: r.stop_id}), (b:BusRoute {route_id: r.route_id})
                CREATE (a)-[:SERVED_BY]->(b)""", g["served_by"])

            if not skip_dong:
                print("[행정동] 승강장 좌표 → 통계청 경계 행정동")
                regions = boundary_admin_codes([(x["stop_id"], x["lat"], x["lng"]) for x in g["rail_stops"]])
                rows = [{"stop_id": sid, **v} for sid, v in regions.items()]
                # 매물이 없는 동이어도 역이 있으면 Dong을 만든다 (이름·시군구만)
                s.run("""UNWIND $rows AS r
                    MERGE (d:Dong {admin_code: r.admin_code})
                      ON CREATE SET d.name = r.name, d.sigungu = r.sigungu, d.full_name = r.sigungu + ' ' + r.name
                    WITH d, r MATCH (a:Stop {stop_id: r.stop_id}) CREATE (a)-[:LOCATED_IN]->(d)""", rows=rows)

            r = s.run("""RETURN COUNT{(:Stop)} AS stop, COUNT{(:Station)} AS station, COUNT{(:Line)} AS line,
                COUNT{()-[:PART_OF]->(:Station)} AS part_of, COUNT{(:Stop)-[:ON_LINE]->()} AS on_line,
                COUNT{(:Stop)-[:NEXT]->()} AS next, COUNT{(:Stop)-[:TRANSFER]->()} AS transfer,
                COUNT{(:Stop)-[:LOCATED_IN]->()} AS located_in,
                COUNT{(:BusStop)} AS bus_stop, COUNT{(:BusRoute)} AS bus_route,
                COUNT{(:BusStop)-[:SERVED_BY]->()} AS served_by""").single()
            print("\n[Neo4j 적재 결과]")
            for k, v in r.items():
                print(f"  {k}: {v}")
    finally:
        driver.close()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--skip-dong", action="store_true")
    ap.add_argument("--next-only", action="store_true")
    args = ap.parse_args()

    g = build()
    print("[GTFS 집계]")
    for k in ("rail_stops", "stations", "lines", "on_line", "next", "transfer", "bus_stops", "bus_routes", "served_by"):
        print(f"  {k}: {len(g[k])}")
    print(f"  (그중 급행 전용 NEXT: {sum(e['express'] for e in g['next'])})")
    if args.dry_run:
        return
    if args.next_only:
        write_next_only(g)
        return
    write_neo4j(g, args.skip_dong)


if __name__ == "__main__":
    main()
