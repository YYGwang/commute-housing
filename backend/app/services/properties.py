"""
PostGIS ST_Within 공간 쿼리 — 이소크론 폴리곤 내 매물 검색
pgvector 코사인 유사도 — 자연어 시맨틱 검색
"""
import json
from typing import Optional
from openai import AsyncOpenAI
from app.db.database import get_pool
from app.core.config import settings


async def find_properties_in_geojson(
    geojson: dict,
    contract_type: Optional[str] = None,          # '전세' | '월세' | None (전체)
    max_deposit_man_won: Optional[int] = None,    # 보증금 상한 (만원)
    max_monthly_rent_man_won: Optional[int] = None,  # 월세 상한 (만원)
    limit: int = 50,
) -> list[dict]:
    """
    ODsay가 반환한 GeoJSON(MultiPolygon)을 PostGIS에 전달해
    해당 영역 안에 있는 매물을 ST_Within으로 필터링합니다.

    :param geojson: ODsay searchPubTransIsochrone 결과 GeoJSON
    :param contract_type: '전세' | '월세' | None
    :param max_deposit_man_won: 보증금 최대 (만원)
    :param max_monthly_rent_man_won: 월세 최대 (만원)
    :param limit: 최대 반환 건수
    :return: 매물 목록
    """
    pool = await get_pool()

    # ODsay는 FeatureCollection을 반환 — ST_GeomFromGeoJSON은 Geometry만 받으므로 추출
    if geojson.get("type") == "FeatureCollection":
        features = geojson.get("features", [])
        if not features:
            return []
        geometry = features[0]["geometry"]
    elif geojson.get("type") == "Feature":
        geometry = geojson["geometry"]
    else:
        geometry = geojson  # 이미 Geometry 객체인 경우

    geojson_str = json.dumps(geometry)

    conditions = ["ST_Within(geom, ST_GeomFromGeoJSON($1))"]
    params: list = [geojson_str]
    idx = 2  # 다음 파라미터 번호

    if contract_type:
        conditions.append(f"contract_type = ${idx}")
        params.append(contract_type)
        idx += 1

    if max_deposit_man_won is not None:
        conditions.append(f"deposit_man_won <= ${idx}")
        params.append(max_deposit_man_won)
        idx += 1

    if max_monthly_rent_man_won is not None:
        conditions.append(f"monthly_rent_man_won <= ${idx}")
        params.append(max_monthly_rent_man_won)
        idx += 1

    where_clause = " AND ".join(conditions)

    params.append(limit)
    query = f"""
        SELECT
            id,
            sigungu,
            dong,
            jibun,
            full_address,
            floor,
            area_m2,
            deposit_man_won,
            monthly_rent_man_won,
            contract_type,
            deal_date::text AS deal_date,
            build_year,
            lat,
            lng
        FROM properties
        WHERE {where_clause}
        ORDER BY deal_date DESC NULLS LAST
        LIMIT ${idx}
    """

    async with pool.acquire() as conn:
        rows = await conn.fetch(query, *params)

    return [dict(row) for row in rows]


async def semantic_search_properties(
    query: str,
    limit: int = 10,
    min_similarity: float = 0.25,
) -> list[dict]:
    """
    자연어 쿼리를 임베딩으로 변환 후 pgvector 코사인 유사도로 매물 검색.
    min_similarity 미만인 결과는 반환하지 않음 (낮은 유사도 = 의미 없는 결과).

    :param query: 자연어 검색어 (예: "역세권 조용한 동네 카페 가까운")
    :param limit: 반환할 최대 매물 수
    :param min_similarity: 최소 유사도 (0~1, 기본 0.25)
    :return: 유사도 높은 순 매물 목록
    """
    # 1) 검색어 → 임베딩 벡터
    openai = AsyncOpenAI(api_key=settings.OPENAI_API_KEY)
    resp   = await openai.embeddings.create(model="text-embedding-3-small", input=query)
    vector = resp.data[0].embedding

    # 2) pgvector 코사인 유사도 검색 + 임계값 필터
    pool = await get_pool()
    async with pool.acquire() as conn:
        rows = await conn.fetch(
            """
            SELECT
                id, sigungu, dong, jibun, full_address, floor, area_m2,
                deposit_man_won, monthly_rent_man_won, contract_type,
                deal_date::text AS deal_date, build_year, lat, lng,
                description,
                1 - (embedding <=> $1) AS similarity
            FROM properties
            WHERE embedding IS NOT NULL
              AND 1 - (embedding <=> $1) >= $3
            ORDER BY embedding <=> $1
            LIMIT $2
            """,
            vector, limit, min_similarity
        )

    return [dict(row) for row in rows]
