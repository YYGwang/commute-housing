"""
단독다가구 전월세 매물 적재 스크립트

사용법:
  python scripts/load_properties.py --lawd_cd 11680 --deal_ymd 202404

lawd_cd (법정동코드 앞 5자리) 예시:
  11110 = 서울 종로구
  11140 = 서울 중구
  11170 = 서울 용산구
  11200 = 서울 성동구
  11215 = 서울 광진구
  11230 = 서울 동대문구
  11260 = 서울 중랑구
  11290 = 서울 성북구
  11305 = 서울 강북구
  11320 = 서울 도봉구
  11350 = 서울 노원구
  11380 = 서울 은평구
  11410 = 서울 서대문구
  11440 = 서울 마포구
  11470 = 서울 양천구
  11500 = 서울 강서구
  11530 = 서울 구로구
  11545 = 서울 금천구
  11560 = 서울 영등포구
  11590 = 서울 동작구
  11620 = 서울 관악구
  11650 = 서울 서초구
  11680 = 서울 강남구
  11710 = 서울 송파구
  11740 = 서울 강동구
"""

import asyncio
import argparse
import os
import sys
from datetime import date as date_type
import asyncpg

# 프로젝트 루트를 path에 추가 (Docker 컨테이너 외부 실행 시)
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from dotenv import load_dotenv
load_dotenv(os.path.join(os.path.dirname(__file__), "../../.env"))

from app.services.molit import fetch_sh_rent_all_pages
from app.services.geocode import geocode_dong_address


async def get_db_conn() -> asyncpg.Connection:
    db_url = os.getenv("DATABASE_URL", "")
    # asyncpg는 postgresql:// 스키마 사용 (asyncpg:// 아님)
    db_url = db_url.replace("postgresql+asyncpg://", "postgresql://")
    return await asyncpg.connect(db_url, ssl="require")


async def run_migration(conn: asyncpg.Connection):
    sql_path = os.path.join(os.path.dirname(__file__), "../app/db/init_db.sql")
    with open(sql_path) as f:
        sql = f.read()
    await conn.execute(sql)
    print("[DB] 테이블 초기화 완료")


async def load(lawd_cd: str, deal_ymd: str, dry_run: bool = False):
    print(f"[MOLIT] 데이터 fetch 시작: lawd_cd={lawd_cd}, deal_ymd={deal_ymd}")
    items = await fetch_sh_rent_all_pages(lawd_cd, deal_ymd)
    print(f"[MOLIT] {len(items)}건 수신")

    if not items:
        print("[MOLIT] 데이터 없음. 종료.")
        return

    conn = await get_db_conn()
    await run_migration(conn)

    inserted = 0
    skipped = 0

    for item in items:
        address = item["full_address"]
        if not address.strip():
            skipped += 1
            continue

        # Kakao 지오코딩
        try:
            geo = await geocode_dong_address(address)
            lat = geo["y"]
            lng = geo["x"]
        except Exception as e:
            print(f"  [SKIP] 지오코딩 실패: {address} → {e}")
            skipped += 1
            continue

        if dry_run:
            print(f"  [DRY] {address} → ({lat}, {lng}), {item['contract_type']} 보증금={item['deposit_man_won']}만원 월세={item['monthly_rent_man_won']}만원")
            inserted += 1
            continue

        # deal_date 문자열 → Python date 객체
        raw_date = item["deal_date"]
        deal_date_obj = date_type.fromisoformat(raw_date) if raw_date else None

        await conn.execute(
            """
            INSERT INTO properties (
                sigungu, dong, jibun, full_address, floor, area_m2,
                deposit_man_won, monthly_rent_man_won, contract_type,
                deal_date, build_year, lat, lng, geom
            ) VALUES (
                $1, $2, $3, $4, $5, $6,
                $7, $8, $9,
                $10, $11, $12::float8, $13::float8,
                ST_SetSRID(ST_MakePoint($13::float8, $12::float8), 4326)
            )
            ON CONFLICT DO NOTHING
            """,
            item["sigungu"],
            item["dong"],
            item["jibun"],
            item["full_address"],
            item["floor"] or None,
            item["area_m2"],
            item["deposit_man_won"],
            item["monthly_rent_man_won"],
            item["contract_type"],
            deal_date_obj,
            item["build_year"] or None,
            float(lat),
            float(lng),
        )
        inserted += 1

        if inserted % 10 == 0:
            print(f"  [{inserted}/{len(items)}] 처리 중...")

    await conn.close()
    print(f"\n[완료] 삽입={inserted}, 스킵={skipped}")


def main():
    parser = argparse.ArgumentParser(description="국토부 단독다가구 전월세 데이터 적재")
    parser.add_argument("--lawd_cd", required=True, help="법정동코드 앞 5자리 (예: 11680)")
    parser.add_argument("--deal_ymd", required=True, help="계약년월 YYYYMM (예: 202404)")
    parser.add_argument("--dry_run", action="store_true", help="DB 저장 없이 미리보기만")
    args = parser.parse_args()

    asyncio.run(load(args.lawd_cd, args.deal_ymd, args.dry_run))


if __name__ == "__main__":
    main()
