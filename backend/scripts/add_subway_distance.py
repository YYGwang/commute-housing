"""
모델용 데이터셋에 지하철역 거리 피처 추가

사용법:
  python scripts/add_subway_distance.py

설명:
  monthly_rent_model_dataset의 각 매물 좌표(lat, lng)에서 가장 가까운
  지하철역까지 거리(m)를 Kakao Local API로 조회해 subway_distance_m
  컬럼에 채운다.

  40,974건 전체를 조회하면 비효율적이므로, 고유 좌표(lat, lng) 단위로만
  API를 호출하고 결과를 같은 좌표를 가진 모든 행에 일괄 반영한다.
  (같은 건물에서 여러 번 거래된 경우 좌표가 동일하므로 중복 호출 방지)

  반경 내에 지하철역이 없으면 RADIUS 값을 그대로 채운다
  (== "최소 이만큼은 떨어져 있다"는 보수적 추정치).
"""

import asyncio
import os
import sys
import httpx
import psycopg2
import psycopg2.extras

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from dotenv import load_dotenv
load_dotenv(os.path.join(os.path.dirname(__file__), "../../.env"))

KAKAO_KEY = os.getenv("KAKAO_REST_API_KEY", "")
KAKAO_CATEGORY_URL = "https://dapi.kakao.com/v2/local/search/category.json"
SUBWAY_CATEGORY_CODE = "SW8"
RADIUS = 6000  # 6km 이내 탐색 (기존 3000m 캡에 값이 몰려 정보 손실 발생 → 확대)
OLD_RADIUS = 3000  # 이전 실행에서 사용했던 반경 (캡에 걸린 값 재계산용)

RETRYABLE_EXCEPTIONS = (httpx.ConnectTimeout, httpx.ReadTimeout, httpx.ConnectError)


def get_db_conn():
    db_url = os.getenv("DATABASE_URL", "")
    db_url = db_url.replace("postgresql+asyncpg://", "postgresql://")
    db_url = db_url.replace("postgresql+psycopg2://", "postgresql://")
    return psycopg2.connect(db_url, sslmode="require")


def ensure_column(conn):
    with conn.cursor() as cur:
        cur.execute(
            "ALTER TABLE monthly_rent_model_dataset "
            "ADD COLUMN IF NOT EXISTS subway_distance_m INTEGER"
        )
    conn.commit()


def reset_capped_distances(conn, old_radius: int):
    """이전 반경(old_radius)에 걸려 값이 뭉개진 행들을 NULL로 되돌려 재계산 대상에 포함시킨다."""
    with conn.cursor() as cur:
        cur.execute(
            """
            UPDATE monthly_rent_model_dataset
            SET subway_distance_m = NULL
            WHERE subway_distance_m = %s
            """,
            (old_radius,),
        )
        reset_count = cur.rowcount
    conn.commit()
    print(f"[초기화] 이전 반경({old_radius}m)에 캡핑된 {reset_count}건을 재계산 대상으로 되돌림")


def get_pending_coords(conn) -> list[tuple[float, float]]:
    """아직 subway_distance_m이 안 채워진 고유 좌표 목록"""
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT DISTINCT lat, lng
            FROM monthly_rent_model_dataset
            WHERE subway_distance_m IS NULL
            """
        )
        return cur.fetchall()


async def get_nearest_subway_distance(client: httpx.AsyncClient, lat: float, lng: float, max_retries: int = 3) -> int:
    """가장 가까운 지하철역까지 거리(m). 반경 내 없으면 RADIUS 반환."""
    headers = {"Authorization": f"KakaoAK {KAKAO_KEY}"}
    params = {
        "category_group_code": SUBWAY_CATEGORY_CODE,
        "x": lng,
        "y": lat,
        "radius": RADIUS,
        "sort": "distance",
        "size": 1,
    }

    for attempt in range(1, max_retries + 1):
        try:
            r = await client.get(KAKAO_CATEGORY_URL, headers=headers, params=params, timeout=10.0)
            r.raise_for_status()
            docs = r.json().get("documents", [])
            if docs:
                return int(docs[0]["distance"])
            return RADIUS  # 반경 내 지하철역 없음 → 보수적으로 RADIUS 값 사용
        except RETRYABLE_EXCEPTIONS as e:
            if attempt < max_retries:
                wait = attempt * 2
                print(f"    [재시도 {attempt}/{max_retries}] {type(e).__name__} → {wait}초 후")
                await asyncio.sleep(wait)
            else:
                print(f"    [실패] lat={lat}, lng={lng} → RADIUS 값으로 대체")
                return RADIUS
        except Exception as e:
            print(f"    [오류] {type(e).__name__}: {e} → RADIUS 값으로 대체")
            return RADIUS


async def run():
    conn = get_db_conn()
    ensure_column(conn)
    reset_capped_distances(conn, OLD_RADIUS)

    coords = get_pending_coords(conn)
    total = len(coords)
    print(f"[조회 대상] 고유 좌표 {total}개")

    if total == 0:
        print("모든 좌표에 이미 값이 채워져 있습니다.")
        conn.close()
        return

    async with httpx.AsyncClient() as client:
        for idx, (lat, lng) in enumerate(coords, start=1):
            distance = await get_nearest_subway_distance(client, float(lat), float(lng))

            with conn.cursor() as cur:
                cur.execute(
                    """
                    UPDATE monthly_rent_model_dataset
                    SET subway_distance_m = %s
                    WHERE lat = %s AND lng = %s
                    """,
                    (distance, lat, lng),
                )
            conn.commit()

            if idx % 50 == 0 or idx == total:
                print(f"  [{idx}/{total}] 처리 중... (최근: {distance}m)")

    conn.close()
    print(f"\n[완료] 고유 좌표 {total}개 처리 완료")


if __name__ == "__main__":
    asyncio.run(run())
