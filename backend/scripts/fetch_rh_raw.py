"""
실거래(빌라 전월세) 3년치를 **좌표 없이 주소만** 받아 두는 스크립트.

왜 따로 받나:
  좌표는 카카오 결과를 저장하면 안 돼서(약관), 행정안전부 주소 파일(내비게이션용DB)로 만들기로 했다.
  그 파일 승인을 기다리는 동안, 시간이 가장 오래 걸리는 국토부 API 수집을 먼저 해 둔다.
  → 받은 데이터는 별도 표 rh_raw 에 쌓고, 좌표가 붙으면 그때 properties 로 옮긴다.

특징:
  - 이어받기: 끝낸 (시군구, 월)은 rh_raw_progress 표에 기록 → 다시 실행하면 남은 것만 받는다
    (중간에 끊기거나 하루 호출 한도에 걸려도 그냥 다시 실행하면 됨)
  - 중복 방지: properties와 같은 기준(주소·보증금·월세·계약유형·계약일·면적·건축연도)으로 건너뜀
  - 관악구는 이미 3년치가 properties에 있어서 기본으로 제외

기간 기본값: 2023-09 ~ 2026-02 (2026-03 ~ 08은 이미 properties에 있음)

실행 (backend 디렉토리, 가상환경 켠 상태):
    python3 scripts/fetch_rh_raw.py --dry_run --only 11680 --from 202602 --to 202602   # 강남구 한 달만, 저장 없이 건수 확인
    python3 scripts/fetch_rh_raw.py                      # 서울+경기 전체, 2023-09 ~ 2026-02
    python3 scripts/fetch_rh_raw.py --region seoul       # 서울만
    python3 scripts/fetch_rh_raw.py --status             # 진행 상황만 보기
"""
import argparse
import asyncio
import os
import sys
from datetime import date

from psycopg2.extras import execute_values

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from scripts.load_seoul_rh import SEOUL_DISTRICTS, get_db_conn  # noqa: E402
from scripts.load_gyeonggi_rh import DISTRICTS as GYEONGGI_DISTRICTS  # noqa: E402
from app.services.molit_rh import fetch_rh_rent_all_pages  # noqa: E402

GWANAK = "11620"

DDL = """
CREATE TABLE IF NOT EXISTS rh_raw (
    id                   BIGSERIAL PRIMARY KEY,
    sgg_cd               VARCHAR(5),
    sigungu              TEXT,
    dong                 TEXT,           -- 법정동 이름
    jibun                TEXT,
    full_address         TEXT,
    floor                TEXT,
    house_type           TEXT,
    building_name        TEXT,
    area_m2              NUMERIC,
    deposit_man_won      INTEGER,
    monthly_rent_man_won INTEGER,
    contract_type        TEXT,
    deal_date            DATE,
    build_year           TEXT,
    fetched_at           TIMESTAMPTZ DEFAULT now()
);
CREATE UNIQUE INDEX IF NOT EXISTS rh_raw_dedup_key ON rh_raw
    (full_address, deposit_man_won, monthly_rent_man_won, contract_type, deal_date, area_m2, build_year);
CREATE INDEX IF NOT EXISTS rh_raw_addr ON rh_raw (sgg_cd, dong, jibun);

CREATE TABLE IF NOT EXISTS rh_raw_progress (
    lawd_cd    VARCHAR(5),
    deal_ymd   VARCHAR(6),
    n_items    INTEGER,
    done_at    TIMESTAMPTZ DEFAULT now(),
    PRIMARY KEY (lawd_cd, deal_ymd)
);
"""


def month_range(start: str, end: str) -> list[str]:
    """'202309' ~ '202602' → 월 목록 (오래된 달부터)"""
    y, m = int(start[:4]), int(start[4:])
    ey, em = int(end[:4]), int(end[4:])
    out = []
    while (y, m) <= (ey, em):
        out.append(f"{y}{m:02d}")
        y, m = (y + 1, 1) if m == 12 else (y, m + 1)
    return out


def targets(region: str, only: list[str], include_gwanak: bool) -> list[tuple[str, str]]:
    seoul = [(c, n) for c, n in SEOUL_DISTRICTS if include_gwanak or c != GWANAK]
    gg = list(GYEONGGI_DISTRICTS)
    picked = {"seoul": seoul, "gyeonggi": gg, "all": seoul + gg}[region]
    return [d for d in picked if not only or d[0] in only]


def save(conn, items: list[dict]) -> int:
    rows = [(
        it.get("sgg_cd"), it["sigungu"], it["dong"], it["jibun"], it["full_address"],
        str(it["floor"]) if it["floor"] is not None else None,
        it["house_type"] or None, it["building_name"] or None,
        it["area_m2"], it["deposit_man_won"], it["monthly_rent_man_won"], it["contract_type"],
        date.fromisoformat(it["deal_date"]) if it["deal_date"] else None,
        it["build_year"] or None,
    ) for it in items]
    with conn.cursor() as cur:
        inserted = execute_values(cur, """
            INSERT INTO rh_raw (sgg_cd, sigungu, dong, jibun, full_address, floor, house_type, building_name,
                                area_m2, deposit_man_won, monthly_rent_man_won, contract_type, deal_date, build_year)
            VALUES %s ON CONFLICT DO NOTHING RETURNING id
        """, rows, page_size=500, fetch=True)
    return len(inserted)   # 중복으로 건너뛴 건 빼고 실제로 새로 들어간 수


def status(conn, months, dists):
    with conn.cursor() as cur:
        cur.execute("SELECT lawd_cd, deal_ymd FROM rh_raw_progress")
        done = set(cur.fetchall())
        cur.execute("SELECT count(*) FROM rh_raw")
        n = cur.fetchone()[0]
    total = len(months) * len(dists)
    left = sum(1 for c, _ in dists for m in months if (c, m) not in done)
    print(f"[진행] 끝난 (시군구×월) {total - left}/{total}, 남은 것 {left} / rh_raw 거래 {n:,}건")
    return done


async def run(args):
    conn = get_db_conn()
    with conn.cursor() as cur:
        cur.execute(DDL)
    conn.commit()

    months = month_range(args.from_ymd, args.to_ymd)
    dists = targets(args.region, args.only, args.include_gwanak)
    print(f"대상: {len(dists)}개 시군구 × {len(months)}개월 ({months[0]} ~ {months[-1]}) / {'DRY RUN' if args.dry_run else '저장'}")
    done = status(conn, months, dists)
    if args.status:
        conn.close()
        return

    total_new = 0
    for i, (code, name) in enumerate(dists, start=1):
        for ymd in months:
            if (code, ymd) in done and not args.dry_run:
                continue
            try:
                items = await fetch_rh_rent_all_pages(code, ymd)
            except Exception as e:
                # 하루 호출 한도·일시 오류: 이 달은 기록하지 않고 넘어감 → 다음 실행 때 다시 받음
                print(f"  [{name} {ymd}] API 오류 → 나중에 다시: {type(e).__name__}: {e}")
                if "LIMITED" in str(e).upper() or "한도" in str(e):
                    print("  하루 호출 한도로 보여서 멈춥니다. 내일 다시 실행하면 이어서 받아요.")
                    conn.close()
                    return
                await asyncio.sleep(3)
                continue
            if args.dry_run:
                print(f"  [{name} {ymd}] {len(items)}건 (저장 안 함)")
            else:
                new = save(conn, items) if items else 0
                with conn.cursor() as cur:
                    cur.execute("""INSERT INTO rh_raw_progress (lawd_cd, deal_ymd, n_items) VALUES (%s, %s, %s)
                                   ON CONFLICT (lawd_cd, deal_ymd) DO UPDATE SET n_items = EXCLUDED.n_items, done_at = now()""",
                                (code, ymd, len(items)))
                conn.commit()
                total_new += new
                print(f"  [{name} {ymd}] 받음 {len(items)}건 / 새로 저장 {new}건")
            await asyncio.sleep(1)          # 서버 차단 예방
        print(f"[{i}/{len(dists)}] {name} 끝")
        await asyncio.sleep(2)

    status(conn, months, dists)
    conn.close()
    print(f"\n[완료] 이번 실행에서 새로 저장 {total_new:,}건")


def main():
    p = argparse.ArgumentParser(description="빌라 전월세 실거래를 좌표 없이 주소만 rh_raw 표에 받아 두기")
    p.add_argument("--from", dest="from_ymd", default="202309", help="시작 월 YYYYMM (기본 202309)")
    p.add_argument("--to", dest="to_ymd", default="202602", help="끝 월 YYYYMM (기본 202602)")
    p.add_argument("--region", choices=["seoul", "gyeonggi", "all"], default="all")
    p.add_argument("--only", nargs="*", default=[], help="특정 시군구 코드만 (예: 11680)")
    p.add_argument("--include_gwanak", action="store_true", help="관악구도 받기 (기본은 제외, 이미 3년치 있음)")
    p.add_argument("--dry_run", action="store_true", help="저장 없이 건수만 확인")
    p.add_argument("--status", action="store_true", help="진행 상황만 보기")
    asyncio.run(run(p.parse_args()))


if __name__ == "__main__":
    main()
