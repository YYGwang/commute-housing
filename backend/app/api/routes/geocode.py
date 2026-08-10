from fastapi import APIRouter, HTTPException, Query
from app.services.geocode import geocode_address

router = APIRouter(prefix="/geocode", tags=["geocode"])


@router.get("")
async def geocode(
    address: str = Query(..., description="주소 또는 장소명 (예: 강남역, 판교역)"),
):
    """
    주소 또는 장소명을 좌표(경도/위도)로 변환합니다.
    """
    try:
        result = await geocode_address(address)
        return result
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"서버 오류: {str(e)}")
