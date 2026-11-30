"""
실거래를 Neo4j Transaction 노드로 적재하고 건물(Building)에 잇는 스크립트 (docs/ontology.md v0.4: 매물 데이터 전체).

  (:Transaction {transaction_id, deal_date, contract_type, deposit_man_won,
                 monthly_rent_man_won, area_m2, floor})
  (:Transaction)-[:OF]->(:Building)

규칙:
  - transaction_id = Postgres properties.id (원본과 1:1)
  - 건물은 좌표로 찾는다: building_key = "위도,경도" (load_buildings_neo4j.py와 같은 방식)
  - 주택유형·건축연도는 Building에 있으므로 거래에는 넣지 않는다
  - 평균·건수 같은 통계는 만들지 않는다 (R6)

선행 조건: load_buildings_neo4j.py 실행 완료

실행 (backend 디렉토리에서):
    python3 scripts/load_transactions_neo4j.py --dry-run   # Postgres 조회 결과만 확인
    python3 scripts/load_transactions_neo4j.py             # 실제 적재
"""
import argparse
import os
import sys

import psycopg2

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from dotenv import load_dotenv
load_dotenv(os.path.join(os.path.dirname(__file__), "../../.env"))

TRANSACTIONS_SQL = """
SELECT id, lat, lng, deal_date, contract_type,
       deposit_man_won, monthly_rent_man_won, area_m2, floor
FROM properties
WHERE lat IS NOT NULL AND lng IS NOT NULL
ORDER BY id
"""

BATCH = 5000


def get_db_conn():
    db_url = os.getenv("DATABASE_URL", "")
    db_url = db_url.replace("postgresql+asyncpg://", "postgresql://")
    db_url = db_url.replace("postgresql+psycopg2://", "postgresql://")
    return psycopg2.connect(db_url, sslmode="require")


def to_int(v):
    try:
        return int(v)
    except (TypeError, ValueError):
        return None


def fetch_transactions() -> list[dict]:
    conn = get_db_conn()
    with conn.cursor() as cur:
        cur.execute(TRANSACTIONS_SQL)
        rows = cur.fetchall()
    conn.close()

    result = []
    for tid, lat, lng, deal_date, contract_type, deposit, rent, area, floor in rows:
        props = {
            "transaction_id": int(tid),
            "deal_date": deal_date,                       # Python date → Neo4j Date
            "contract_type": contract_type,
            "deposit_man_won": to_int(deposit),
            "monthly_rent_man_won": to_int(rent),
            "area_m2": None if area is None else float(area),
            "floor": to_int(floor),
        }
        result.append({
            "building_key": f"{float(lat)},{float(lng)}",
            "props": {k: v for k, v in props.items() if v is not None},
        })
    return result


def write_neo4j(transactions: list[dict]):
    from neo4j import GraphDatabase
    from app.core.config import settings

    driver = GraphDatabase.driver(settings.NEO4J_URI, auth=(settings.NEO4J_USER, settings.NEO4J_PASSWORD))
    try:
        driver.verify_connectivity()
        with driver.session() as s:
            s.run("CREATE CONSTRAINT transaction_id IF NOT EXISTS "
                  "FOR (t:Transaction) REQUIRE t.transaction_id IS UNIQUE")

            # 다시 돌려도 결과가 같도록: Transaction만 지우고 새로 만든다
            s.run("MATCH (t:Transaction) CALL { WITH t DETACH DELETE t } IN TRANSACTIONS OF 10000 ROWS")

            for i in range(0, len(transactions), BATCH):
                chunk = transactions[i:i + BATCH]
                s.run("""
                    UNWIND $rows AS r
                    CREATE (t:Transaction) SET t = r.props
                    WITH t, r
                    MATCH (b:Building {building_key: r.building_key})
                    CREATE (t)-[:OF]->(b)
                """, rows=chunk)
                print(f"  [{min(i + BATCH, len(transactions))}/{len(transactions)}] 적재 중...")

            r = s.run("""
                RETURN
                  COUNT { (:Transaction) } AS transactions,
                  COUNT { (:Transaction)-[:OF]->(:Building) } AS of_edges,
                  COUNT { (t:Transaction) WHERE NOT (t)-[:OF]->() } AS orphans
            """).single()
            print("\n[Neo4j 적재 결과]")
            print(f"  Transaction {r['transactions']} / OF {r['of_edges']} / 건물에 못 이은 거래 {r['orphans']}")
    finally:
        driver.close()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()

    transactions = fetch_transactions()
    print(f"[Postgres 조회] 거래 {len(transactions)}건")
    print("[예시]", transactions[0] if transactions else "없음")

    if args.dry_run:
        return
    write_neo4j(transactions)


if __name__ == "__main__":
    main()
