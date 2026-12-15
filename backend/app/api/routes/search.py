from typing import Optional
from fastapi import APIRouter, HTTPException, Query
from app.services.properties import semantic_search_properties
from app.services.commute_search import dong_items, search_reachable

router = APIRouter(prefix="/search", tags=["search"])


@router.get("/reachable-area")
async def search_reachable_area(
    address: str = Query(..., description="도착지(회사·학교) 주소 또는 장소명 (예: 강남역)"),
    search_time: int = Query(30, ge=10, le=90, description="통근 시간 (분, 10~90)"),
    search_method: int = Query(2, ge=2, le=4, description="이동 수단 (2: 지하철+버스, 3: 버스만, 4: 지하철만)"),
    arrive_by: str = Query("09:00", pattern=r"^\d{1,2}:\d{2}$", description="도착 시각 (HH:MM, 기본 09:00)"),
    # 매물 필터
    contract_type: Optional[str] = Query(None, description="계약 유형 필터: '전세' 또는 '월세' (미입력 시 전체)"),
    max_deposit: Optional[int] = Query(None, description="보증금 상한 (만원, 예: 50000 = 5억)"),
    max_monthly_rent: Optional[int] = Query(None, description="월세 상한 (만원, 예: 100 = 100만원)"),
    property_limit: int = Query(50, ge=1, le=200, description="반환할 최대 매물 수"),
    # 추가 필터 (실거래 신고 데이터에 있는 항목)
    house_type: Optional[str] = Query(None, pattern="^(다세대|연립)$", description="주택 유형: 다세대 / 연립"),
    min_area: Optional[float] = Query(None, ge=0, description="전용면적 하한 (㎡)"),
    max_area: Optional[float] = Query(None, gt=0, description="전용면적 상한 (㎡, 미만)"),
    min_build_year: Optional[int] = Query(None, ge=1900, le=2100, description="건축연도 하한"),
    min_floor: Optional[int] = Query(None, ge=-2, le=60, description="층 하한 (반지하 = -1)"),
    deal_months: Optional[int] = Query(None, ge=1, le=60, description="최근 N개월 거래만 (데이터의 가장 최근 계약일 기준)"),
):
    """
    도착지와 도착 시각을 입력하면:
    1. 우리 통근 계산기(GTFS 시각표, 버스+지하철)로 그 시간 안에 도착할 수 있는 영역(GeoJSON) 반환
    2. 매물마다 실제 통근 시간(commute_min)을 계산해 search_time 안의 매물을 통근 시간 순으로 반환

    사용 예시:
    - 강남역에 9시 도착, 30분 안, 전세: address=강남역&search_time=30&contract_type=전세
    - 판교역에 8시 30분 도착, 45분 안: address=판교역&search_time=45&arrive_by=08:30
    """
    try:
        return await search_reachable(
            address=address, search_time=search_time, search_method=search_method,
            arrive_by=arrive_by, contract_type=contract_type, max_deposit=max_deposit,
            max_monthly_rent=max_monthly_rent, limit=property_limit,
            extra={"house_type": house_type, "min_area": min_area, "max_area": max_area,
                   "min_build_year": min_build_year, "min_floor": min_floor, "deal_months": deal_months},
        )
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"통근 검색 오류: {str(e)}")


@router.get("/reachable-area/dong")
async def search_reachable_dong(
    search_id: str = Query(..., description="통근 검색 응답의 search_id"),
    dong_code: str = Query(..., description="행정동 코드 (응답 areas 의 동_코드)"),
    offset: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=200),
):
    """통근 검색 결과 중 한 동의 거래를 통근 짧은 순으로. 서버가 다시 켜져 검색 결과가 사라졌으면 410 (다시 검색)"""
    data = await dong_items(search_id, dong_code, offset, limit)
    if data is None:
        raise HTTPException(status_code=410, detail="검색 결과가 만료됐어요. 다시 검색해 주세요.")
    return data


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
