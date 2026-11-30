from fastapi import APIRouter, Query

from app.services.amenities import get_nearby_amenities

router = APIRouter(prefix="/amenities", tags=["amenities"])


@router.get("")
async def amenities(
    lat: float = Query(...),
    lng: float = Query(...),
    radius_m: int = Query(500, ge=100, le=2000),
):
    """지도 팝업용: 위경도 기준 반경 내 편의점/음식점/카페/대형마트/지하철역 실시간 조회."""
    return await get_nearby_amenities(lat, lng, radius_m)
