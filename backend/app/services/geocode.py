import httpx
from app.core.config import settings

KAKAO_KEYWORD_URL = "https://dapi.kakao.com/v2/local/search/keyword.json"
KAKAO_ADDRESS_URL = "https://dapi.kakao.com/v2/local/search/address.json"


async def geocode_address(address: str) -> dict:
    """
    카카오 로컬 '키워드' 검색으로 주소/장소명 → 좌표 변환
    (사용자가 자유 텍스트로 입력하는 장소명 검색용, 예: 강남역, 판교역)

    주의: 법정동 단위 주소("서울 관악구 신림동" 등)를 이 함수로 지오코딩하면
    키워드 검색 특성상 서로 다른 동이 같은 결과로 뭉개지는 문제가 있다.
    데이터 적재 스크립트에서는 반드시 geocode_dong_address()를 사용할 것.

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


async def geocode_dong_address(address: str) -> dict:
    """
    카카오 로컬 '주소' 검색으로 법정동 단위 주소 → 좌표 변환
    (데이터 적재 스크립트 전용. 실거래가 API가 지번을 안 주기 때문에
    "시군구 + 읍면동" 수준까지만 지오코딩 가능하다.)

    키워드 검색과 달리 실제 주소 파싱을 하므로, 서로 다른 동을 넣으면
    각 동의 실제 대표 좌표를 반환한다 (키워드 검색처럼 여러 동이
    같은 좌표로 뭉개지는 문제를 방지).

    :param address: "서울 관악구 신림동" 형태의 법정동 주소
    :return: {"x": 경도, "y": 위도, "address": 매칭된 주소 문자열}
    """
    headers = {"Authorization": f"KakaoAK {settings.KAKAO_REST_API_KEY}"}
    params = {"query": address, "size": 1}

    async with httpx.AsyncClient(timeout=10.0) as client:
        response = await client.get(KAKAO_ADDRESS_URL, headers=headers, params=params)
        response.raise_for_status()
        data = response.json()

    documents = data.get("documents", [])
    if not documents:
        raise ValueError(f"주소를 찾을 수 없습니다: {address}")

    result = documents[0]
    return {
        "x": float(result["x"]),
        "y": float(result["y"]),
        "address": result.get("address_name", address),
    }


KAKAO_REGION_URL = "https://dapi.kakao.com/v2/local/geo/coord2regioncode.json"


async def reverse_region(lat: float, lng: float) -> dict | None:
    """
    좌표 → 행정구역 (카카오 "좌표로 행정구역정보 받기").
    행정동(region_type="H")을 돌려준다. 실패하면 None.
    :return: {"admin_dong": "행운동", "admin_code": "1162059500", "sigungu": "서울특별시 관악구"}
    """
    headers = {"Authorization": f"KakaoAK {settings.KAKAO_REST_API_KEY}"}
    params = {"x": lng, "y": lat}
    try:
        async with httpx.AsyncClient(timeout=10.0) as client:
            response = await client.get(KAKAO_REGION_URL, headers=headers, params=params)
            response.raise_for_status()
            data = response.json()
    except Exception:
        return None

    for doc in data.get("documents", []):
        if doc.get("region_type") == "H":
            return {
                "admin_dong": doc.get("region_3depth_name"),
                "admin_code": doc.get("code"),
                "sigungu": f"{doc.get('region_1depth_name')} {doc.get('region_2depth_name')}",
            }
    return None


async def geocode_flexible(address: str) -> dict:
    """
    사용자가 자유 텍스트로 입력한 위치를 좌표로 변환 — 주소인지 장소명인지 모를 때 사용.

    "봉천동 1605-26" 같은 지번 주소는 키워드 검색(geocode_address)으로는 못 찾는 경우가
    많아서, 먼저 주소 검색(geocode_dong_address)을 시도하고 실패하면 키워드 검색으로
    재시도한다. 챗봇의 get_nearby_amenities처럼 입력 형태를 예측할 수 없는 도구에서 사용.
    """
    try:
        return await geocode_dong_address(address)
    except ValueError:
        return await geocode_address(address)
