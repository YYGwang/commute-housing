"""
생활권 = H3 육각형 칸 (우버 오픈소스, Apache 2.0, `pip install h3` v4)

행정동은 너무 넓어서 "역삼2동"이라고만 하면 범위가 막연하다 → 같은 크기의 육각형 칸으로 쪼개고,
칸마다 가장 가까운 역(없으면 정류장) 이름 + 방향으로 사람이 알아듣는 이름을 붙인다.
  예) "역삼2동 · 선릉역 북쪽"

해상도 8 = 칸 넓이 약 0.74㎢, 한 변 약 460m (행정동 하나가 보통 2~4칸)
칸 번호는 계산으로 바로 나오므로 따로 저장하지 않는다 (나중에 칸별 통계를 미리 쌓을 때 컬럼으로 저장).
"""
from functools import lru_cache

import h3
import numpy as np

from app.services import transit_router

AREA_RES = 8
RAIL_NEAR_M = 1000          # 이 안에 지하철역이 있으면 역 이름, 없으면 버스 정류장 이름
DIR_MIN_M = 250             # 역에서 이보다 멀면 "북쪽" 같은 방향을 붙임
_DIRS = ["북", "북동", "동", "남동", "남", "남서", "서", "북서"]


def cell_of(lat: float, lng: float, res: int = AREA_RES) -> str:
    return h3.latlng_to_cell(float(lat), float(lng), res)


def center(cell: str) -> tuple[float, float]:
    return h3.cell_to_latlng(cell)


def boundary(cell: str) -> list[list[float]]:
    """지도에 그릴 육각형 꼭짓점 [[lat, lng], ...]"""
    return [[round(a, 6), round(b, 6)] for a, b in h3.cell_to_boundary(cell)]


@lru_cache(maxsize=1)
def _rail_stops() -> np.ndarray:
    """지하철(철도) 회차가 서는 정류장 = True"""
    net = transit_router.load_network()
    mask = np.zeros(len(net["lat"]), dtype=bool)
    rail_conn = net["trip_is_rail"][net["trip"]]
    mask[net["dep_stop"][rail_conn]] = True
    mask[net["arr_stop"][rail_conn]] = True
    return mask


def _direction(from_lat, from_lng, to_lat, to_lng) -> str:
    dy = to_lat - from_lat
    dx = (to_lng - from_lng) * np.cos(np.radians(from_lat))
    deg = (np.degrees(np.arctan2(dx, dy)) + 360) % 360
    return _DIRS[int((deg + 22.5) // 45) % 8]


def place_name(lat: float, lng: float) -> dict:
    """좌표 → 가장 가까운 역(1km 안) 또는 버스 정류장 기준 이름"""
    net = transit_router.load_network()
    d = transit_router.haversine_m(lat, lng, net["lat"], net["lon"])
    rail = _rail_stops()
    names = net["stops"].stop_name
    if rail.any() and d[rail].min() <= RAIL_NEAR_M:
        i = int(np.flatnonzero(rail)[np.argmin(d[rail])])
        base = str(names.iloc[i])
        base = base if base.endswith("역") else f"{base}역"
        kind = "역"
    else:
        i = int(np.argmin(d))
        base, kind = f"{names.iloc[i]} 정류장", "정류장"
    dist = float(d[i])
    label = base if dist < DIR_MIN_M else f"{base} {_direction(net['lat'][i], net['lon'][i], lat, lng)}쪽"
    return {"이름": label, "기준": base, "종류": kind, "거리_m": round(dist)}
