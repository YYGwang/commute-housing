"""
경사도 배치 적용 결과 확인용. 특정 동(기본: 행운동) 매물 몇 개를 뽑아서 보여줌.

사용법:
  python scripts/check_slope_result.py            # 행운동
  python scripts/check_slope_result.py 신림동      # 다른 동 지정
"""
import os
import sys

import psycopg2

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from dotenv import load_dotenv
load_dotenv(os.path.join(os.path.dirname(__file__), "../../.env"))


def get_db_conn():
    db_url = os.getenv("DATABASE_URL", "")
    db_url = db_url.replace("postgresql+psycopg2://", "postgresql://")
    return psycopg2.connect(db_url, sslmode="require")


def main():
    dong = sys.argv[1] if len(sys.argv) > 1 else "행운동"

    conn = get_db_conn()
    cur = conn.cursor()
    cur.execute(
        """
        SELECT full_address, lat, lng, slope_pct, slope_label
        FROM properties
        WHERE dong = %s AND slope_pct IS NOT NULL
        ORDER BY deal_date DESC
        LIMIT 15
        """,
        (dong,),
    )
    rows = cur.fetchall()
    cur.close()
    conn.close()

    if not rows:
        print(f"'{dong}' 매물 중 slope_pct가 채워진 데이터가 없습니다.")
        return

    print(f"[{dong}] 샘플 {len(rows)}건")
    print(f"{'주소':40s} {'위도':>10s} {'경도':>11s} {'경사도(%)':>10s}  분류")
    print("-" * 95)
    for full_address, lat, lng, slope_pct, slope_label in rows:
        print(f"{full_address[:38]:40s} {lat:10.5f} {lng:11.5f} {slope_pct:10.1f}  {slope_label}")


if __name__ == "__main__":
    main()
