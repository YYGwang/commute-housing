"""
매물이 있는 행정동을 Neo4j `Dong` 노드로 적재하는 스크립트 (v0.4: 서울·경기 전체, 처음엔 관악구만).

스키마:
  (:Dong {
      admin_code,       # "1162056000" 행정동 코드 ← 식별자 (유일성 제약조건 dong_admin_code)
      full_name,        # "서울특별시 관악구 행운동"
      name,             # "행운동"
      sigungu,          # "서울특별시 관악구" (카카오 기준 행정동의 시군구)
      legal_dong        # "봉천동"  (그 행정동 매물에서 가장 많이 나온 법정동)
  })

  평균·건수 같은 통계 속성은 넣지 않는다 (docs/ontology.md R6, 나중에 재논의).

설계 원칙:
  - 동은 "조연"이다. 역세권·상권·통근은 매물을 찍을 때 매물 좌표로 계산하므로
    동 노드에는 동을 설명하는 값만 둔다. 대표 좌표는 쓰지 않는다.
  - 가격 요약(월세/보증금/면적 중앙값)은 넣지 않는다. 가격은 면적·연식·층·유형·역거리 등
    여러 조건의 결합으로 정해지므로, 동 단위 중앙값/평균은 조건 구성 차이를 가격 차이로
    착각하게 만든다. 가격 비교는 적정가 모델이 매물 단위로 담당한다.

선행 조건:
  - load_admin_dong_boundary.py 실행 완료 (admin_dong, admin_dong_code, admin_sigungu 컬럼)

적재 순서: 이 스크립트 → load_transit_graph_neo4j.py → load_buildings_neo4j.py → load_transactions_neo4j.py

실행 (backend 디렉토리에서):
    python3 scripts/load_admin_dong_neo4j.py
"""
import os
import sys

import psycopg2
from neo4j import GraphDatabase

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from dotenv import load_dotenv
load_dotenv(os.path.join(os.path.dirname(__file__), "../../.env"))

from app.core.config import settings

SUMMARY_SQL = """
SELECT
    admin_dong_code,
    MODE() WITHIN GROUP (ORDER BY admin_dong)    AS admin_dong,
    MODE() WITHIN GROUP (ORDER BY admin_sigungu) AS sigungu,
    MODE() WITHIN GROUP (ORDER BY dong)          AS legal_dong    -- 가장 많이 나온 법정동
FROM properties
WHERE admin_dong_code IS NOT NULL
GROUP BY admin_dong_code
ORDER BY admin_dong_code
"""

# UNWIND: 파이썬에서 동마다 쿼리를 21번 보내는 대신, 리스트를 통째로 한 번에 보내고
#         Neo4j 안에서 한 줄씩 풀어서(UNWIND) 처리한다. → 왕복 1번.
# MERGE : admin_code가 같은 노드가 있으면 찾고, 없으면 만든다. → 여러 번 돌려도 중복 없음.
# SET d = r.props : 노드의 속성을 이 맵으로 "통째로 교체"한다. 맵에 없는 속성은 지워진다.
#   (SET d += r.props 는 "추가/갱신"만 하고 안 지운다. 예전에 넣은 median_rent 같은
#    속성을 치우려면 = 를 써야 한다. 대신 식별자 admin_code도 맵 안에 넣어줘야 함.)
UPSERT_CYPHER = """
UNWIND $rows AS r
MERGE (d:Dong {admin_code: r.props.admin_code})
SET d = r.props
"""


SYNC_NAME_CYPHER = """
UNWIND $rows AS r
MATCH (d:Dong {admin_code: r.code})
SET d.name = r.dong, d.sigungu = r.sigungu, d.full_name = r.sigungu + ' ' + r.dong
RETURN count(d) AS n
"""


def fetch_boundary_names() -> list[dict]:
    """admin_dong_boundary(통계청 경계) 1,187개 동의 코드·이름·시군구."""
    conn = get_db_conn()
    with conn.cursor() as cur:
        cur.execute("SELECT code, dong, sigungu FROM admin_dong_boundary")
        rows = [{"code": c, "dong": d, "sigungu": s} for c, d, s in cur.fetchall()]
    conn.close()
    return rows


def get_db_conn():
    db_url = os.getenv("DATABASE_URL", "")
    db_url = db_url.replace("postgresql+asyncpg://", "postgresql://")
    db_url = db_url.replace("postgresql+psycopg2://", "postgresql://")
    return psycopg2.connect(db_url, sslmode="require")


def fetch_summaries() -> list[dict]:
    conn = get_db_conn()
    with conn.cursor() as cur:
        cur.execute(SUMMARY_SQL)
        rows = cur.fetchall()
    conn.close()

    result = []
    for (code, name, sigungu, legal_dong) in rows:
        full_name = f"{sigungu} {name}"
        result.append({
            "full_name": full_name,
            "props": {
                "full_name": full_name,
                "name": name,
                "sigungu": sigungu,
                "legal_dong": legal_dong,
                "admin_code": code,
            },
        })
    return result


def main():
    rows = fetch_summaries()
    print(f"[조회] 매물이 있는 행정동 {len(rows)}개")

    driver = GraphDatabase.driver(
        settings.NEO4J_URI, auth=(settings.NEO4J_USER, settings.NEO4J_PASSWORD)
    )
    try:
        driver.verify_connectivity()
        with driver.session() as session:
            session.run("CREATE CONSTRAINT dong_admin_code IF NOT EXISTS FOR (d:Dong) REQUIRE d.admin_code IS UNIQUE")
            # 예전(v0.3) 식별자 제약. 이름 형식이 바뀌어("서울 관악구"→"서울특별시 관악구") 충돌할 수 있어 없앤다
            session.run("DROP CONSTRAINT dong_full_name IF EXISTS")
            session.run(UPSERT_CYPHER, rows=rows)
            # 매물은 없고 역만 있는 동(교통 스크립트가 만든 Dong)도 이름을 경계 표 기준으로 맞춘다
            synced = session.run(SYNC_NAME_CYPHER, rows=fetch_boundary_names()).single()["n"]
            print(f"[이름 맞춤] 경계 표 기준으로 이름 갱신한 Dong {synced}개")
            total = session.run("MATCH (d:Dong) RETURN count(d) AS c").single()["c"]
        print(f"[적재] Neo4j Dong 노드 {total}개\n")

        by_sgg = {}
        for r in rows:
            by_sgg.setdefault(r["props"]["sigungu"], []).append(r["props"]["name"])
        for sgg, names in sorted(by_sgg.items()):
            print(f"  {sgg}: {len(names)}개 ({', '.join(names[:5])}{' …' if len(names) > 5 else ''})")
    finally:
        driver.close()


if __name__ == "__main__":
    main()
