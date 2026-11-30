"""
AI 상담 에이전트의 노드 함수들.

각 함수는 독립된 "노드"로, (모델에게 줄 요약 결과 dict, 프론트 액션 payload|None)를
반환하는 동일한 인터페이스를 따른다. chat_agent.py의 오케스트레이터(GPT-4o 라우터)가
사용자 발화를 보고 어떤 노드를 호출할지 결정한 뒤 이 함수들을 실행한다.

지금은 오케스트레이터가 GPT-4o의 함수 호출(tool calling)로 라우팅을 담당하지만,
노드 자체는 오케스트레이터 구현과 분리되어 있어 향후 명시적 그래프(예: 조건부 분기,
여러 노드를 동시에 fan-out/fan-in)로 확장할 때도 이 함수들을 그대로 재사용할 수 있다.
"""
from app.db.database import get_pool
from app.services.geocode import geocode_flexible, reverse_region
from app.services.properties import semantic_search_properties
from app.services.commute_search import search_reachable
from app.services import valuation
from app.services.amenities import get_nearby_amenities
from app.services import neighborhood_ontology
from app.services.graph_query import answer_with_graph
from app.services.recommend import recommend
from app.services.money import price


# ── 노드: 통근 기반 매물 검색 ────────────────────────────────
async def commute_search_node(args: dict):
    # 도착지 기준 통근 계산기(GTFS 시각표, 버스+지하철)로 검색 — 화면의 통근 검색과 같은 함수
    result = await search_reachable(
        address=args["address"],
        search_time=args.get("search_time", 30),
        search_method=args.get("search_method", 2),
        arrive_by=args.get("arrive_by", "09:00"),
        contract_type=args.get("contract_type"),
        max_deposit=args.get("max_deposit"),
        max_monthly_rent=args.get("max_monthly"),
        limit=100,
    )
    properties = result["properties"]["items"]
    coords = {"x": result["departure"]["x"], "y": result["departure"]["y"],
              "address": result["query"]["resolved_address"]}
    action = {
        "type": "commute_search",
        "properties": properties,
        "geojson": result["geojson"],
        "departure": {"x": coords["x"], "y": coords["y"]},
        "searchMethod": args.get("search_method", 2),
        "filters": {
            "address": coords["address"],
            "searchTime": args.get("search_time", 30),
            "contractType": args.get("contract_type"),
            "maxDeposit": args.get("max_deposit"),
            "maxMonthly": args.get("max_monthly"),
        },
    }
    # 구별 건수 집계 — GPT에게는 매물 100건 전체가 아니라 이 요약만 텍스트로 전달되므로,
    # "이 중에 OO구 있어?" 같은 후속 질문에 정확히 답하려면 상위 5개 샘플만으론 부족하다.
    sigungu_counts: dict[str, int] = {}
    for p in properties:
        key = p.get("sigungu") or "구 정보 없음"
        sigungu_counts[key] = sigungu_counts.get(key, 0) + 1
    sigungu_counts = dict(sorted(sigungu_counts.items(), key=lambda kv: -kv[1]))

    summary = {
        "resolved_address": coords["address"],
        "total": result["properties"]["total"],   # 조건에 맞는 전체 건수 (아래 구별_건수는 가까운 100건 기준)
        "구별_건수": sigungu_counts,
        # GPT에는 사람이 읽는 가격 표기를 같이 준다 (만원 단위 변환 실수 방지)
        "sample": [{**p, "가격": price(p["contract_type"], p["deposit_man_won"], p["monthly_rent_man_won"])}
                   for p in properties[:5]],
    }
    return summary, action


# ── 노드: 자연어(시맨틱) 매물 검색 ───────────────────────────
async def semantic_search_node(args: dict):
    items = await semantic_search_properties(query=args["query"], limit=args.get("limit", 10))
    action = {
        "type": "semantic_search",
        "properties": items,
        "filters": {"query": args["query"], "minSim": 0.25},
    }
    return {"total": len(items), "sample": items[:5]}, action


# ── 노드: 지역 시세 통계 (서울 전역) ──────────────────────────
async def area_stats_node(args: dict):
    try:
        data = await valuation.get_search_summary_stats(
            args["sigungu"], args["dong"], args["house_type"], args.get("price_tier")
        )
        return data, None
    except ValueError as e:
        return {"error": str(e)}, None


# ── 노드: 개별 매물 적정가 판별 ("내 모델" — XGBoost + LoRA 리포트) ──
async def property_valuation_node(args: dict):
    try:
        data = await valuation.get_property_eval(args["property_id"])
        return data, None
    except ValueError as e:
        return {"error": str(e)}, None


# ── 노드: 주변 상권 조회 (카카오 로컬 카테고리 검색, app.services.amenities 공유) ──
async def amenity_node(args: dict):
    """
    매물 id 또는 주소/장소명 주변의 상권(편의점/음식점/카페/대형마트/지하철역)을
    카카오 로컬 API로 실제 조회한다. (목데이터 아님 — 실시간 API 호출)
    """
    radius_m = args.get("radius_m") or 500

    if args.get("property_id"):
        pool = await get_pool()
        async with pool.acquire() as conn:
            row = await conn.fetchrow(
                "SELECT lat, lng, dong, full_address FROM properties WHERE id = $1",
                args["property_id"],
            )
        if row is None:
            return {"error": f"매물을 찾을 수 없습니다 (id={args['property_id']})"}, None
        lat, lng = float(row["lat"]), float(row["lng"])
        label = row["dong"] or row["full_address"]
    elif args.get("address"):
        coords = await geocode_flexible(args["address"])
        lat, lng = coords["y"], coords["x"]
        label = coords["address"]
    else:
        return {"error": "property_id 또는 address 중 하나가 필요합니다."}, None

    data = await get_nearby_amenities(lat, lng, radius_m)
    # GPT에는 개수 + 가까운 10곳 이름·거리만 (장소가 최대 45곳 × 업종이라 그대로 주면 너무 길다). 화면(action)에는 전부
    slim = {
        k: ({"개수": v["개수"], "가까운_곳": [{"이름": p["이름"], "거리_m": p["거리_m"]} for p in v["장소"][:10]]}
            if "error" not in v else v)
        for k, v in data["상권_정보"].items()
    }
    summary = {"기준_위치": label, "반경_m": data["반경_m"], "상권_정보": slim}
    action = {
        "type": "amenity_lookup",
        "location": {"label": label, "lat": lat, "lng": lng},
        "radiusM": data["반경_m"],
        "amenities": data["상권_정보"],
    }
    return summary, action


async def _property_location(property_id: int):
    pool = await get_pool()
    async with pool.acquire() as conn:
        return await conn.fetchrow(
            """SELECT id, full_address, admin_dong_code, lat, lng, slope_pct, slope_label
               FROM properties WHERE id = $1""",
            property_id,
        )


# ── 노드: 동네·교통 온톨로지 조회 (Neo4j 그래프, 매물 중심) ──
async def neighborhood_ontology_node(args: dict):
    """
    매물(또는 주소)을 기준으로 온톨로지 그래프에서 사실만 읽어온다.
      - 가장 가까운 역 3개 (직선거리)와 각 역을 지나는 노선
      - 매물이 속한 행정동과, 그 동 안에 있는 역
      - 매물 지점의 경사도 (properties 테이블, 관악구만)
    dong만 주면 그 행정동 정보, sigungu만 주면 그 시군구의 행정동 목록.
    """
    try:
        # 1) 기준 위치 정하기
        if args.get("property_id"):
            row = await _property_location(args["property_id"])
            if row is None:
                return {"error": f"매물을 찾을 수 없습니다 (id={args['property_id']})"}, None
            lat, lng = float(row["lat"]), float(row["lng"])
            base = {
                "기준": f"매물 {row['id']}",
                "주소": row["full_address"],
                "경사도": (
                    {"pct": row["slope_pct"], "분류": row["slope_label"]}
                    if row["slope_pct"] is not None else None
                ),
            }
            admin_code = row["admin_dong_code"]
            if admin_code is None:
                region = await reverse_region(lat, lng)
                admin_code = region and region["admin_code"]
        elif args.get("address"):
            coords = await geocode_flexible(args["address"])
            lat, lng = coords["y"], coords["x"]
            base = {"기준": coords["address"]}
            region = await reverse_region(lat, lng)
            admin_code = region and region["admin_code"]
        elif args.get("dong"):
            dong = neighborhood_ontology.get_dong(name=args["dong"])
            if dong is None:
                return {"error": f"'{args['dong']}' 행정동 데이터가 없습니다.",
                        "안내": neighborhood_ontology.STATION_COVERAGE_NOTE}, None
            return {**dong, "안내": neighborhood_ontology.STATION_COVERAGE_NOTE}, None
        elif args.get("sigungu"):
            dongs = neighborhood_ontology.list_dongs(args["sigungu"])
            return {"시군구": args["sigungu"], "행정동_목록": dongs,
                    "안내": neighborhood_ontology.STATION_COVERAGE_NOTE}, None
        else:
            return {"error": "property_id, address, dong, sigungu 중 하나가 필요합니다."}, None

        # 2) 그래프에서 사실 읽기
        result = {
            **base,
            "가까운_역": neighborhood_ontology.nearest_stations(lat, lng, k=3),
            "가까운_역_주의": "기준점 주변 역일 뿐 행정동 안에 있다는 뜻이 아닙니다. 동 안의 역은 행정동.동_안에_있는_역을 보세요.",
            "행정동": neighborhood_ontology.get_dong(admin_code=admin_code) if admin_code else None,
            "안내": neighborhood_ontology.STATION_COVERAGE_NOTE,
        }
        if result["행정동"] is None:
            result["행정동"] = "그래프에 없는 행정동입니다 (매물이나 역이 없는 지역)"
        return result, None
    except Exception as e:
        return {"error": f"온톨로지 조회 실패: {e}"}, None


# ── 노드: 매물 건물의 그래프 사실 (같은 건물 실거래, 근처 역·버스 노선) ──
async def building_graph_node(args: dict):
    try:
        row = await _property_location(args["property_id"])
        if row is None:
            return {"error": f"매물을 찾을 수 없습니다 (id={args['property_id']})"}, None
        facts = neighborhood_ontology.building_facts(float(row["lat"]), float(row["lng"]))
        if facts is None:
            return {"error": "그래프에 이 매물의 건물이 없습니다 (적재 범위 밖)."}, None
        return {"기준": f"매물 {row['id']}", **facts, "안내": neighborhood_ontology.STATION_COVERAGE_NOTE}, None
    except Exception as e:
        return {"error": f"건물 조회 실패: {e}"}, None


# ── 노드: 역 반경 조건 검색 (그래프) ──
async def station_area_search_node(args: dict):
    try:
        data = neighborhood_ontology.search_near_station(
            station=args["station"],
            radius_m=args.get("radius_m") or 500,
            contract_type=args.get("contract_type"),
            max_deposit=args.get("max_deposit"),
            max_monthly=args.get("max_monthly"),
            min_build_year=args.get("min_build_year"),
        )
        if not data["건물"]:
            data["결과"] = "조건에 맞는 건물이 없습니다 (역 이름이 그래프와 다르거나 조건이 좁을 수 있음)."
        return data, None
    except Exception as e:
        return {"error": f"역 반경 검색 실패: {e}"}, None


# ── 노드: 그래프 자유 질문 (Text2Cypher, 읽기 전용) ──
async def graph_query_node(args: dict):
    try:
        return await answer_with_graph(args["question"]), None
    except Exception as e:
        return {"error": f"그래프 질의 실패: {e}"}, None


# ── 노드: AI 중개인 추천 (조건 → 거르기 → 동네로 묶기 → 근거) ──
async def recommend_node(args: dict):
    result = await recommend(
        destination=args["destination"],
        max_minutes=args.get("max_minutes", 60),
        search_method=args.get("search_method", 2),
        contract_type=args.get("contract_type"),
        max_deposit=args.get("max_deposit"),
        max_monthly=args.get("max_monthly"),
        preferences=args.get("preferences"),
    )
    m = result.pop("_map")
    action = {
        "type": "commute_search",
        "recommendation": result,          # 화면의 "추천 동네" 카드용 (GPT에 준 것과 같은 사실)
        "total": m.get("total"),
        "properties": m["properties"],
        "geojson": m["geojson"],
        "departure": m["departure"],
        "searchMethod": args.get("search_method", 2),
        "filters": {
            "address": result["조건"]["도착지"],
            "searchTime": args.get("max_minutes", 60),
            "contractType": args.get("contract_type"),
            "maxDeposit": args.get("max_deposit"),
            "maxMonthly": args.get("max_monthly"),
        },
    }
    return result, action
