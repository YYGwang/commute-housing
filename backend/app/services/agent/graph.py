"""
LangGraph 기반 AI 상담 에이전트 오케스트레이터.

구조:
  [agent 노드] --tool_calls 있음--> [tools 노드] --> [agent 노드] (반복)
  [agent 노드] --tool_calls 없음--> END

- agent 노드: GPT-4o(ChatOpenAI, tools 바인딩)를 호출해 다음 행동(직접 답변 또는 도구 호출)을 결정하는 라우터.
- tools 노드: 라우터가 고른 도구를 agent/nodes.py의 실제 노드 함수로 실행.
  각 노드 함수는 (모델에게 줄 요약, 프론트 액션 payload|None)을 반환하는데,
  액션은 LLM에게 보내는 ToolMessage에는 담기지 않고 그래프 상태(state["action"])에
  별도로 실려서 API 응답까지 전달된다 (지도/리스트 갱신용).

(LangSmith 연동은 스코프에서 제외 — 필요해지면 이 모듈에 환경변수 2줄만 추가하면 된다.)
"""
from typing import Annotated, Optional
from typing_extensions import TypedDict

from langchain_core.messages import AIMessage, HumanMessage, SystemMessage, ToolMessage
from langchain_openai import ChatOpenAI
from langgraph.graph import END, StateGraph
from langgraph.graph.message import add_messages

from app.core.config import settings
from app.services.agent.tools_config import NODE_MAP, SYSTEM_PROMPT, TOOLS


class AgentState(TypedDict):
    messages: Annotated[list, add_messages]
    action: Optional[dict]


_llm = ChatOpenAI(model="gpt-4o", temperature=0.4, api_key=settings.OPENAI_API_KEY).bind_tools(TOOLS)


async def agent_node(state: AgentState) -> dict:
    response = await _llm.ainvoke(state["messages"])
    return {"messages": [response]}


async def tools_node(state: AgentState) -> dict:
    last: AIMessage = state["messages"][-1]
    tool_messages: list[ToolMessage] = []
    captured_action = None

    for call in last.tool_calls:
        node_fn = NODE_MAP.get(call["name"])
        try:
            if node_fn is None:
                result, action = {"error": f"알 수 없는 도구: {call['name']}"}, None
            else:
                result, action = await node_fn(call["args"])
        except Exception as e:
            result, action = {"error": str(e)}, None

        if action is not None:
            captured_action = action

        import json
        tool_messages.append(ToolMessage(
            content=json.dumps(result, ensure_ascii=False, default=str),
            tool_call_id=call["id"],
        ))

    update: dict = {"messages": tool_messages}
    if captured_action is not None:
        update["action"] = captured_action
    return update


def route_after_agent(state: AgentState) -> str:
    last = state["messages"][-1]
    if getattr(last, "tool_calls", None):
        return "tools"
    return END


_builder = StateGraph(AgentState)
_builder.add_node("agent", agent_node)
_builder.add_node("tools", tools_node)
_builder.set_entry_point("agent")
_builder.add_conditional_edges("agent", route_after_agent, {"tools": "tools", END: END})
_builder.add_edge("tools", "agent")

compiled_graph = _builder.compile()


async def run_chat_graph(
    message: str, history: list[dict], selected_property_id: int | None = None
) -> dict:
    """
    message: 이번 턴의 사용자 메시지
    history: [{role: 'user'|'assistant', content: str}, ...] (직전까지의 대화, 최근 것만)
    selected_property_id: 사용자가 지도/리스트에서 현재 클릭해 선택 중인 매물 id.
        있으면 "이 매물", "여기 근처" 같은 지시 표현을 이 매물로 해석하도록 별도
        SystemMessage로 컨텍스트를 주입한다 (매 턴마다 최신 선택 상태로 갱신됨).
    반환: {"reply": str, "action": dict|None}
    """
    messages = [SystemMessage(content=SYSTEM_PROMPT)]
    if selected_property_id is not None:
        messages.append(SystemMessage(content=(
            f"[컨텍스트] 사용자가 현재 지도/리스트에서 매물 id={selected_property_id}번을 "
            "선택(클릭)한 상태입니다. 사용자가 '이 매물', '여기', '그 집', '그 근처' 등으로 "
            "특정 매물을 콕 집어 말하지 않고 지칭하면, 이 매물 id를 사용하세요."
        )))
    for h in history[-10:]:
        cls = HumanMessage if h["role"] == "user" else AIMessage
        messages.append(cls(content=h["content"]))
    messages.append(HumanMessage(content=message))

    result = await compiled_graph.ainvoke(
        {"messages": messages, "action": None},
        config={"recursion_limit": 8},
    )

    final_message = result["messages"][-1]
    return {"reply": final_message.content or "", "action": result.get("action")}
