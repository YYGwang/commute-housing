from typing import Optional
from fastapi import APIRouter, HTTPException, Query
from app.services.geocode import geocode_address
from app.services.odsay import get_isochrone
from app.services.properties import find_properties_in_geojson, semantic_search_properties

router = APIRouter(prefix="/search", tags=["search"])


@router.get("/reachable-area")
async def search_reachable_area(
    address: str = Query(..., description="출발지 주소 또는 장소명 (예: 강남역)"),
    search_time: int = Query(30, ge=10, le=90, description="통근 시간 (분, 10~90)"),
    search_method: int = Query(2, ge=2, le=4, description="이동 수단 (2: 지하철+버스, 3: 버스만, 4: 지하철만)"),
    # 매물 필터
    contract_type: Optional[str] = Query(None, description="계약 유형 필터: '전세' 또는 '월세' (미입력 시 전체)"),
    max_deposit: Optional[int] = Query(None, description="보증금 상한 (만원, 예: 50000 = 5억)"),
    max_monthly_rent: Optional[int] = Query(None, description="월세 상한 (만원, 예: 100 = 100만원)"),
    property_limit: int = Query(50, ge=1, le=200, description="반환할 최대 매물 수"),
):
    """
    주소를 입력하면:
    1. 해당 위치에서 지정 시간 내 대중교통으로 도달 가능한 영역(GeoJSON) 반환
    2. 해당 영역 내 단독다가구 전월세 매물 반환 (PostGIS ST_Within)

    사용 예시:
    - 강남역 30분 내 전세 매물: address=강남역&search_time=30&contract_type=전세
    - 판교역 45분 내 월세 10만원 이하: address=판교역&search_time=45&contract_type=월세&max_monthly_rent=100
    """
    # 1. 주소 → 좌표
    try:
        coords = await geocode_address(address)
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"지오코딩 오류: {str(e)}")

    # 2. 좌표 → 이소크론 GeoJSON
    try:
        geojson = await get_isochrone(
            x=coords["x"],
            y=coords["y"],
            search_time=search_time,
            search_method=search_method,
        )
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"경로 탐색 오류: {str(e)}")

    # 3. 이소크론 내 매물 검색 (DB에 데이터 없으면 빈 배열)
    properties = []
    try:
        properties = await find_properties_in_geojson(
            geojson=geojson,
            contract_type=contract_type,
            max_deposit_man_won=max_deposit,
            max_monthly_rent_man_won=max_monthly_rent,
            limit=property_limit,
        )
    except Exception as e:
        # DB 연결 실패 등은 매물 없음으로 처리 (이소크론 결과는 정상 반환)
        properties = []

    return {
        "query": {
            "address": address,
            "resolved_address": coords["address"],
            "search_time": search_time,
            "search_method": search_method,
            "contract_type": contract_type,
            "max_deposit_man_won": max_deposit,
            "max_monthly_rent_man_won": max_monthly_rent,
        },
        "departure": {
            "x": coords["x"],
            "y": coords["y"],
        },
        "geojson": geojson,
        "properties": {
            "total": len(properties),
            "items": properties,
        },
    }


@router.get("/semantic")
async def search_semantic(
    q: str = Query(..., description="자연어 검색어 (예: 강남구 역세권 조용한 동네)"),
    limit: int = Query(10, ge=1, le=50, description="반환할 최대 매물 수"),
    min_similarity: float = Query(0.25, ge=0.0, le=1.0, description="최소 유사도 (기본 0.25, 낮출수록 결과 많아짐)"),
):
    """
    자연어로 매물을 검색합니다.
    유사도가 min_similarity 미만인 결과는 반환하지 않습니다.

    사용 예시:
    - /api/search/semantic?q=강남구 조용한 동네
    - /api/search/semantic?q=강남구 카페 가깝고 학교 근처 전세
    """
    try:
        items = await semantic_search_properties(query=q, limit=limit, min_similarity=min_similarity)
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"시맨틱 검색 오류: {str(e)}")

    return {
        "query": q,
        "min_similarity": min_similarity,
        "total": len(items),
        "items": items,
    }
