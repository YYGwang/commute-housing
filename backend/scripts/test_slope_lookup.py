"""
실제 매물 좌표 몇 개를 뽑아서, 그 지점의 DEM 경사도를 조회해보는 테스트 스크립트.
"검색했을 때 이 매물의 경사도 정보를 보여준다"는 목표가 실제로 말이 되는 숫자를
뽑아내는지 확인하는 용도.

실행 (commute-housing/backend, venv 활성화 상태):
    python3 scripts/test_slope_lookup.py
"""
import os
import sys

import numpy as np
import psycopg2
import rasterio
from pyproj import Transformer
from dotenv import load_dotenv

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
load_dotenv(os.path.join(os.path.dirname(__file__), "../../.env"))

DEM_PATH = os.path.join(os.path.dirname(__file__), "../../data/gwanak_dem_90m.tif")


def get_db_conn():
    db_url = os.getenv("DATABASE_URL", "")
    db_url = db_url.replace("postgresql+psycopg2://", "postgresql://")
    return psycopg2.connect(db_url, sslmode="require")


def classify_slope(pct: float) -> str:
    if pct < 5:
        return "평지 (완만함)"
    elif pct < 15:
        return "약간 경사 (보통)"
    else:
        return "언덕 (가파름)"


def main():
    # 동별로 하나씩, 총 6개 정도 샘플 매물을 뽑음
    conn = get_db_conn()
    cur = conn.cursor()
    cur.execute("""
        SELECT DISTINCT ON (dong) full_address, dong, lat, lng
        FROM properties
        WHERE sigungu LIKE '%%관악구' AND lat IS NOT NULL AND lng IS NOT NULL
        ORDER BY dong, deal_date DESC
        LIMIT 6
    """)
    rows = cur.fetchall()
    cur.close()
    conn.close()

    if not rows:
        print("샘플 매물을 못 찾음 — properties 테이블/컬럼명을 확인해주세요.")
        return

    with rasterio.open(DEM_PATH) as src:
        transformer = Transformer.from_crs("EPSG:4326", src.crs, always_xy=True)
        arr = src.read(1)
        transform = src.transform

        print(f"{'주소':40s} {'동':8s} {'고도(m)':>8s} {'경사도(%)':>10s}  분류")
        print("-" * 90)

        for full_address, dong, lat, lng in rows:
            x, y = transformer.transform(float(lng), float(lat))
            row, col = src.index(x, y)

            # 점 하나만 보면 튈 수 있어서 3x3 윈도우로 지역 경사 계산
            r0, r1 = max(row - 1, 0), min(row + 2, arr.shape[0])
            c0, c1 = max(col - 1, 0), min(col + 2, arr.shape[1])
            window = arr[r0:r1, c0:c1]

            if window.size == 0 or np.all(window == -9999):
                print(f"{full_address[:38]:40s} {dong:8s}  (범위 밖 / 데이터 없음)")
                continue

            valid = window[window != -9999]
            elevation = arr[row, col]
            # 픽셀 90m 기준, 윈도우 내 최대-최소 고도차 / 대각선 거리로 근사
            rise = valid.max() - valid.min()
            run = 90.0 * np.sqrt(2)  # 3x3 윈도우 대각선 거리 근사
            slope_pct = (rise / run) * 100

            label = classify_slope(slope_pct)
            print(f"{full_address[:38]:40s} {dong:8s} {elevation:8.1f} {slope_pct:10.1f}  {label}")


if __name__ == "__main__":
    main()
