"""
관악구 5년치 데이터 수집 스크립트 (모델링용)

사용법:
  python scripts/load_gwanak_5years.py
  python scripts/load_gwanak_5years.py --dry_run
  python scripts/load_gwanak_5years.py --months 12   # 최근 12개월만 (테스트용)

설명:
  관악구(lawd_cd=11620) 기준으로 최근 60개월(5년)치 국토부 단독다가구
  전월세 실거래 데이터를 수집해 properties 테이블에 적재한다.
  load_all_seoul.py와 반대 축(구 25개 × 1개월 → 구 1개 × 60개월)으로 순회한다.
  전처리(피처 엔지니어링)는 이 스크립트 범위가 아니며, 원본 적재까지만 담당한다.
  DB 연결은 psycopg2(동기)를 사용해 Supabase Supavisor 호환 문제를 회피한다.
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

from app.services.molit import fetch_sh_rent_all_pages
from app.services.geocode import geocode_dong_address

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


def build_month_list(n_months: int, offset: int = 0) -> list[str]:
    """오늘 기준 (offset+1)개월 전부터 (offset+n_months)개월 전까지 YYYYMM 리스트 생성.

    국토부 실거래가는 신고 지연이 있어 이번 달 데이터는 비어있을 수 있으므로
    지난달부터 계산한다.

    offset=0, n_months=12  → 최근 1년 (1~12개월 전)
    offset=12, n_months=12 → 그 전 1년 (13~24개월 전)
    """
    today = datetime.today().replace(day=1)
    months = []
    for i in range(1 + offset, n_months + offset + 1):
        target = today - relativedelta(months=i)
        months.append(target.strftime("%Y%m"))
    return months


async def load_month(conn, deal_ymd: str, dry_run: bool) -> tuple[int, int]:
    print(f"\n{'='*50}")
    print(f"[{GWANAK_NAME} {deal_ymd}] 데이터 fetch 시작")

    try:
        items = await fetch_sh_rent_all_pages(GWANAK_LAWD_CD, deal_ymd)
    except Exception as e:
        print(f"[{deal_ymd}] API 오류: {type(e).__name__}: {e!r}")
        return 0, 0

    print(f"[{deal_ymd}] {len(items)}건 수신")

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


async def run(n_months: int, offset: int, dry_run: bool):
    months = build_month_list(n_months, offset)
    print(f"{GWANAK_NAME} {n_months}개월치 수집 시작 (offset={offset}개월, dry_run={dry_run})")
    print(f"대상 월: {months[-1]} ~ {months[0]}")

    conn = get_db_conn()
    run_migration(conn)
    print("[DB] 테이블 초기화 완료\n")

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
    parser = argparse.ArgumentParser(description="관악구 5년치 전월세 데이터 수집")
    parser.add_argument("--months", type=int, default=12, help="수집할 개월 수 (기본 12 = 1년)")
    parser.add_argument("--offset", type=int, default=0, help="시작 시점 (몇 개월 전부터 셀지, 기본 0)")
    parser.add_argument("--dry_run", action="store_true", help="DB 저장 없이 건수만 확인")
    args = parser.parse_args()

    asyncio.run(run(args.months, args.offset, args.dry_run))


if __name__ == "__main__":
    main()
