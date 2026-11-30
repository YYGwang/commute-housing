"""
데이터 확장 전 조사 스크립트 (저장·지오코딩 없음, 건수만 확인).

1) 지금 DB(properties)에 지역·주택유형별로 몇 건, 어느 기간이 있는지
2) 국토부 실거래 전월세 API에서 한 달치가 지역 × 주택유형별로 몇 건인지
   - 건수가 0이거나 오류면: 지역코드가 틀렸거나, 그 API 활용신청이 안 된 것
   - 이 결과를 보고 넣을 주택 유형을 정한다

실행 (backend 디렉토리, 가상환경 켠 상태):
    python3 scripts/survey_rent_data.py               # 지난달 기준
    python3 scripts/survey_rent_data.py --ymd 202509  # 특정 월
    python3 scripts/survey_rent_data.py --skip_db     # DB 조회 생략
"""
import argparse
import os
import re
import sys
import time
from datetime import datetime

import httpx
from dateutil.relativedelta import relativedelta
from dotenv import load_dotenv

load_dotenv(os.path.join(os.path.dirname(__file__), "../../.env"))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from scripts.load_seoul_rh import SEOUL_DISTRICTS, get_db_conn  # noqa: E402

# 서울과 맞닿은 경기도 시 (시 안에 구가 있으면 구 단위 코드). 부천은 2024년 구가 다시 생겨서
# 예전 시 코드(41190)와 새 구 코드를 같이 넣어 어느 쪽에 데이터가 있는지 확인한다.
GYEONGGI_ADJACENT = [
    ("41281", "고양시 덕양구"), ("41285", "고양시 일산동구"), ("41287", "고양시 일산서구"),
    ("41630", "양주시"),
    ("41150", "의정부시"),
    ("41360", "남양주시"),
    ("41310", "구리시"),
    ("41450", "하남시"),
    ("41131", "성남시 수정구"), ("41133", "성남시 중원구"), ("41135", "성남시 분당구"),
    ("41290", "과천시"),
    ("41171", "안양시 만안구"), ("41173", "안양시 동안구"),
    ("41210", "광명시"),
    ("41190", "부천시(옛 코드)"), ("41192", "부천시 원미구"), ("41194", "부천시 소사구"), ("41196", "부천시 오정구"),
    ("41570", "김포시"),
]

# 주택 유형 → 국토부 전월세 API 서비스 이름
SERVICES = [
    ("연립다세대", "RTMSDataSvcRHRent"),
    ("단독다가구", "RTMSDataSvcSHRent"),
    ("오피스텔", "RTMSDataSvcOffiRent"),
    ("아파트", "RTMSDataSvcAptRent"),
]


def api_total(client: httpx.Client, service: str, lawd_cd: str, ymd: str) -> str:
    url = f"https://apis.data.go.kr/1613000/{service}/get{service}"
    params = {"serviceKey": os.getenv("MOLIT_API_KEY"), "LAWD_CD": lawd_cd,
              "DEAL_YMD": ymd, "numOfRows": 1, "pageNo": 1}
    try:
        text = client.get(url, params=params, timeout=20).text
    except Exception as e:
        return f"오류({type(e).__name__})"
    m = re.search(r"<totalCount>(\d+)</totalCount>", text)
    if m:
        return m.group(1)
    msg = re.search(r"<(?:resultMsg|returnAuthMsg)>([^<]*)<", text)
    return f"오류({msg.group(1) if msg else text[:40].strip()})"


def survey_db():
    print("=" * 70)
    print("[1] 지금 DB(properties)에 있는 데이터")
    print("=" * 70)
    conn = get_db_conn()
    with conn.cursor() as cur:
        cur.execute("""
            SELECT sigungu, COALESCE(house_type, '(없음)'), COUNT(*),
                   MIN(deal_date), MAX(deal_date), COUNT(*) FILTER (WHERE lat IS NULL)
            FROM properties GROUP BY 1, 2 ORDER BY 1, 2
        """)
        rows = cur.fetchall()
    conn.close()
    print(f"{'지역':<14}{'유형':<12}{'건수':>8}  {'기간':<25}{'좌표없음':>6}")
    for sgg, ht, n, d0, d1, nogeo in rows:
        print(f"{str(sgg):<14}{ht:<12}{n:>8}  {f'{d0} ~ {d1}':<25}{nogeo:>6}")
    print(f"합계: {sum(r[2] for r in rows)}건\n")


def survey_api(ymd: str):
    print("=" * 70)
    print(f"[2] 국토부 API 한 달치({ymd}) 건수 — 지역 × 주택유형")
    print("=" * 70)
    header = f"{'지역':<18}" + "".join(f"{name:>12}" for name, _ in SERVICES)
    regions = [("서울", c, n) for c, n in SEOUL_DISTRICTS] + [("경기", c, n) for c, n in GYEONGGI_ADJACENT]
    sums = {}
    with httpx.Client() as client:
        current_group = None
        for group, code, name in regions:
            if group != current_group:
                print(f"\n--- {group} ---\n{header}")
                current_group = group
            cells = []
            for svc_name, svc in SERVICES:
                v = api_total(client, svc, code, ymd)
                cells.append(v)
                if v.isdigit():
                    sums[(group, svc_name)] = sums.get((group, svc_name), 0) + int(v)
                time.sleep(0.2)   # 서버 차단 예방
            print(f"{name:<18}" + "".join(f"{c:>12}" for c in cells))
    print("\n--- 한 달 합계 ---")
    for group in ("서울", "경기"):
        print(f"{group}: " + ", ".join(f"{n} {sums.get((group, n), 0)}건" for n, _ in SERVICES))


def main():
    parser = argparse.ArgumentParser()
    last_month = (datetime.today().replace(day=1) - relativedelta(months=1)).strftime("%Y%m")
    parser.add_argument("--ymd", default=last_month, help="조회할 계약 월 YYYYMM (기본: 지난달)")
    parser.add_argument("--skip_db", action="store_true")
    args = parser.parse_args()
    if not args.skip_db:
        survey_db()
    survey_api(args.ymd)


if __name__ == "__main__":
    main()
