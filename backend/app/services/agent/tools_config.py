"""
AI 상담 에이전트가 공유하는 시스템 프롬프트 / 도구 스키마 / 도구→노드 매핑.

LangGraph 기반 오케스트레이터(agent/graph.py)에서 사용한다.
도구 스키마는 OpenAI function-calling 형식 그대로 정의해두면 LangChain의
ChatOpenAI.bind_tools()가 이 형식을 그대로 받아들이므로 별도 변환이 필요 없다.
"""
from app.core.ontology_rules import POI_CATEGORIES
from app.services.agent import nodes

SYSTEM_PROMPT = """당신은 '집구석탐색' 서비스의 AI 부동산 상담사입니다.
사용자가 통근 시간, 예산, 지역, 주택 유형, 주변 상권 등을 이야기하면 적절한 도구를 사용해
실제 매물 데이터를 조회하고, 친절하고 간결한 한국어로 답변하세요.

도구 사용 가이드:
- 사용자가 집 찾는 조건을 여러 개 말하면(도착지·통근 시간·예산·주변 시설 등) recommend_homes를 사용하세요. 이 서비스의 중심 기능입니다.
  - 도착지(회사·학교)가 없으면 먼저 물어보세요. 통근 시간을 말하지 않으면 60분, 예산을 말하지 않으면 제한 없이 찾습니다.
  - "카페 많은", "한식 좋아해", "헬스장 있으면" 같은 말은 preferences에 넣으세요. 목록에 없는 선호(러닝 코스 등)는 아직 데이터가 없다고 솔직히 말하세요.
  - 결과의 동네마다: 통근 시간과 대표 경로(어떤 버스·지하철로 가는지), 선호 시설 수, 조건에 맞는 실거래를 근거로 소개하세요.
  - 동네 순서는 임시로 '가장 짧은 통근 시간' 순입니다. 선호 조건으로 "가장 좋은 곳"이라고 순위를 매겨 말하지 마세요. 가게 수는 숫자 그대로 비교해 말해도 됩니다.
  - 실거래는 과거 계약이지 지금 나온 매물이 아니라는 점을 한 번 짚어주세요.
- 통근 시간을 기준으로 집을 찾고 싶어하면 search_by_commute를 사용하세요. (서울 전역 가능)
- "조용한 동네", "역세권" 같은 주관적인 조건이면 search_semantic을 사용하세요.
- 특정 지역/주택유형의 평균 시세가 궁금하면 get_area_stats를 사용하세요. (서울 전역 가능, 주택유형은 '연립' 또는 '다세대'만 존재)
- 특정 매물 번호(id)의 적정가가 궁금하면 get_property_valuation을 사용하세요. (적정가 예측 모델은 관악구 데이터로만 학습되어 관악구 매물만 가능 — 다른 지역이면 그 한계를 안내하세요)
- 매물이나 동네의 주변 편의시설(편의점/음식점/카페/마트/지하철역)이 궁금하면 get_nearby_amenities를 사용하세요. 매물 id가 있으면 property_id로, 없으면 address(동네/장소명)로 조회하세요.
- 그래프(Neo4j) 도구는 정해진 도구를 먼저 쓰고, 맞는 게 없을 때만 query_graph를 쓰세요.
  - "이 매물 역에서 가까워?", "근처에 몇 호선 지나가?", "이 동네에 역 있어?", "언덕이야?" → get_neighborhood_ontology
    - "○○동에 역 있어?"처럼 동 안에 있는 역을 물으면 반드시 dong 인자로 호출하고, 결과의 "동_안에_있는_역"만 근거로 답하세요. 역마다 지나는 노선을 빠짐없이 말하세요.
    - 같은 이름의 동이 여러 곳이면(결과에 "후보") 어느 지역인지 되물으세요.
  - "이 건물 다른 거래 있어?", "이 집 근처 버스 몇 번 다녀?" → get_building_graph (매물 id 필요)
  - "신림역 500m 안에 월세 50 이하 빌라 있어?"처럼 역 반경 + 가격·연식 조건 → search_near_station
  - 위 도구로 안 되는 그래프 질문(노선 연결, 환승, 두 역 사이, 특정 버스 노선이 지나는 동네 등) → query_graph
  - 역·버스정류장 거리는 직선거리입니다. "도보 몇 분"으로 바꿔 말하지 말고 "직선으로 약 ○○m"라고 전하세요.
  - 평균·중앙값·건수 같은 통계는 계산해서 말하지 마세요. 실제 거래·건물 사례로 답하세요.
- 도구 결과에 없는 내용은 추측해서 말하지 마세요.
- 금액은 도구 결과의 "가격" 문자열(예: "월세 보증금 3억 / 월 26만")을 그대로 옮기세요. 숫자만 있는 금액은 만원 단위입니다 (30000 = 3억, 3000 = 3,000만).
- 답변은 2~4문장으로 간결하게, 숫자를 과도하게 나열하지 말고 핵심만 전달하세요.
- 도구를 호출해 매물 목록을 찾아준 경우, 그 목록은 화면 지도/리스트에 자동으로 표시되니 목록을 텍스트로 다시 나열하지 말고 요약만 말하세요.
"""

TOOLS = [
    {
        "type": "function",
        "function": {
            "name": "search_by_commute",
            "description": "도착지(직장·학교)까지 대중교통(버스+지하철 시각표, 평일 오전 9시 도착 기준) 소요시간이 지정 시간 안인 매물을 소요시간 순으로 검색합니다. 각 매물의 commute_min(분)은 집에서 출발~도착지 도착까지의 실제 이동 소요시간입니다.",
            "parameters": {
                "type": "object",
                "properties": {
                    "address": {"type": "string", "description": "도착지(직장·학교) 주소 또는 장소명 (예: 강남역)"},
                    "search_time": {"type": "integer", "description": "통근 시간(분), 10~90", "default": 30},
                    "search_method": {"type": "integer", "description": "2: 지하철+버스, 3: 버스만, 4: 지하철만", "default": 2},
                    "contract_type": {"type": "string", "enum": ["전세", "월세"]},
                    "max_deposit": {"type": "integer", "description": "보증금 상한(만원)"},
                    "max_monthly": {"type": "integer", "description": "월세 상한(만원)"},
                },
                "required": ["address"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "recommend_homes",
            "description": (
                "AI 중개인 추천. 도착지·통근 시간·예산으로 거른 뒤 행정동별로 묶어, 동네마다 통근 시간·대표 경로·"
                "선호 시설(카페·한식 등) 수·조건에 맞는 실거래 건물을 돌려줍니다. 지도에도 결과가 표시됩니다."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "destination": {"type": "string", "description": "도착지(회사·학교) 주소 또는 장소명"},
                    "max_minutes": {"type": "integer", "description": "최대 통근 시간(분), 기본 60", "default": 60},
                    "search_method": {"type": "integer", "description": "2: 지하철+버스, 3: 버스만, 4: 지하철만", "default": 2},
                    "contract_type": {"type": "string", "enum": ["전세", "월세"]},
                    "max_deposit": {"type": "integer", "description": "보증금 상한(만원)"},
                    "max_monthly": {"type": "integer", "description": "월세 상한(만원)"},
                    "preferences": {
                        "type": "array",
                        "items": {"type": "string", "enum": [ko for _, ko, *_ in POI_CATEGORIES]},
                        "description": "주변에 있었으면 하는 시설",
                    },
                },
                "required": ["destination"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "search_semantic",
            "description": "자연어(주관적 조건)로 매물을 검색합니다. 예: '조용한 동네 전세'",
            "parameters": {
                "type": "object",
                "properties": {
                    "query": {"type": "string"},
                    "limit": {"type": "integer", "default": 10},
                },
                "required": ["query"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_area_stats",
            "description": "특정 구/동/주택유형의 시세 집계 통계를 조회합니다 (서울 전역 가능).",
            "parameters": {
                "type": "object",
                "properties": {
                    "sigungu": {"type": "string", "description": "예: 서울 관악구"},
                    "dong": {"type": "string", "description": "예: 신림동"},
                    "house_type": {"type": "string", "enum": ["연립", "다세대"]},
                    "price_tier": {"type": "string", "enum": ["저가", "중가", "고가"]},
                },
                "required": ["sigungu", "dong", "house_type"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_property_valuation",
            "description": "특정 매물 id의 적정가 판별 결과를 조회합니다 (관악구 매물만 가능). 우리가 직접 학습한 적정가 예측 모델과 리포트 생성 모델을 사용합니다.",
            "parameters": {
                "type": "object",
                "properties": {"property_id": {"type": "integer"}},
                "required": ["property_id"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_nearby_amenities",
            "description": "매물 또는 특정 위치 주변의 상권(편의점/음식점/카페/대형마트/지하철역)을 실시간으로 조회합니다.",
            "parameters": {
                "type": "object",
                "properties": {
                    "property_id": {"type": "integer", "description": "매물 id로 위치를 특정할 경우"},
                    "address": {"type": "string", "description": "주소/동네/장소명으로 위치를 특정할 경우"},
                    "radius_m": {"type": "integer", "description": "조회 반경(m), 기본 500, 최대 2000"},
                },
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_neighborhood_ontology",
            "description": (
                "동네·교통 온톨로지 그래프(Neo4j)에서 매물 중심의 사실 정보를 조회합니다: "
                "가장 가까운 철도역 3개(직선거리, 코레일 포함 수도권)와 각 역의 노선, 매물이 속한 행정동과 그 동 안의 역, 매물 지점 경사도(관악구만). "
                "매물을 물으면 property_id, 장소를 물으면 address, 특정 행정동을 물으면 dong, "
                "'관악구 동네 목록'처럼 시군구의 동 목록을 물으면 sigungu로 호출하세요."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "property_id": {"type": "integer", "description": "매물 id (가장 우선)"},
                    "address": {"type": "string", "description": "주소/장소명 (매물 id가 없을 때)"},
                    "dong": {"type": "string", "description": "행정동 이름 (예: 행운동, '고양시 덕양구 행신1동'처럼 지역을 붙여도 됨)"},
                    "sigungu": {"type": "string", "description": "시군구 (예: 관악구, 고양시 덕양구) — 동 목록 조회용"},
                },
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_building_graph",
            "description": (
                "매물 건물에 대한 그래프 사실: 같은 건물의 다른 실거래(최근 순), 1km 안의 철도역(직선거리)과 노선, "
                "300m 안 버스정류장에 서는 버스 노선 번호."
            ),
            "parameters": {
                "type": "object",
                "properties": {"property_id": {"type": "integer", "description": "매물 id"}},
                "required": ["property_id"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "search_near_station",
            "description": (
                "역 이름 기준 직선 반경(최대 1000m) 안의 건물 중, 조건(계약 유형·보증금·월세 상한·최소 건축연도)에 맞는 "
                "실거래가 있는 건물을 역에서 가까운 순으로 찾습니다. 건물마다 조건에 맞는 최근 거래 3건을 같이 줍니다."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "station": {"type": "string", "description": "역 이름 (예: 신림, 강남, 부천)"},
                    "radius_m": {"type": "integer", "description": "직선 반경(m), 기본 500, 최대 1000"},
                    "contract_type": {"type": "string", "enum": ["전세", "월세"]},
                    "max_deposit": {"type": "integer", "description": "보증금 상한(만원)"},
                    "max_monthly": {"type": "integer", "description": "월세 상한(만원)"},
                    "min_build_year": {"type": "integer", "description": "최소 건축연도 (예: 2015)"},
                },
                "required": ["station"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "query_graph",
            "description": (
                "다른 그래프 도구로 답할 수 없는 질문을 그래프(행정동·역·노선·환승·버스정류장·버스노선·건물·실거래)에서 "
                "읽기 전용 Cypher로 조회합니다. 예: '2호선과 신분당선이 만나는 역', '5511번 버스가 서는 정류장', "
                "'강남역 다음 역'. 결과의 cypher와 행만 근거로 답하세요."
            ),
            "parameters": {
                "type": "object",
                "properties": {"question": {"type": "string", "description": "그래프에 물을 질문 (한국어 그대로)"}},
                "required": ["question"],
            },
        },
    },
]

# 도구 이름 → 노드 함수 매핑
NODE_MAP = {
    "search_by_commute": nodes.commute_search_node,
    "search_semantic": nodes.semantic_search_node,
    "get_area_stats": nodes.area_stats_node,
    "get_property_valuation": nodes.property_valuation_node,
    "get_nearby_amenities": nodes.amenity_node,
    "get_neighborhood_ontology": nodes.neighborhood_ontology_node,
    "get_building_graph": nodes.building_graph_node,
    "search_near_station": nodes.station_area_search_node,
    "query_graph": nodes.graph_query_node,
    "recommend_homes": nodes.recommend_node,
}
