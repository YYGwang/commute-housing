"""
Text2Cypher: 정해진 쿼리 도구로 답할 수 없는 그래프 질문을 GPT가 Cypher로 바꿔 실행한다.

안전장치 (그래프를 바꾸거나 엉뚱한 답을 만들지 않도록):
  1) 읽기 전용 세션(READ_ACCESS)에서만 실행 → 쓰기 쿼리는 Neo4j가 거부
  2) 실행 전 검사: 쓰기·관리 키워드(CREATE, MERGE, DELETE, SET, REMOVE, DROP, LOAD, CALL, FOREACH, apoc, dbms) 금지
  3) 통계 함수(avg, sum, percentile, stDev) 금지 — 평균·중앙값 같은 통계는 아직 쓰지 않기로 함
  4) LIMIT이 없으면 붙이고, 있어도 MAX_ROWS를 넘지 않게 함
  5) 실행 시간 제한 TIMEOUT_SEC
  6) 실패하면 오류 메시지를 보여주고 한 번만 다시 작성하게 함
결과에는 실행한 Cypher를 같이 돌려준다 (답의 근거 확인용).
"""
import re

from neo4j import READ_ACCESS, unit_of_work
from openai import AsyncOpenAI

from app.core.config import settings
from app.core.ontology_rules import (BUS_NEAR_RADIUS_M, NEAR_RADIUS_M, POI_CATEGORIES, POI_PROPS,
                                     POI_RADIUS_M, STATION_AREA_M)
from app.services.neighborhood_ontology import get_driver

MAX_ROWS = 30
TIMEOUT_SEC = 5

POI_LIST = ", ".join(f"{POI_PROPS[k]}={ko}" for k, ko, *_ in POI_CATEGORIES)

SCHEMA = f"""
노드
  (:Dong {{admin_code, full_name, name, sigungu, legal_dong}})   행정동. sigungu 예: "서울특별시 관악구", "경기도 고양시 덕양구"
  (:Station {{station_key, name}})                                역. name 예: "강남", "신림" ('역' 글자 없음). 좌표 없음
  (:Stop {{stop_id, name, lat, lng, location}})                   철도 승강장(노선별). name 예: "강남(2호선)"
  (:Line {{name}})                                                철도 노선. 예: "서울2호선", "신분당선", "경의중앙선", "수인분당선", "서울1호선"
  (:BusStop {{stop_id, name, lat, lng, location}})                버스정류장
  (:BusRoute {{route_id, number, region, long_name}})             버스 노선. number 예: "5511", "N61"
  (:Building {{building_key, lat, lng, address, sigungu, house_type, build_year, slope_pct, slope_label}})
      매물 건물. house_type: "다세대" | "연립". slope_label: "평지" | "약간 경사" | "언덕" (관악구만 있음)
      주변 가게 수(정수, 반경 {POI_RADIUS_M}m): {POI_LIST}
  (:Transaction {{transaction_id, deal_date, contract_type, deposit_man_won, monthly_rent_man_won, area_m2, floor}})
      실거래. contract_type: "전세" | "월세" (전세는 monthly_rent_man_won = 0). 금액 단위 만원. deal_date는 Date

관계
  (:Stop)-[:PART_OF]->(:Station)
  (:Stop)-[:ON_LINE]->(:Line)
  (:Stop)-[:NEXT {{line, express}}]->(:Stop)        (a)-[:NEXT]->(b) = a 다음에 b에 선다. 상·하행이 따로 있어 "X의 다음 역"은 양쪽 이웃 둘 다.
                                                    express=true는 급행으로만 이어지는 구간(중간 역 건너뜀). "다음 역"은 express=false만, 급행을 물을 때만 true
  (:Stop)-[:TRANSFER {{seconds}}]->(:Stop)          최소 환승 시간(초)
  (:Stop)-[:LOCATED_IN]->(:Dong)
  (:BusStop)-[:SERVED_BY]->(:BusRoute)
  (:Building)-[:IN_DONG]->(:Dong)
  (:Building)-[:NEAR {{distance_m}}]->(:Stop)       직선거리 {NEAR_RADIUS_M}m 이내만 있음
  (:Building)-[:NEAR_BUS {{distance_m}}]->(:BusStop) 직선거리 {BUS_NEAR_RADIUS_M}m 이내만 있음
  (:Transaction)-[:OF]->(:Building)

규칙
  - 역세권 = 건물에서 승강장까지 NEAR.distance_m <= {STATION_AREA_M}
  - 한 역에 승강장이 여러 개라 같은 건물·역이 여러 줄 나올 수 있다 → 역 단위로 min(distance_m)을 쓰거나 DISTINCT
  - 데이터 범위: 건물·실거래는 서울 25개 구 + 서울 인접 경기 시의 연립다세대 전월세 (대부분 2026-03~08, 관악구는 2023-09부터)
"""

PROMPT = f"""너는 Neo4j Cypher 작성기다. 사용자의 질문을 아래 그래프에서 답할 수 있는 읽기 전용 Cypher 한 개로 바꿔라.
{SCHEMA}
작성 규칙
  - MATCH / OPTIONAL MATCH / WHERE / WITH / RETURN / ORDER BY / LIMIT / UNWIND만 사용. 쓰기·CALL 금지
  - avg, sum, percentile, stDev 같은 통계 함수 금지. 대신 실제 행(건물·거래·역)을 돌려줘라
  - RETURN에는 사람이 읽을 수 있는 이름의 컬럼(주소, 역 이름, 노선 이름, 금액 등)을 넣어라
  - LIMIT {MAX_ROWS} 이하
  - 같은 값이 여러 줄 나오지 않게 RETURN DISTINCT를 써라
  - 질문에 나온 대상 자체(예: "강남역의 다음 역"에서 강남)를 답으로 돌려주지 마라. 관계 방향을 확인하라

예시
  질문: 강남역에서 2호선으로 바로 다음 역은?
  MATCH (:Station {{name: "강남"}})<-[:PART_OF]-(a:Stop)-[:NEXT {{line: "서울2호선", express: false}}]->(b:Stop)-[:PART_OF]->(nxt:Station)
  RETURN DISTINCT nxt.name AS 다음_역
  LIMIT 30

  질문: 신림역에서 갈아탈 수 있는 노선은?
  MATCH (:Station {{name: "신림"}})<-[:PART_OF]-(:Stop)-[:ON_LINE]->(l:Line)
  RETURN DISTINCT l.name AS 노선
  LIMIT 30

  질문: 카페가 많고 헬스장이 있는 건물 주소는?
  MATCH (b:Building) WHERE b.poi500_gym > 0
  RETURN b.address AS 주소, b.poi500_cafe AS 카페_수, b.poi500_gym AS 헬스장_수
  ORDER BY b.poi500_cafe DESC
  LIMIT 30

  질문: 5511번 버스가 서는 정류장은?
  MATCH (bs:BusStop)-[:SERVED_BY]->(:BusRoute {{number: "5511"}})
  RETURN DISTINCT bs.name AS 정류장
  LIMIT 30
  - 이 그래프로 답할 수 없는 질문이면 정확히 CANNOT_ANSWER 만 출력
  - 설명 없이 Cypher만 출력 (```로 감싸지 말 것)
"""

FORBIDDEN = re.compile(r"\b(CREATE|MERGE|DELETE|DETACH|SET|REMOVE|DROP|LOAD|CALL|FOREACH|apoc|dbms|db\.)\b", re.I)
STATS = re.compile(r"\b(avg|sum|percentileCont|percentileDisc|stDev|stDevP)\s*\(", re.I)


def check_cypher(q: str) -> str:
    """검사 통과하면 실행할 쿼리(LIMIT 보정)를, 아니면 ValueError."""
    q = q.strip().strip("`").strip()
    if q.lower().startswith("cypher"):
        q = q[6:].strip()
    q = q.rstrip(";")
    code = re.sub(r"'[^']*'|\"[^\"]*\"", "''", q)   # 따옴표 안 글자(검색어)는 검사에서 뺀다
    if FORBIDDEN.search(code):
        raise ValueError(f"읽기 전용이 아닌 키워드가 있습니다: {FORBIDDEN.search(code).group(0)}")
    if STATS.search(code):
        raise ValueError("통계 함수(avg/sum/percentile/stDev)는 쓰지 않습니다.")
    m = re.search(r"\bLIMIT\s+(\d+)\s*$", q, re.I)
    if m is None:
        q = f"{q}\nLIMIT {MAX_ROWS}"
    elif int(m.group(1)) > MAX_ROWS:
        q = q[:m.start()] + f"LIMIT {MAX_ROWS}"
    return q


@unit_of_work(timeout=TIMEOUT_SEC)
def _read(tx, q: str) -> list[dict]:
    return [r.data() for r in tx.run(q)]


def _execute(q: str) -> list[dict]:
    # 읽기 트랜잭션 + 시간 제한. (트랜잭션 함수 안에서는 timeout을 unit_of_work로 준다)
    with get_driver().session(default_access_mode=READ_ACCESS) as session:
        return session.execute_read(_read, q)


async def _write_cypher(client: AsyncOpenAI, question: str, feedback: str | None) -> str:
    messages = [{"role": "system", "content": PROMPT}, {"role": "user", "content": question}]
    if feedback:
        messages.append({"role": "user", "content": feedback})
    resp = await client.chat.completions.create(model="gpt-4o", temperature=0, messages=messages)
    return resp.choices[0].message.content or ""


async def answer_with_graph(question: str) -> dict:
    client = AsyncOpenAI(api_key=settings.OPENAI_API_KEY)
    feedback, last_q, last_err = None, None, None
    for attempt in range(2):
        raw = await _write_cypher(client, question, feedback)
        if "CANNOT_ANSWER" in raw:
            return {"결과": "그래프 데이터로는 답할 수 없는 질문입니다."}
        try:
            last_q = check_cypher(raw)
            rows = _execute(last_q)
            return {"cypher": last_q, "행_수": len(rows), "결과": rows,
                    "안내": f"최대 {MAX_ROWS}행까지만 가져옵니다. 결과에 없는 내용은 말하지 마세요."}
        except Exception as e:
            last_err = f"{type(e).__name__}: {e}"
            feedback = f"이전 쿼리:\n{raw}\n오류: {e}\n규칙을 지켜 다시 작성하라."
    return {"error": "그래프 쿼리를 만들지 못했습니다.", "cypher": last_q, "오류": last_err}
