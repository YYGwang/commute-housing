import math
import httpx
from app.core.config import settings

ODSAY_BASE_URL = "https://api.odsay.com/v1/api"


def _mock_isochrone(x: float, y: float, search_time: int) -> dict:
    """
    ODsay IP 제한 우회용 mock: 출발지 중심으로 search_time에 비례한 원형 폴리곤 반환.
    반경 = search_time * 400m (30분 → 약 12km, 실제 대중교통 기준 근사값)
    """
    radius_deg = (search_time * 400) / 111_320  # 위도 1도 ≈ 111,320m
    steps = 32
    coords = [
        [
            x + radius_deg * math.cos(2 * math.pi * i / steps) / math.cos(math.radians(y)),
            y + radius_deg * math.sin(2 * math.pi * i / steps),
        ]
        for i in range(steps)
    ]
    coords.append(coords[0])  # 폴리곤 닫기
    return {
        "type": "MultiPolygon",
        "coordinates": [[coords]],
    }


async def get_isochrone(x: float, y: float, search_time: int, search_method: int) -> dict:
    """
    ODsay 대중교통 접근성 영역 조회
    :param x: 출발지 경도
    :param y: 출발지 위도
    :param search_time: 탐색 시간 (분)
    :param search_method: 탐색 방법 (2: 지하철+버스, 3: 버스, 4: 지하철)
    :return: GeoJSON FeatureCollection
    """
    if settings.MOCK_ISOCHRONE:
        return _mock_isochrone(x, y, search_time)

    params = {
        "apiKey": settings.ODSAY_API_KEY,
        "x": x,
        "y": y,
        "searchTime": search_time,
        "searchMethod": search_method,
    }

    async with httpx.AsyncClient(timeout=30.0) as client:
        response = await client.get(f"{ODSAY_BASE_URL}/searchPubTransIsochrone", params=params)
        response.raise_for_status()
        data = response.json()

    if "error" in data:
        raise ValueError(f"ODsay API 오류: {data['error']}")

    return data["result"]["geojson"]


async def search_route(sx: float, sy: float, ex: float, ey: float) -> dict:
    """
    ODsay 대중교통 경로 탐색 후 사람이 읽기 좋은 형태로 파싱
    :param sx: 출발지 경도, :param sy: 출발지 위도
    :param ex: 도착지 경도, :param ey: 도착지 위도
    :return: 파싱된 경로 목록
    """
    params = {
        "apiKey": settings.ODSAY_API_KEY,
        "SX": sx,
        "SY": sy,
        "EX": ex,
        "EY": ey,
        "OPT": 0,
    }

    async with httpx.AsyncClient(timeout=30.0) as client:
        response = await client.get(f"{ODSAY_BASE_URL}/searchPubTransPathT", params=params)
        response.raise_for_status()
        data = response.json()

    if "error" in data:
        raise ValueError(f"ODsay API 오류: {data['error']}")

    return _parse_routes(data["result"])


def _parse_routes(result: dict) -> dict:
    """ODsay 경로 응답 → 사람이 읽기 좋은 형태로 변환"""
    paths = result.get("path", [])
    routes = []

    # 교통수단 타입 코드 → 한국어
    TYPE_MAP = {1: "지하철", 2: "버스", 3: "버스", 4: "버스", 5: "버스"}
    # 지하철 노선 코드 → 노선명 (주요 노선)
    LINE_MAP = {
        1: "1호선", 2: "2호선", 3: "3호선", 4: "4호선", 5: "5호선",
        6: "6호선", 7: "7호선", 8: "8호선", 9: "9호선",
        101: "공항철도", 104: "경의중앙선", 107: "수인분당선",
        108: "신분당선", 109: "경춘선",
    }

    for path in paths[:3]:  # 최대 3개 경로
        info = path.get("info", {})
        total_time = info.get("totalTime", 0)
        total_walk = info.get("totalWalk", 0)

        steps = []
        for sub in path.get("subPath", []):
            traffic_type = sub.get("trafficType")

            # 도보
            if traffic_type == 3:
                walk_time = sub.get("sectionTime", 0)
                if walk_time > 0:
                    steps.append({"type": "도보", "time": walk_time, "name": None})
                continue

            # 대중교통 (지하철/버스)
            lane = sub.get("lane", [{}])[0]
            section_time = sub.get("sectionTime", 0)
            station_count = sub.get("stationCount", 0)
            start_name = sub.get("startName", "")
            end_name = sub.get("endName", "")

            if traffic_type == 1:  # 지하철
                line_num = lane.get("subwayCode", 0)
                name = LINE_MAP.get(line_num, f"{line_num}호선")
            else:  # 버스
                name = f"{lane.get('busNo', '')}번 버스"

            steps.append({
                "type": TYPE_MAP.get(traffic_type, "대중교통"),
                "name": name,
                "time": section_time,
                "stations": station_count,
                "from": start_name,
                "to": end_name,
            })

        routes.append({
            "total_time": total_time,
            "total_walk_m": total_walk,
            "steps": steps,
        })

    return {"routes": routes}
