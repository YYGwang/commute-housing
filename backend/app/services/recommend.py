"""
AI 중개인 추천 (조건 → 거르기 → 동네로 묶기 → 근거).

  1) 꼭 지킬 조건으로 거르기: 도착지·통근 시간(우리 계산기) + 계약 유형·보증금·월세 상한(실거래)
  2) 건물로 묶기: 같은 좌표 거래 = 한 건물 (R1). 그래프에서 건물의 주변 가게 수(R14)를 가져온다
  3) 동네로 묶기: 건물의 행정동 기준
  4) 동네 순서: ★ 순위 방식은 아직 정하지 않았다 (회의 후 결정).
     지금은 임시로 "그 동네에서 가장 짧은 통근 시간" 순. 선호 조건(카페 등)은 순서에 쓰지 않고 사실로만 보여준다
  5) 근거: 동네마다 대표 건물 하나의 실제 경로(우리 계산기)와 주변 가게 수, 조건에 맞는 실거래

평균·중앙값·거래 건수 같은 통계는 만들지 않는다 (R6). 주변 가게 수는 건물 기준 사실이라 쓴다 (R14).
"""
from collections import defaultdict
from typing import Optional

from app.core.ontology_rules import POI_CATEGORIES, POI_NEAR_PROPS, POI_PROPS, POI_RADIUS_M
from app.services import neighborhood_ontology
from app.services.commute_search import route_for, search_reachable
from app.services.money import price, won

POI_BY_NAME = {ko: key for key, ko, *_ in POI_CATEGORIES}   # "카페" → "cafe"
MAX_DONGS = 5
BUILDINGS_PER_DONG = 3
TX_PER_BUILDING = 2


def _poi_counts(keys: list[str]) -> dict[str, dict]:
    """building_key들의 주변 가게 수(R14)와 업종별 가장 가까운 가게 거리(R15) (그래프에서). 없는 건물은 빠진다."""
    if not keys:
        return {}
    props = list(POI_PROPS.values()) + list(POI_NEAR_PROPS.values())
    rows = neighborhood_ontology._run(
        "UNWIND $keys AS k MATCH (b:Building {building_key: k}) RETURN k, b {" + ", ".join(f".{p}" for p in props) + "} AS p",
        keys=keys,
    )
    return {r["k"]: r["p"] for r in rows}


def _route_summary(route: dict) -> str:
    """'도보 3분 → 5511 버스 12분 → 서울2호선 18분' 같은 한 줄 요약
    (이어지는 도보 구간은 합치고, 1분 미만 도보는 생략)"""
    parts, walk = [], 0
    for leg in route.get("경로", []) + [{"수단": "끝"}]:
        if leg["수단"].startswith("도보"):
            walk += leg.get("분", 0)
            continue
        if walk >= 1:
            parts.append(f"도보 {walk}분")
        walk = 0
        if leg["수단"] == "끝":
            break
        else:
            wait = f"(대기 {leg['기다림_분']}분)" if leg.get("기다림_분") else ""
            parts.append(f"{leg['노선']} {leg['수단']} {leg['분']}분{wait}")
    return " → ".join(parts)


async def recommend(
    destination: str,
    max_minutes: int = 60,
    search_method: int = 2,
    contract_type: Optional[str] = None,
    max_deposit: Optional[int] = None,
    max_monthly: Optional[int] = None,
    preferences: Optional[list[str]] = None,
) -> dict:
    prefs = [p for p in (preferences or []) if p in POI_BY_NAME]
    unknown = [p for p in (preferences or []) if p not in POI_BY_NAME]

    found = await search_reachable(
        address=destination, search_time=max_minutes, search_method=search_method,
        contract_type=contract_type, max_deposit=max_deposit, max_monthly_rent=max_monthly, limit=100_000,
    )
    rows = found["properties"]["items"]
    dest = found["departure"]

    # 건물(같은 좌표)로 묶기
    buildings: dict[str, dict] = {}
    for r in rows:
        key = neighborhood_ontology.building_key(r["lat"], r["lng"])
        b = buildings.setdefault(key, {
            "key": key, "lat": float(r["lat"]), "lng": float(r["lng"]), "address": r["full_address"],
            "commute_min": r["commute_min"], "build_year": r["build_year"],
            "dong_code": r["admin_dong_code"], "dong": r["admin_dong"], "sigungu": r["admin_sigungu"],
            "txs": [],
        })
        b["txs"].append(r)   # rows가 최근 거래 순이라 앞쪽이 최근

    pois = _poi_counts(list(buildings))

    # 동네(행정동)로 묶기
    dongs: dict[str, list] = defaultdict(list)
    for b in buildings.values():
        dongs[b["dong_code"] or "미확인"].append(b)
    for blist in dongs.values():
        blist.sort(key=lambda b: b["commute_min"])

    # ★ 임시 순서: 그 동네에서 가장 짧은 통근 시간 (순위 방식은 회의 후 결정)
    ordered = sorted(dongs.items(), key=lambda kv: kv[1][0]["commute_min"])[:MAX_DONGS]

    result_dongs = []
    for code, blist in ordered:
        top = blist[:BUILDINGS_PER_DONG]
        route = route_for(top[0]["lat"], top[0]["lng"], dest["y"], dest["x"], search_method=search_method)
        result_dongs.append({
            "동네": f"{top[0]['sigungu'] or ''} {top[0]['dong'] or '(행정동 미확인)'}".strip(),
            "가장_짧은_통근_분": top[0]["commute_min"],
            "대표_경로": {"건물": top[0]["address"], "소요_분": route.get("소요_분"), "경로": _route_summary(route)},
            "건물": [
                {
                    "주소": b["address"],
                    "통근_분": b["commute_min"],
                    "건축연도": b["build_year"],
                    f"{POI_RADIUS_M}m_안_가게_수": (
                        {ko: pois.get(b["key"], {}).get(POI_PROPS[POI_BY_NAME[ko]]) for ko in prefs} or None),
                    "조건에_맞는_최근_실거래": [
                        {"계약일": t["deal_date"],
                         "가격": price(t["contract_type"], t["deposit_man_won"], t["monthly_rent_man_won"]),
                         "면적_m2": float(t["area_m2"]) if t["area_m2"] is not None else None, "매물_id": t["id"]}
                        for t in b["txs"][:TX_PER_BUILDING]
                    ],
                }
                for b in top
            ],
        })

    return {
        "조건": {"도착지": found["query"]["resolved_address"], "통근_분_이내": max_minutes,
                 "계약": contract_type, "보증금_상한": won(max_deposit), "월세_상한": won(max_monthly),
                 "선호": prefs, "모르는_선호": unknown or None},
        "동네": result_dongs,
        "안내": ("동네 순서는 임시로 '가장 짧은 통근 시간' 순입니다(선호 조건 반영 순위는 아직 없음). "
                 f"가게 수는 건물에서 직선 {POI_RADIUS_M}m 안의 수입니다. 실거래는 과거 계약이며 지금 나온 매물이 아닙니다. "
                 "통근 시간은 평일 오전 9시 도착 기준 시각표 계산입니다."),
        # 지도 표시용 (프론트 액션)
        "_map": {"properties": rows[:200], "geojson": found["geojson"], "departure": dest,
                 "total": found["properties"]["total"]},
    }
