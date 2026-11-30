"""
서울 인접 경기 시 연립다세대(빌라) 전월세 적재.

서울 25개 구와 같은 방식(scripts/load_seoul_rh.py의 지오코딩·저장 함수 그대로)으로
경기 지역만 추가한다. 기본 기간은 서울 데이터와 같은 2026-03 ~ 2026-08 (6개월).
이미 있는 데이터는 ON CONFLICT DO NOTHING으로 건너뛴다.

단독다가구는 넣지 않는다: 국토부 단독다가구 API에 지번이 없어 동 중심 좌표밖에 못 구하고,
그러면 집마다 통근 시간을 계산하는 의미가 없다.

실행 (backend 디렉토리, 가상환경 켠 상태):
    python3 scripts/load_gyeonggi_rh.py --dry_run          # 저장 없이 건수만 (지오코딩은 함)
    python3 scripts/load_gyeonggi_rh.py                    # 적재
    python3 scripts/load_gyeonggi_rh.py --only 41210       # 광명시만 (테스트용)
"""
import argparse
import asyncio
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from scripts.load_seoul_rh import build_month_list, get_db_conn, load_district_month, run_migration  # noqa: E402
from scripts.survey_rent_data import GYEONGGI_ADJACENT  # noqa: E402

# 부천 옛 코드(41190)는 2024년 이후 데이터가 없어서 제외
DISTRICTS = [(cd, name) for cd, name in GYEONGGI_ADJACENT if cd != "41190"]


async def run(months: list[str], only: list[str], dry_run: bool):
    conn = get_db_conn()
    run_migration(conn)
    districts = [d for d in DISTRICTS if not only or d[0] in only]
    print(f"대상: {len(districts)}개 시·구 / 기간: {months[-1]} ~ {months[0]} / {'DRY RUN' if dry_run else '저장'}")

    total_ins = total_skp = 0
    for i, (code, name) in enumerate(districts, start=1):
        ins_sum = skp_sum = 0
        for j, ymd in enumerate(months):
            ins, skp = await load_district_month(conn, code, name, ymd, dry_run)
            ins_sum += ins
            skp_sum += skp
            print(f"  [{name} {ymd}] 삽입={ins}, 스킵={skp}")
            if j < len(months) - 1:
                await asyncio.sleep(1)
        print(f"[{i}/{len(districts)}] {name} 완료: 삽입={ins_sum}, 스킵(좌표 실패·중복)={skp_sum}")
        total_ins += ins_sum
        total_skp += skp_sum
        if i < len(districts):
            await asyncio.sleep(2)   # 서버 차단 예방
    conn.close()
    print(f"\n[전체 완료] 삽입={total_ins}, 스킵={total_skp}")


def main():
    parser = argparse.ArgumentParser(description="서울 인접 경기 시 연립다세대 전월세 적재")
    parser.add_argument("--months", type=int, default=6, help="개월 수 (기본 6)")
    parser.add_argument("--offset", type=int, default=1,
                        help="몇 개월 전부터 셀지 (기본 1: 지금이 10월이면 8월부터 거꾸로 → 3~8월, 서울과 같은 기간)")
    parser.add_argument("--only", nargs="*", default=[], help="특정 지역코드만 (예: 41210)")
    parser.add_argument("--dry_run", action="store_true")
    args = parser.parse_args()
    asyncio.run(run(build_month_list(args.months, args.offset), args.only, args.dry_run))


if __name__ == "__main__":
    main()
