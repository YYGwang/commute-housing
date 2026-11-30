"""
서울 25개 구 연립다세대(빌라) 전월세 1년치 일괄 적재 스크립트

배경:
  관악구는 이미 RH 데이터 3년치가 있음. 여기서는 나머지 24개 구(또는 전체 25개 구)를
  1년치씩 추가로 쌓아서, 증류 모델 학습 데이터 다양성을 늘리고 PRD의 "서울 전역
  통근 기반 추천" 비전에도 데이터를 맞춘다. 관악구 기존 데이터는 건드리지 않고
  ON CONFLICT DO NOTHING으로 안전하게 추가만 한다.

사용법:
  python scripts/load_seoul_rh.py --deal_ymd 202508              # 지정 월, 25개 구 전체
  python scripts/load_seoul_rh.py --months 12                     # 최근 12개월, 25개 구 전체
  python scripts/load_seoul_rh.py --months 12 --skip_gwanak       # 관악구 제외(이미 3년치 있음)
  python scripts/load_seoul_rh.py --months 12 --dry_run
"""

import asyncio
import argparse
import os
import sys
from datetime import date as date_type, datetime
from dateutil.relativedelta import relativedelta
import psycopg2

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from dotenv import load_dotenv
load_dotenv(os.path.join(os.path.dirname(__file__), "../../.env"))

from app.services.molit_rh import fetch_rh_rent_all_pages
from app.services.geocode import geocode_address, geocode_dong_address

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


def build_month_list(n_months: int, offset: int = 0) -> list[str]:
    today = datetime.today().replace(day=1)
    months = []
    for i in range(1 + offset, n_months + offset + 1):
        target = today - relativedelta(months=i)
        months.append(target.strftime("%Y%m"))
    return months


async def geocode_item(item: dict):
    """load_gwanak_rh.py와 동일한 3단계 우선순위 지오코딩"""
    building_name = item.get("building_name") or ""
    if building_name.strip() and item["full_address"].strip():
        try:
            return await geocode_address(f"{item['full_address']} {building_name}")
        except Exception:
            pass

    for candidate_address in (item["full_address"], item["dong_address"]):
        if not candidate_address.strip():
            continue
        try:
            return await geocode_dong_address(candidate_address)
        except Exception:
            continue

    return None


async def load_district_month(conn, lawd_cd: str, district_name: str, deal_ymd: str, dry_run: bool) -> tuple[int, int]:
    try:
        items = await fetch_rh_rent_all_pages(lawd_cd, deal_ymd)
    except Exception as e:
        print(f"  [{district_name} {deal_ymd}] API 오류: {type(e).__name__}: {e!r}")
        return 0, 0

    if not items:
        return 0, 0

    inserted = 0
    skipped = 0

    for item in items:
        geo = await geocode_item(item)
        if geo is None:
            skipped += 1
            continue

        lat = float(geo["y"])
        lng = float(geo["x"])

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
                        sigungu, dong, jibun, full_address, floor, house_type, building_name,
                        area_m2, deposit_man_won, monthly_rent_man_won, contract_type,
                        deal_date, build_year, lat, lng, geom
                    ) VALUES (
                        %s, %s, %s, %s, %s, %s, %s,
                        %s, %s, %s, %s,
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
                        str(item["floor"]) if item["floor"] is not None else None,
                        item["house_type"] or None,
                        item["building_name"] or None,
                        item["area_m2"],
                        item["deposit_man_won"],
                        item["monthly_rent_man_won"],
                        item["contract_type"],
                        deal_date_obj,
                        item["build_year"] or None,
                        lat,
                        lng,
                        lng,
                        lat,
                    ),
                )
            conn.commit()
            inserted += 1
        except Exception as e:
            conn.rollback()
            skipped += 1

    return inserted, skipped


async def run(months: list[str], skip_gwanak: bool, dry_run: bool):
    conn = get_db_conn()
    run_migration(conn)
    print("[DB] 테이블 마이그레이션 완료\n")

    districts = [(cd, name) for cd, name in SEOUL_DISTRICTS if not (skip_gwanak and name == "관악구")]
    print(f"대상 구: {len(districts)}개 / 대상 월: {months[-1]} ~ {months[0]}")

    total_inserted = 0
    total_skipped = 0

    for d_idx, (lawd_cd, district_name) in enumerate(districts, start=1):
        print(f"\n{'='*50}")
        print(f"[{d_idx}/{len(districts)}] {district_name} 시작")
        district_inserted = 0
        district_skipped = 0

        for m_idx, deal_ymd in enumerate(months):
            ins, skp = await load_district_month(conn, lawd_cd, district_name, deal_ymd, dry_run)
            district_inserted += ins
            district_skipped += skp
            print(f"  [{district_name} {deal_ymd}] 삽입={ins}, 스킵={skp}")

            if m_idx < len(months) - 1:
                await asyncio.sleep(1)

        print(f"[{district_name} 완료] 삽입={district_inserted}, 스킵={district_skipped}")
        total_inserted += district_inserted
        total_skipped += district_skipped

        if d_idx < len(districts):
            print("  (다음 구 요청 전 2초 대기 — 서버 차단 예방)")
            await asyncio.sleep(2)

    conn.close()
    print(f"\n{'='*50}")
    print(f"[전체 완료] 삽입={total_inserted}, 스킵={total_skipped}")
    print(f"총 {total_inserted + total_skipped}건 처리")


def main():
    parser = argparse.ArgumentParser(description="서울 25개 구 연립다세대 전월세 일괄 적재")
    parser.add_argument("--months", type=int, default=12, help="수집할 개월 수 (기본 12 = 1년)")
    parser.add_argument("--offset", type=int, default=0, help="시작 시점 (몇 개월 전부터 셀지, 기본 0)")
    parser.add_argument("--skip_gwanak", action="store_true", help="관악구 제외 (이미 3년치 있음)")
    parser.add_argument("--dry_run", action="store_true", help="DB 저장 없이 건수만 확인")
    args = parser.parse_args()

    months = build_month_list(args.months, args.offset)
    asyncio.run(run(months, args.skip_gwanak, args.dry_run))


if __name__ == "__main__":
    main()
