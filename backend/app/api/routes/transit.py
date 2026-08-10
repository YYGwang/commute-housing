from fastapi import APIRouter, HTTPException, Query
from app.services.odsay import get_isochrone

router = APIRouter(prefix="/transit", tags=["transit"])


@router.get("/reachable-area")
async def reachable_area(
    x: float = Query(..., description="출발지 경도 (예: 127.0276)"),
    y: float = Query(..., description="출발지 위도 (예: 37.4979)"),
    search_time: int = Query(30, ge=10, le=90, description="탐색 시간 (분, 10~90)"),
    search_method: int = Query(2, ge=2, le=4, description="탐색 방법 (2: 지하철+버스, 3: 버스만, 4: 지하철만)"),
):
    """
    출발지 좌표와 이동 시간을 입력받아 도달 가능한 영역(GeoJSON)을 반환합니다.
    """
    try:
        geojson = await get_isochrone(x=x, y=y, search_time=search_time, search_method=search_method)
        return {
            "departure": {"x": x, "y": y},
            "search_time": search_time,
            "search_method": search_method,
            "geojson": geojson,
        }
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"서버 오류: {str(e)}")
