"""
관악구 properties 전체에 경사도(slope_pct, slope_label) 컬럼을 채우는 배치 스크립트.

사용법:
  python scripts/add_slope_to_properties.py

설명:
  properties의 각 매물 좌표(lat, lng)에서 DEM(gwanak_dem_90m.tif)을 조회해
  그 지점 주변 3x3 격자(90m 셀)의 최대 고도차 / 대각선거리로 근사 경사도(%)를
  계산하고, slope_pct / slope_label 컬럼에 채운다.

  40,000여 건 전체를 조회하면 비효율적이므로, 고유 좌표(lat, lng) 단위로만
  계산하고 같은 좌표를 가진 모든 행에 일괄 반영한다.
  (add_subway_distance.py와 동일한 패턴)

  DEM 범위(관악구 bbox) 밖 좌표는 NULL로 남겨둔다.
"""
import os
import sys

import numpy as np
import psycopg2
import rasterio
from pyproj import Transformer

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from dotenv import load_dotenv
load_dotenv(os.path.join(os.path.dirname(__file__), "../../.env"))

DEM_PATH = os.path.join(os.path.dirname(__file__), "../../data/gwanak_dem_90m.tif")


def get_db_conn():
    db_url = os.getenv("DATABASE_URL", "")
    db_url = db_url.replace("postgresql+psycopg2://", "postgresql://")
    return psycopg2.connect(db_url, sslmode="require")


def ensure_columns(conn):
    with conn.cursor() as cur:
        cur.execute("ALTER TABLE properties ADD COLUMN IF NOT EXISTS slope_pct REAL")
        cur.execute("ALTER TABLE properties ADD COLUMN IF NOT EXISTS slope_label VARCHAR(20)")
    conn.commit()


def get_pending_coords(conn) -> list[tuple[float, float]]:
    """아직 slope_pct가 안 채워진 관악구 매물의 고유 좌표 목록"""
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT DISTINCT lat, lng
            FROM properties
            WHERE sigungu LIKE %s
              AND lat IS NOT NULL AND lng IS NOT NULL
              AND slope_pct IS NULL
            """,
            ("%관악구",),
        )
        return cur.fetchall()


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
    """반환: (slope_pct, label) 또는 DEM 범위 밖이면 (None, None)"""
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


def run():
    conn = get_db_conn()
    ensure_columns(conn)

    coords = get_pending_coords(conn)
    total = len(coords)
    print(f"[조회 대상] 고유 좌표 {total}개")

    if total == 0:
        print("모든 좌표에 이미 값이 채워져 있습니다.")
        conn.close()
        return

    with rasterio.open(DEM_PATH) as src:
        arr = src.read(1)
        transformer = Transformer.from_crs("EPSG:4326", src.crs, always_xy=True)

        out_of_bounds = 0
        for idx, (lat, lng) in enumerate(coords, start=1):
            slope_pct, label = compute_slope(src, arr, transformer, float(lat), float(lng))

            if slope_pct is None:
                out_of_bounds += 1
                continue

            with conn.cursor() as cur:
                cur.execute(
                    """
                    UPDATE properties
                    SET slope_pct = %s, slope_label = %s
                    WHERE lat = %s AND lng = %s
                    """,
                    (slope_pct, label, lat, lng),
                )
            conn.commit()

            if idx % 50 == 0 or idx == total:
                print(f"  [{idx}/{total}] 처리 중... (최근: {slope_pct}%, {label})")

    conn.close()
    print(f"\n[완료] 고유 좌표 {total}개 중 {total - out_of_bounds}개 반영, {out_of_bounds}개는 DEM 범위 밖(NULL 유지)")


if __name__ == "__main__":
    run()
