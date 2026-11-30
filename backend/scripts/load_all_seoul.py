"""
서울 25개 구 일괄 데이터 적재 스크립트

사용법:
  python scripts/load_all_seoul.py --deal_ymd 202506
  python scripts/load_all_seoul.py --deal_ymd 202506 --dry_run

설명:
  서울 25개 구 전체를 순회하며 국토부 단독다가구 전월세 데이터를 한 번에 적재한다.
  이미 존재하는 데이터는 ON CONFLICT DO NOTHING으로 중복 삽입하지 않는다.
  DB 연결은 psycopg2(동기)를 사용해 Supabase Supavisor 호환 문제를 회피한다.
"""

import asyncio
import argparse
import os
import sys
from datetime import date as date_type
import psycopg2
import psycopg2.extras

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from dotenv import load_dotenv
load_dotenv(os.path.join(os.path.dirname(__file__), "../../.env"))

from app.services.molit import fetch_sh_rent_all_pages
from app.services.geocode import geocode_dong_address

# 서울시 25개 구 법정동코드
SEOUL_DISTRICTS = [
    ("11110", "종로구"),
    ("11140", "중구"),
    ("11170", "용산구"),
    ("11200", "성동구"),
    ("11215", "광진구"),
    ("11230", "동대문구"),
    ("11260", "중랑구"),
    ("11290", "성북구"),
    ("11305", "강북구"),
    ("11320", "도봉구"),
    ("11350", "노원구"),
    ("11380", "은평구"),
    ("11410", "서대문구"),
    ("11440", "마포구"),
    ("11470", "양천구"),
    ("11500", "강서구"),
    ("11530", "구로구"),
    ("11545", "금천구"),
    ("11560", "영등포구"),
    ("11590", "동작구"),
    ("11620", "관악구"),
    ("11650", "서초구"),
    ("11680", "강남구"),
    ("11710", "송파구"),
    ("11740", "강동구"),
]


def get_db_conn():
    db_url = os.getenv("DATABASE_URL", "")
    # SQLAlchemy 드라이버 prefix 제거
    db_url = db_url.replace("postgresql+asyncpg://", "postgresql://")
    db_url = db_url.replace("postgresql+psycopg2://", "postgresql://")
    return psycopg2.connect(db_url, sslmode="require")


def run_migration(conn):
    sql_path = os.path.join(os.path.dirname(__file__), "../app/db/init_db.sql")
    with open(sql_path) as f:
        sql = f.read()
    with conn.cursor() as cur:
        cur.execute(sql)
    conn.commit()


async def load_district(conn, lawd_cd: str, gu_name: str, deal_ymd: str, dry_run: bool) -> tuple[int, int]:
    print(f"\n{'='*50}")
    print(f"[{gu_name}] 데이터 fetch 시작 (lawd_cd={lawd_cd}, deal_ymd={deal_ymd})")

    try:
        items = await fetch_sh_rent_all_pages(lawd_cd, deal_ymd)
    except Exception as e:
        print(f"[{gu_name}] API 오류: {e}")
        return 0, 0

    print(f"[{gu_name}] {len(items)}건 수신")

    if not items:
        return 0, 0

    inserted = 0
    skipped = 0

    for item in items:
        address = item["full_address"]
        if not address.strip():
            skipped += 1
            continue

        try:
            geo = await geocode_dong_address(address)
            lat = float(geo["y"])
            lng = float(geo["x"])
        except Exception:
            skipped += 1
            continue

        if dry_run:
            inserted += 1
            continue

        raw_date = item["deal_date"]
        deal_date_obj = date_type.fromisoformat(raw_date) if raw_date else None

        try:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    INSERT INTO properties (
                        sigungu, dong, jibun, full_address, floor, area_m2,
                        deposit_man_won, monthly_rent_man_won, contract_type,
                        deal_date, build_year, lat, lng, geom
                    ) VALUES (
                        %s, %s, %s, %s, %s, %s,
                        %s, %s, %s,
                        %s, %s, %s, %s,
                        ST_SetSRID(ST_MakePoint(%s, %s), 4326)
                    )
                    ON CONFLICT DO NOTHING
                    """,
                    (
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
                        lat,
                        lng,
                        lng,  # ST_MakePoint(lng, lat)
                        lat,
                    ),
                )
            conn.commit()
            inserted += 1
        except Exception as e:
            conn.rollback()
            print(f"  [SKIP] DB 오류: {e}")
            skipped += 1

        if inserted % 20 == 0 and inserted > 0:
            print(f"  [{gu_name}] {inserted}/{len(items)} 처리 중...")

    print(f"[{gu_name}] 완료 → 삽입={inserted}, 스킵={skipped}")
    return inserted, skipped


async def run(deal_ymd: str, dry_run: bool):
    print(f"서울 25개 구 일괄 적재 시작 (deal_ymd={deal_ymd}, dry_run={dry_run})")

    conn = get_db_conn()
    run_migration(conn)
    print("[DB] 테이블 초기화 완료\n")

    total_inserted = 0
    total_skipped = 0

    for lawd_cd, gu_name in SEOUL_DISTRICTS:
        ins, skp = await load_district(conn, lawd_cd, gu_name, deal_ymd, dry_run)
        total_inserted += ins
        total_skipped += skp

    conn.close()

    print(f"\n{'='*50}")
    print(f"[전체 완료] 삽입={total_inserted}, 스킵={total_skipped}")
    print(f"총 {total_inserted + total_skipped}건 처리")


def main():
    parser = argparse.ArgumentParser(description="서울 25개 구 전월세 데이터 일괄 적재")
    parser.add_argument("--deal_ymd", required=True, help="계약년월 YYYYMM (예: 202506)")
    parser.add_argument("--dry_run", action="store_true", help="DB 저장 없이 건수만 확인")
    args = parser.parse_args()

    asyncio.run(run(args.deal_ymd, args.dry_run))


if __name__ == "__main__":
    main()
