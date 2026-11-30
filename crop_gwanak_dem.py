"""
한반도90m_GRS80.img 에서 관악구 부분만 잘라내고, 90m 격자 기준 대략적인
경사도(slope, %)까지 계산해서 gwanak_dem_90m.tif 로 저장하는 스크립트.

실행 (commute-housing/backend, venv 활성화 상태):
    pip install pyproj    # rasterio는 이미 설치돼있음
    python3 ../crop_gwanak_dem.py
"""
import numpy as np
import rasterio
from rasterio.windows import from_bounds
from pyproj import Transformer

SRC_PATH = "../한반도90m_GRS80.img"
OUT_PATH = "../data/gwanak_dem_90m.tif"

# 관악구 대략적인 위경도 범위 (여유 있게 좀 더 넓게 잡음)
LON_MIN, LON_MAX = 126.88, 127.00
LAT_MIN, LAT_MAX = 37.42, 37.52

with rasterio.open(SRC_PATH) as src:
    # 위경도(4326) -> 래스터 좌표계(TM)로 변환
    transformer = Transformer.from_crs("EPSG:4326", src.crs, always_xy=True)
    x_min, y_min = transformer.transform(LON_MIN, LAT_MIN)
    x_max, y_max = transformer.transform(LON_MAX, LAT_MAX)

    print("관악구 TM 좌표 범위:", x_min, y_min, x_max, y_max)

    window = from_bounds(x_min, y_min, x_max, y_max, transform=src.transform)
    elevation = src.read(1, window=window)
    win_transform = src.window_transform(window)

    print("잘라낸 격자 크기 (rows, cols):", elevation.shape)
    print("고도값 범위 (nodata=-9999 제외):",
          elevation[elevation != -9999].min(),
          "~",
          elevation[elevation != -9999].max(), "m")

    # 90m 격자 기준 간단한 경사도 계산 (셀 간 고도차 / 90m)
    dz_dy, dz_dx = np.gradient(elevation, 90.0)
    slope_pct = np.sqrt(dz_dx**2 + dz_dy**2) * 100  # %
    slope_pct[elevation == -9999] = np.nan

    print("\n관악구 영역 경사도(%) 분포:")
    print("  평균:", np.nanmean(slope_pct))
    print("  최대:", np.nanmax(slope_pct))
    print("  중앙값:", np.nanmedian(slope_pct))

    # GeoTIFF로 저장 (다음 단계에서 rasterio로 다시 불러다 쓰기 위함)
    profile = src.profile.copy()
    profile.update({
        "driver": "GTiff",
        "height": elevation.shape[0],
        "width": elevation.shape[1],
        "transform": win_transform,
    })
    import os
    os.makedirs(os.path.dirname(OUT_PATH), exist_ok=True)
    with rasterio.open(OUT_PATH, "w", **profile) as dst:
        dst.write(elevation, 1)

    print(f"\n저장 완료: {OUT_PATH}")
