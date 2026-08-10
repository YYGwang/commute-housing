import httpx
from app.core.config import settings

KAKAO_KEYWORD_URL = "https://dapi.kakao.com/v2/local/search/keyword.json"


async def geocode_address(address: str) -> dict:
    """
    카카오 로컬 API로 주소/장소명 → 좌표 변환
    :param address: 검색할 주소 또는 장소명 (예: 강남역, 판교역)
    :return: {"x": 경도, "y": 위도, "address": 장소명}
    """
    headers = {"Authorization": f"KakaoAK {settings.KAKAO_REST_API_KEY}"}
    params = {"query": address, "size": 1}

    async with httpx.AsyncClient(timeout=10.0) as client:
        response = await client.get(KAKAO_KEYWORD_URL, headers=headers, params=params)
        response.raise_for_status()
        data = response.json()

    documents = data.get("documents", [])
    if not documents:
        raise ValueError(f"장소를 찾을 수 없습니다: {address}")

    result = documents[0]
    return {
        "x": float(result["x"]),
        "y": float(result["y"]),
        "address": result.get("place_name", address),
    }
