"""
관악구 연립다세대(빌라) 전월세 데이터 수집 스크립트

배경:
  단독/다가구(SH) API는 지번이 없어 동 단위로만 지오코딩이 가능했다.
  연립다세대(RH) API는 지번을 제공하므로 건물 단위 지오코딩이 가능하고,
  청년 1인가구가 실제로 찾는 원룸/빌라 매물 유형과도 더 가깝다.
  이 스크립트는 기존 SH 기반 데이터를 대체하기 위한 RH 기반 재구축용이다.

사용법:
  python scripts/load_gwanak_rh.py --truncate               # 기존 데이터 삭제 후 3년치(기본) 수집
  python scripts/load_gwanak_rh.py --months 12               # 최근 12개월만
  python scripts/load_gwanak_rh.py --dry_run                 # DB 저장 없이 건수만 확인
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

GWANAK_LAWD_CD = "11620"
GWANAK_NAME = "관악구"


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


def truncate_properties(conn):
    with conn.cursor() as cur:
        cur.execute("TRUNCATE TABLE properties RESTART IDENTITY")
    conn.commit()
    print("[초기화] properties 테이블 전체 삭제 완료 (RESTART IDENTITY)")


def build_month_list(n_months: int, offset: int = 0) -> list[str]:
    today = datetime.today().replace(day=1)
    months = []
    for i in range(1 + offset, n_months + offset + 1):
        target = today - relativedelta(months=i)
        months.append(target.strftime("%Y%m"))
    return months


async def load_month(conn, deal_ymd: str, dry_run: bool) -> tuple[int, int]:
    print(f"\n{'='*50}")
    print(f"[{GWANAK_NAME} {deal_ymd}] 연립다세대 데이터 fetch 시작")

    try:
        items = await fetch_rh_rent_all_pages(GWANAK_LAWD_CD, deal_ymd)
    except Exception as e:
        print(f"[{deal_ymd}] API 오류: {type(e).__name__}: {e!r}")
        return 0, 0

    print(f"[{deal_ymd}] {len(items)}건 수신")

    if not items:
        return 0, 0

    inserted = 0
    skipped = 0

    for item in items:
        # 지오코딩 우선순위:
        #   1) 지번주소 + 건물명 (키워드 검색) → 건물이 카카오맵에 등록돼 있으면 가장 정확
        #   2) 지번주소 (주소 검색) → 건물 단위는 아니지만 지번 중심점으로 정확
        #   3) 동 단위 주소 (주소 검색) → 최종 폴백
        geo = None
        building_name = item.get("building_name") or ""
        if building_name.strip() and item["full_address"].strip():
            try:
                geo = await geocode_address(f"{item['full_address']} {building_name}")
            except Exception:
                geo = None

        if geo is None:
            for candidate_address in (item["full_address"], item["dong_address"]):
                if not candidate_address.strip():
                    continue
                try:
                    geo = await geocode_dong_address(candidate_address)
                    break
                except Exception:
                    continue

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
            print(f"  [SKIP] DB 오류: {e}")
            skipped += 1

        if inserted % 50 == 0 and inserted > 0:
            print(f"  [{deal_ymd}] {inserted}/{len(items)} 처리 중...")

    print(f"[{deal_ymd}] 완료 → 삽입={inserted}, 스킵={skipped}")
    return inserted, skipped


async def run(n_months: int, offset: int, dry_run: bool, truncate: bool):
    months = build_month_list(n_months, offset)
    print(f"{GWANAK_NAME} 연립다세대 {n_months}개월치 수집 시작 (offset={offset}개월, dry_run={dry_run})")
    print(f"대상 월: {months[-1]} ~ {months[0]}")

    conn = get_db_conn()
    run_migration(conn)
    print("[DB] 테이블 마이그레이션 완료")

    if truncate and not dry_run:
        truncate_properties(conn)

    total_inserted = 0
    total_skipped = 0
    month_results = []

    for idx, deal_ymd in enumerate(months):
        ins, skp = await load_month(conn, deal_ymd, dry_run)
        total_inserted += ins
        total_skipped += skp
        month_results.append((deal_ymd, ins, skp))

        if idx < len(months) - 1:
            print("  (다음 달 요청 전 2초 대기 — 서버 차단 예방)")
            await asyncio.sleep(2)

    conn.close()

    print(f"\n{'='*50}")
    print("월별 결과 요약")
    for ymd, ins, skp in month_results:
        print(f"  {ymd}: 삽입={ins}, 스킵={skp}")

    print(f"\n[전체 완료] 삽입={total_inserted}, 스킵={total_skipped}")
    print(f"총 {total_inserted + total_skipped}건 처리")


def main():
    parser = argparse.ArgumentParser(description="관악구 연립다세대 전월세 데이터 수집")
    parser.add_argument("--months", type=int, default=36, help="수집할 개월 수 (기본 36 = 3년)")
    parser.add_argument("--offset", type=int, default=0, help="시작 시점 (몇 개월 전부터 셀지, 기본 0)")
    parser.add_argument("--dry_run", action="store_true", help="DB 저장 없이 건수만 확인")
    parser.add_argument("--truncate", action="store_true", help="수집 전 기존 properties 데이터 전체 삭제")
    args = parser.parse_args()

    asyncio.run(run(args.months, args.offset, args.dry_run, args.truncate))


if __name__ == "__main__":
    main()
