"""
주소를 입력하면 카카오 지오코딩으로 좌표를 구하고, DEM에서 그 지점의
경사도를 바로 계산해서 보여주는 대화형 테스트 스크립트.

DB에 있는 매물뿐 아니라 아무 주소(관악구 밖이어도 됨 - 범위 밖이면
"DEM 범위 밖"이라고 알려줌)나 넣어볼 수 있음.

사용법:
  python scripts/test_slope_by_address.py
  (주소 입력 후 엔터, 빈 줄 입력하면 종료)
"""
import asyncio
import os
import sys

import numpy as np
import rasterio
from pyproj import Transformer

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from app.services.geocode import geocode_flexible

DEM_PATH = os.path.join(os.path.dirname(__file__), "../../data/gwanak_dem_90m.tif")


def classify_slope(pct: float) -> str:
    # 기준값은 온톨로지 규칙 R4 (app/core/ontology_rules.py) 한 곳에서만 정한다
    from app.core.ontology_rules import SLOPE_FLAT_PCT, SLOPE_HILL_PCT
    if pct < SLOPE_FLAT_PCT:
        return "평지"
    elif pct < SLOPE_HILL_PCT:
        return "약간 경사"
    else:
        return "언덕"


def compute_slope(src, arr, transformer, lat: float, lng: float):
    x, y = transformer.transform(lng, lat)

    if not (src.bounds.left <= x <= src.bounds.right and src.bounds.bottom <= y <= src.bounds.top):
        return None, None

    row, col = src.index(x, y)
    r0, r1 = max(row - 1, 0), min(row + 2, arr.shape[0])
    c0, c1 = max(col - 1, 0), min(col + 2, arr.shape[1])
    window = arr[r0:r1, c0:c1]

    if window.size == 0 or np.all(window == -9999):
        return None, None

    valid = window[window != -9999]
    rise = float(valid.max() - valid.min())
    run = 90.0 * 1.41421356
    slope_pct = float((rise / run) * 100)
    return round(slope_pct, 1), classify_slope(slope_pct)


async def main():
    with rasterio.open(DEM_PATH) as src:
        arr = src.read(1)
        transformer = Transformer.from_crs("EPSG:4326", src.crs, always_xy=True)

        print("주소를 입력하세요 (예: 서울 관악구 신림동, 관악산, 낙성대역). 빈 줄 입력 시 종료.\n")
        while True:
            address = input("주소> ").strip()
            if not address:
                break

            try:
                geo = await geocode_flexible(address)
            except ValueError as e:
                print(f"  [실패] {e}\n")
                continue

            lat, lng = geo["y"], geo["x"]
            slope_pct, label = compute_slope(src, arr, transformer, lat, lng)

            print(f"  매칭된 위치: {geo['address']}")
            print(f"  좌표: ({lat:.5f}, {lng:.5f})")
            if slope_pct is None:
                print("  → DEM 범위 밖이거나 데이터 없음 (관악구 근처 주소로 시도해보세요)\n")
            else:
                print(f"  → 경사도 {slope_pct}% ({label})\n")


if __name__ == "__main__":
    asyncio.run(main())
