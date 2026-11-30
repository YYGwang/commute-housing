"""
동네·교통 온톨로지 그래프(Neo4j) 조회 서비스 — 정해진 쿼리들 (docs/ontology.md v0.4).

스키마 (scripts/load_admin_dong_neo4j.py → load_transit_graph_neo4j.py → load_buildings_neo4j.py
        → load_transactions_neo4j.py 순서로 적재):
  (:Dong {admin_code, full_name, name, sigungu, legal_dong})               행정동
  (:Station {station_key, name})                                           역 (같은 이름 승강장 묶음, 좌표 없음)
  (:Stop {stop_id, name, lat, lng, location})                              철도 승강장 (GTFS, 코레일 포함)
  (:Line {name})                                                           철도 노선
  (:BusStop {stop_id, name, lat, lng, location}), (:BusRoute {route_id, number, region, long_name})
  (:Building {building_key, lat, lng, address, sigungu, house_type, build_year, slope_pct, slope_label})
  (:Transaction {transaction_id, deal_date, contract_type, deposit_man_won, monthly_rent_man_won, area_m2, floor})

  (:Stop)-[:PART_OF]->(:Station), (:Stop)-[:ON_LINE]->(:Line), (:Stop)-[:NEXT {line}]->(:Stop)
  (:Stop)-[:TRANSFER {seconds}]->(:Stop), (:Stop)-[:LOCATED_IN]->(:Dong)
  (:BusStop)-[:SERVED_BY]->(:BusRoute)
  (:Building)-[:IN_DONG]->(:Dong), (:Building)-[:NEAR {distance_m}]->(:Stop),
  (:Building)-[:NEAR_BUS {distance_m}]->(:BusStop), (:Transaction)-[:OF]->(:Building)

원칙: 그래프에 있는 사실만 돌려준다. 평균·중앙값·건수 같은 통계는 만들지 않는다.
  - 거리는 좌표 사이 "직선거리(m)"다. 실제 도보 경로·도보 시간이 아니다.
"""
from neo4j import GraphDatabase

from app.core.config import settings
from app.services.money import price
from app.core.ontology_rules import BUS_NEAR_RADIUS_M, NEAR_RADIUS_M, POI_CATEGORIES, POI_PROPS, POI_RADIUS_M

STATION_COVERAGE_NOTE = (
    "역·버스 데이터는 수도권 GTFS(2025년 3월 평일 시각표, 코레일 노선 포함)입니다. "
    "건물·실거래는 서울 25개 구와 서울 인접 경기 시의 연립다세대 전월세만 있습니다. "
    "거리는 직선거리이며 실제 도보 시간이 아닙니다."
)

_driver = None


def get_driver():
    global _driver
    if _driver is None:
        _driver = GraphDatabase.driver(
            settings.NEO4J_URI, auth=(settings.NEO4J_USER, settings.NEO4J_PASSWORD)
        )
    return _driver


def _run(query: str, **params) -> list[dict]:
    with get_driver().session() as session:
        return [r.data() for r in session.run(query, **params)]


def building_key(lat, lng) -> str:
    """건물 식별자. 적재 스크립트와 같은 방식: '위도,경도' (float 문자열)"""
    return f"{float(lat)},{float(lng)}"


# ── 역 ────────────────────────────────────────────────────────
def nearest_stations(lat: float, lng: float, k: int = 3) -> list[dict]:
    """좌표에서 직선거리로 가장 가까운 역 k개와 그 역을 지나는 노선. 거리는 가장 가까운 승강장 기준."""
    rows = _run(
        """
        MATCH (s:Stop)-[:PART_OF]->(st:Station)
        WITH st, min(point.distance(s.location, point({latitude: $lat, longitude: $lng}))) AS dist
        ORDER BY dist LIMIT $k
        OPTIONAL MATCH (st)<-[:PART_OF]-(:Stop)-[:ON_LINE]->(l:Line)
        RETURN st.name AS name, dist, collect(DISTINCT l.name) AS lines
        ORDER BY dist
        """,
        lat=lat, lng=lng, k=k,
    )
    return [{"역": r["name"], "직선거리_m": round(r["dist"]), "노선": sorted(r["lines"])} for r in rows]


# ── 행정동 ────────────────────────────────────────────────────
_DONG_QUERY = """
MATCH (d:Dong)
WHERE ($admin_code IS NOT NULL AND d.admin_code = $admin_code)
   OR ($name IS NOT NULL AND (d.name = $name OR d.full_name ENDS WITH $name))
OPTIONAL MATCH (d)<-[:LOCATED_IN]-(s:Stop)-[:PART_OF]->(st:Station)
OPTIONAL MATCH (s)-[:ON_LINE]->(l:Line)
WITH d, st, collect(DISTINCT l.name) AS lines
WITH d, collect(CASE WHEN st IS NULL THEN NULL ELSE {역: st.name, 노선: lines} END) AS stations
RETURN d {.*} AS dong, stations
ORDER BY dong.full_name
LIMIT 20
"""


def _format_dong(dong: dict, stations: list[dict]) -> dict:
    # 같은 역이 승강장마다 따로 잡히므로 역 이름 기준으로 노선을 합친다
    merged: dict[str, set] = {}
    for s in stations:
        merged.setdefault(s["역"], set()).update(s["노선"])
    return {
        "행정동": dong.get("name"),
        "전체_이름": dong.get("full_name"),
        "법정동": dong.get("legal_dong"),
        "동_안에_있는_역": [{"역": k, "노선": sorted(v)} for k, v in merged.items()],
    }


def get_dong(admin_code: str | None = None, name: str | None = None) -> dict | None:
    """
    행정동 정보. 행정동 코드(우선) 또는 이름으로 찾는다.
    이름은 '행운동' 또는 '관악구 행운동'처럼 뒤쪽이 일치하면 찾는다.
    같은 이름이 여러 지역에 있으면 {"후보": [...]}를 돌려준다.
    """
    rows = _run(_DONG_QUERY, admin_code=admin_code, name=name)
    if not rows:
        return None
    if len(rows) > 1:
        return {"후보": [_format_dong(r["dong"], r["stations"]) for r in rows],
                "안내": "같은 이름의 행정동이 여러 곳입니다. 어느 시군구인지 확인하세요."}
    return _format_dong(rows[0]["dong"], rows[0]["stations"])


def list_dongs(sigungu: str) -> list[dict]:
    """시군구(예: '관악구', '고양시 덕양구') 안의 행정동 목록과 각 동 안의 역."""
    rows = _run(
        """
        MATCH (d:Dong) WHERE d.sigungu CONTAINS $sigungu
        OPTIONAL MATCH (d)<-[:LOCATED_IN]-(s:Stop)-[:PART_OF]->(st:Station)
        OPTIONAL MATCH (s)-[:ON_LINE]->(l:Line)
        WITH d, st, collect(DISTINCT l.name) AS lines
        WITH d, collect(CASE WHEN st IS NULL THEN NULL ELSE {역: st.name, 노선: lines} END) AS stations
        RETURN d {.*} AS dong, stations
        ORDER BY dong.name
        """,
        sigungu=sigungu,
    )
    return [_format_dong(r["dong"], r["stations"]) for r in rows]


# ── 건물 (매물 하나 기준) ─────────────────────────────────────
def building_facts(lat: float, lng: float, tx_limit: int = 20) -> dict | None:
    """
    매물 좌표의 건물에 대해 그래프에 있는 사실:
      같은 건물의 실거래(최근 순), NEAR 역(NEAR_RADIUS_M 이내), NEAR_BUS 버스 노선(BUS_NEAR_RADIUS_M 이내)
    """
    key = building_key(lat, lng)
    b = _run("MATCH (b:Building {building_key: $key}) RETURN b {.*} AS b", key=key)
    if not b:
        return None
    b = b[0]["b"]

    txs = _run(
        """
        MATCH (t:Transaction)-[:OF]->(:Building {building_key: $key})
        RETURN t {.*} AS t ORDER BY t.deal_date DESC LIMIT $limit
        """,
        key=key, limit=tx_limit,
    )
    stations = _run(
        """
        MATCH (:Building {building_key: $key})-[n:NEAR]->(s:Stop)-[:PART_OF]->(st:Station)
        OPTIONAL MATCH (s)-[:ON_LINE]->(l:Line)
        WITH st, min(n.distance_m) AS dist, collect(DISTINCT l.name) AS lines
        RETURN st.name AS name, dist, lines ORDER BY dist
        """,
        key=key,
    )
    buses = _run(
        """
        MATCH (:Building {building_key: $key})-[n:NEAR_BUS]->(bs:BusStop)-[:SERVED_BY]->(r:BusRoute)
        WITH r.number AS number, min(n.distance_m) AS dist, collect(DISTINCT bs.name)[0] AS stop_name
        RETURN number, dist, stop_name ORDER BY dist, number
        """,
        key=key,
    )
    return {
        "건물": {"주소": b.get("address"), "주택유형": b.get("house_type"), "건축연도": b.get("build_year"),
                 "경사도": {"pct": b.get("slope_pct"), "분류": b.get("slope_label")} if b.get("slope_pct") is not None else None},
        "같은_건물_실거래": [
            {"계약일": str(t["t"].get("deal_date")),
             "가격": price(t["t"].get("contract_type"), t["t"].get("deposit_man_won"), t["t"].get("monthly_rent_man_won")),
             "면적_m2": t["t"].get("area_m2"), "층": t["t"].get("floor")}
            for t in txs
        ],
        f"{POI_RADIUS_M}m_안의_가게_수": (
            {ko: b[POI_PROPS[key]] for key, ko, *_ in POI_CATEGORIES if POI_PROPS[key] in b} or None),
        f"{NEAR_RADIUS_M}m_안의_역": [{"역": r["name"], "직선거리_m": r["dist"], "노선": sorted(r["lines"])} for r in stations],
        f"{BUS_NEAR_RADIUS_M}m_안의_버스노선": [{"노선": r["number"], "정류장": r["stop_name"], "직선거리_m": r["dist"]}
                                         for r in buses],
    }


# ── 역 반경 조건 검색 ─────────────────────────────────────────
def search_near_station(station: str, radius_m: int = 500, contract_type: str | None = None,
                        max_deposit: int | None = None, max_monthly: int | None = None,
                        min_build_year: int | None = None, limit: int = 15) -> dict:
    """
    역 이름(예: '신림') 직선 radius_m 안의 건물 중 조건에 맞는 실거래가 있는 건물.
    가까운 순. 건물마다 조건에 맞는 최근 거래 3건을 같이 준다. (건수·평균은 만들지 않음)
    """
    radius_m = min(int(radius_m), NEAR_RADIUS_M)   # NEAR 관계가 NEAR_RADIUS_M까지만 있음
    name = station.removesuffix("역").strip()
    rows = _run(
        """
        MATCH (st:Station) WHERE st.name = $name
        MATCH (st)<-[:PART_OF]-(:Stop)<-[n:NEAR]-(b:Building)
        WHERE n.distance_m <= $radius AND ($min_year IS NULL OR b.build_year >= $min_year)
        WITH st, b, min(n.distance_m) AS dist
        MATCH (t:Transaction)-[:OF]->(b)
        WHERE ($ct IS NULL OR t.contract_type = $ct)
          AND ($max_dep IS NULL OR t.deposit_man_won <= $max_dep)
          AND ($max_mon IS NULL OR t.monthly_rent_man_won <= $max_mon)
        WITH st, b, dist, t ORDER BY t.deal_date DESC
        WITH st, b, dist, collect(t {.*})[..3] AS txs
        RETURN st.station_key AS station_key, b {.address, .house_type, .build_year} AS b, dist, txs
        ORDER BY dist LIMIT $limit
        """,
        name=name, radius=radius_m, min_year=min_build_year, ct=contract_type,
        max_dep=max_deposit, max_mon=max_monthly, limit=limit,
    )
    return {
        "역": name,
        "반경_m": radius_m,
        "건물": [
            {"역_구분": r["station_key"], "주소": r["b"]["address"], "주택유형": r["b"]["house_type"],
             "건축연도": r["b"]["build_year"], "역까지_직선거리_m": r["dist"],
             "조건에_맞는_최근_거래": [
                 {"계약일": str(t.get("deal_date")),
                  "가격": price(t.get("contract_type"), t.get("deposit_man_won"), t.get("monthly_rent_man_won")),
                  "면적_m2": t.get("area_m2")} for t in r["txs"]]}
            for r in rows
        ],
        "안내": f"반경은 최대 {NEAR_RADIUS_M}m까지 가능합니다. 결과는 가까운 순 최대 {limit}개 건물입니다.",
    }
