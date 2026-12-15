from fastapi import APIRouter, HTTPException, Query
from app.services.commute_search import route_options

router = APIRouter(prefix="/search", tags=["search"])


@router.get("/route_options")
async def get_route_options(
    sx: float = Query(..., description="출발지 경도 (매물 위치)"),
    sy: float = Query(..., description="출발지 위도 (매물 위치)"),
    ex: float = Query(..., description="도착지 경도 (직장·학교)"),
    ey: float = Query(..., description="도착지 위도 (직장·학교)"),
    search_method: int = Query(2, ge=2, le=4, description="2: 지하철+버스, 3: 버스만, 4: 지하철만"),
):
    """매물 → 도착지 '가는 방법' 여러 개: 가장 빠름 / 환승 적은 순 / 지하철만 / 버스만 (평일 오전 9시 도착)"""
    try:
        return route_options(home_lat=sy, home_lon=sx, dest_lat=ey, dest_lon=ex, search_method=search_method)
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"경로 탐색 오류: {str(e)}")
