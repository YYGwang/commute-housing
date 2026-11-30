"""
좌표가 붙은 rh_raw 거래를 서비스 표 properties 로 옮긴다 (좌표: 행정안전부 주소 API — scripts/geocode_juso.py).

- juso_addr.status = 'coord_ok' 인 주소의 거래만 옮긴다 → 좌표가 들어오는 만큼 여러 번 실행하면 된다.
- 중복은 properties 의 중복 기준(주소·보증금·월세·계약유형·계약일·면적·건축연도)으로 건너뜀 → 여러 번 실행해도 안전.
- 행정동(admin_dong)은 비워 둔다 → 다음 단계에서 채움 (docs/계획_단계별확인_워크플로우.md 0장 참고).

실행 (backend 에서):
    python scripts/move_rh_raw_to_properties.py --dry_run   # 옮길 건수만 보기
    python scripts/move_rh_raw_to_properties.py
"""
import argparse
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from scripts.load_seoul_rh import get_db_conn  # noqa: E402

FROM_WHERE = """
    FROM rh_raw r
    JOIN juso_addr a ON a.sgg_cd = r.sgg_cd AND a.dong = r.dong AND a.jibun = r.jibun
    WHERE a.status = 'coord_ok' AND a.lat IS NOT NULL
"""

INSERT = f"""
    INSERT INTO properties (sigungu, dong, jibun, full_address, floor, house_type, building_name, area_m2,
                            deposit_man_won, monthly_rent_man_won, contract_type, deal_date, build_year,
                            lat, lng, geom)
    SELECT r.sigungu, r.dong, r.jibun, r.full_address, r.floor, r.house_type, r.building_name, r.area_m2,
           r.deposit_man_won, r.monthly_rent_man_won, r.contract_type, r.deal_date, r.build_year,
           a.lat, a.lng, ST_SetSRID(ST_MakePoint(a.lng, a.lat), 4326)
    {FROM_WHERE}
    ON CONFLICT DO NOTHING
"""


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--dry_run", action="store_true")
    a = p.parse_args()
    conn = get_db_conn()
    with conn.cursor() as cur:
        cur.execute(f"SELECT count(*) {FROM_WHERE}")
        ready = cur.fetchone()[0]
        cur.execute("SELECT count(*) FROM rh_raw")
        total = cur.fetchone()[0]
        print(f"좌표 붙은 거래 {ready:,} / rh_raw 전체 {total:,}")
        if a.dry_run:
            return conn.close()
        cur.execute("SELECT count(*) FROM properties")
        before = cur.fetchone()[0]
        cur.execute(INSERT)
        conn.commit()
        cur.execute("SELECT count(*) FROM properties")
        after = cur.fetchone()[0]
    print(f"properties {before:,} → {after:,} (새로 {after - before:,}건, 나머지는 이미 있던 거래)")
    conn.close()


if __name__ == "__main__":
    main()
