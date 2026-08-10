from fastapi import APIRouter, HTTPException, Query
from app.services.odsay import search_route

router = APIRouter(prefix="/search", tags=["search"])


@router.get("/route")
async def get_route(
    sx: float = Query(..., description="출발지 경도 (매물 위치)"),
    sy: float = Query(..., description="출발지 위도 (매물 위치)"),
    ex: float = Query(..., description="도착지 경도 (직장)"),
    ey: float = Query(..., description="도착지 위도 (직장)"),
):
    """
    매물 위치 → 직장까지 대중교통 경로 탐색
    최대 3개 경로 반환 (소요시간, 수단, 환승 정보 포함)
    """
    try:
        result = await search_route(sx=sx, sy=sy, ex=ex, ey=ey)
        return result
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"경로 탐색 오류: {str(e)}")
