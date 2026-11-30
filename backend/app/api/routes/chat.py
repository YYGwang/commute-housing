from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from app.services.agent.graph import run_chat_graph as run_chat

router = APIRouter(prefix="/chat", tags=["chat"])


class ChatMessage(BaseModel):
    role: str
    content: str


class ChatRequest(BaseModel):
    message: str
    history: list[ChatMessage] = []
    selected_property_id: int | None = None  # 사용자가 지도/리스트에서 클릭해 선택 중인 매물 id


@router.post("")
async def chat(req: ChatRequest):
    """
    AI 상담 챗봇 (LangGraph 기반). GPT-4o가 함수 호출로 실제 검색/적정가 판별 API를 실행한 뒤 답변한다.
    action이 담겨오면 프론트는 그 결과로 지도/매물 리스트를 갱신한다.
    selected_property_id가 있으면 "이 매물", "여기 근처" 같은 지시 표현을 그 매물로 해석한다.
    문제 생기면 위 import를 `from app.services.chat_agent import run_chat`로 되돌리면 즉시 롤백된다.
    """
    try:
        return await run_chat(
            req.message,
            [h.model_dump() for h in req.history],
            selected_property_id=req.selected_property_id,
        )
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"챗봇 오류: {str(e)}")
