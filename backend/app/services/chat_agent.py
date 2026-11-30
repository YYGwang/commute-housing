"""
AI 상담 챗봇 오케스트레이터 — GPT-4o의 함수 호출(tool calling)을 "라우터"로 사용해
어떤 노드(agent/nodes.py)를 실행할지 결정한 뒤, 실제 데이터 조회/계산은 항상
우리 DB·모델·외부 API를 감싼 노드 함수를 통해서만 이루어지도록 한다 (환각 방지).

노드는 각각 독립 함수(agent/nodes.py)로 분리되어 있어, 지금처럼 GPT-4o가 매턴
어떤 노드를 부를지 고르는 방식 대신, 나중에 조건부 분기나 여러 노드를 동시에
실행하는(fan-out/fan-in) 명시적 그래프로 바꿀 때도 노드 함수 자체는 그대로 재사용한다.

지식 증류로 만든 소형 리포트 생성 모델(report_llm.py)은 "정해진 형식의 통계를 문장으로
바꾸는 것"만 학습했기 때문에, 대화 중 어떤 노드를 언제 호출할지 판단하는 라우팅 역할에는
맞지 않는다. 그래서 라우터는 GPT-4o를 쓰고, property_valuation_node 안에서 실제 가격
계산·리포트 작성은 우리가 학습한 모델(XGBoost 적정가 모델 + LoRA 리포트 모델)이 담당한다.
"""
import json
from openai import AsyncOpenAI

from app.core.config import settings
from app.services.agent import nodes

SYSTEM_PROMPT = """당신은 '집구석탐색' 서비스의 AI 부동산 상담사입니다.
사용자가 통근 시간, 예산, 지역, 주택 유형, 주변 상권 등을 이야기하면 적절한 도구를 사용해
실제 매물 데이터를 조회하고, 친절하고 간결한 한국어로 답변하세요.

도구 사용 가이드:
- 통근 시간을 기준으로 집을 찾고 싶어하면 search_by_commute를 사용하세요. (서울 전역 가능)
- "조용한 동네", "역세권" 같은 주관적인 조건이면 search_semantic을 사용하세요.
- 특정 지역/주택유형의 평균 시세가 궁금하면 get_area_stats를 사용하세요. (서울 전역 가능, 주택유형은 '연립' 또는 '다세대'만 존재)
- 특정 매물 번호(id)의 적정가가 궁금하면 get_property_valuation을 사용하세요. (적정가 예측 모델은 관악구 데이터로만 학습되어 관악구 매물만 가능 — 다른 지역이면 그 한계를 안내하세요)
- 매물이나 동네의 주변 편의시설(편의점/음식점/카페/마트/지하철역)이 궁금하면 get_nearby_amenities를 사용하세요. 매물 id가 있으면 property_id로, 없으면 address(동네/장소명)로 조회하세요.
- 도구 결과에 없는 내용은 추측해서 말하지 마세요.
- 답변은 2~4문장으로 간결하게, 숫자를 과도하게 나열하지 말고 핵심만 전달하세요.
- 도구를 호출해 매물 목록을 찾아준 경우, 그 목록은 화면 지도/리스트에 자동으로 표시되니 목록을 텍스트로 다시 나열하지 말고 요약만 말하세요.
"""

TOOLS = [
    {
        "type": "function",
        "function": {
            "name": "search_by_commute",
            "description": "출발지(직장 등)에서 지정 시간 내 대중교통으로 도달 가능한 지역의 매물을 검색합니다.",
            "parameters": {
                "type": "object",
                "properties": {
                    "address": {"type": "string", "description": "출발지 주소 또는 장소명 (예: 강남역)"},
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
]

# 도구 이름 → 노드 함수 매핑 (라우터가 결정한 도구를 실제 노드로 위임)
NODE_MAP = {
    "search_by_commute": nodes.commute_search_node,
    "search_semantic": nodes.semantic_search_node,
    "get_area_stats": nodes.area_stats_node,
    "get_property_valuation": nodes.property_valuation_node,
    "get_nearby_amenities": nodes.amenity_node,
}


async def _run_tool(name: str, args: dict):
    node_fn = NODE_MAP.get(name)
    if node_fn is None:
        return {"error": f"알 수 없는 도구: {name}"}, None
    return await node_fn(args)


async def run_chat(message: str, history: list[dict]) -> dict:
    """
    message: 이번 턴의 사용자 메시지
    history: [{role: 'user'|'assistant', content: str}, ...] (직전까지의 대화, 최근 것만)
    반환: {"reply": str, "action": dict|None}
    action이 있으면 프론트가 지도/리스트를 그 결과로 갱신한다.
    """
    client = AsyncOpenAI(api_key=settings.OPENAI_API_KEY)

    messages = [{"role": "system", "content": SYSTEM_PROMPT}]
    for h in history[-10:]:
        messages.append({"role": h["role"], "content": h["content"]})
    messages.append({"role": "user", "content": message})

    action_payload = None

    for _ in range(3):  # 최대 3회 도구 호출 라운드 (무한루프 방지)
        response = await client.chat.completions.create(
            model="gpt-4o", messages=messages, tools=TOOLS, tool_choice="auto", temperature=0.4,
        )
        msg = response.choices[0].message

        if not msg.tool_calls:
            return {"reply": msg.content or "", "action": action_payload}

        messages.append({
            "role": "assistant",
            "content": msg.content,
            "tool_calls": [tc.model_dump() for tc in msg.tool_calls],
        })

        for tc in msg.tool_calls:
            try:
                args = json.loads(tc.function.arguments or "{}")
                result, action = await _run_tool(tc.function.name, args)
            except Exception as e:
                result, action = {"error": str(e)}, None
            if action is not None:
                action_payload = action
            messages.append({
                "role": "tool",
                "tool_call_id": tc.id,
                "content": json.dumps(result, ensure_ascii=False, default=str),
            })

    return {"reply": "죄송해요, 지금은 답변을 완성하지 못했어요. 다시 시도해주세요.", "action": action_payload}
