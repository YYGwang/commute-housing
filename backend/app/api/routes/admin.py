from typing import Optional

from fastapi import APIRouter, Body, Depends, HTTPException, Query

from app.core.auth import require_role
from app.services.admin_checks import check_commute, check_house
from app.services.admin_recommend import recommend_admin
from app.services.admin_store import get_session, list_sessions, save_session

# 관리자 페이지(/admin)용 점검 API — 로그인 필수 (app/core/auth.py)
# 권한: viewer = 점검·추천 보기와 기록 열람 / admin = viewer + 기록 저장
router = APIRouter(prefix="/admin", tags=["admin"], dependencies=[Depends(require_role("admin", "viewer"))])


@router.get("/check/house")
async def admin_check_house(
    contract: Optional[str] = Query(None, pattern="^(월세|전세|둘다)$", description="계약 유형"),
    deposit: Optional[int] = Query(None, ge=0, le=1_000_000, description="보증금 상한 (만원)"),
    monthly: Optional[int] = Query(None, ge=0, le=10_000, description="월세 상한 (만원)"),
    area: Optional[str] = Query(None, pattern=r"^(~20|20-33|33-50|50~)$", description="면적 구간"),
    newness: Optional[int] = Query(None, ge=1, le=100, description="최근 N년 안에 지은 집"),
    floor: Optional[int] = Query(None, ge=-2, le=60, description="최소 층 (1 = 반지하 제외)"),
    house_type: list[str] = Query([], description="집 종류 (빌라/오피스텔/아파트)"),
):
    """1단계 집 조건: 조건별로 거래가 몇 건 남는지, 지역별 건수·기간, 표본 10건, 경고"""
    try:
        return await check_house(contract, deposit, monthly, area, newness, floor, house_type)
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"집 조건 점검 오류: {e}")


@router.get("/check/commute")
async def admin_check_commute(
    dest: str = Query(..., min_length=1, description="매일 가는 곳 (주소·장소명)"),
    minutes: int = Query(60, ge=10, le=90, description="최대 통근 시간 (분)"),
    mode: int = Query(2, ge=2, le=4, description="2: 지하철+버스, 3: 버스만, 4: 지하철만"),
    arrive: str = Query("09:00", pattern=r"^(\d{2}:\d{2}|flex)$", description="도착 시각"),
):
    """2단계 통근: 구간별·동네별 도달 범위 + 네이버 비교용 표본 경로"""
    try:
        return await check_commute(dest, minutes, mode, arrive)
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"통근 점검 오류: {e}")


@router.post("/recommend")
async def admin_recommend(answers: dict = Body(..., description="질문지 답 전체 (frontend/src/admin/questions.js 의 id → 값)")):
    """질문지 답 전체로 동네 Top 10 + 근거 (순위 기준 임시)"""
    try:
        return await recommend_admin(answers)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"추천 계산 오류: {e}")


@router.post("/sessions", dependencies=[Depends(require_role("admin"))])
async def admin_save_session(body: dict = Body(..., description="{answers, reviews, note?, id?} — id 가 있으면 그 기록을 덮어씀")):
    """확인 기록 저장 (admin_session + admin_review)"""
    try:
        sid = await save_session(body.get("answers") or {}, body.get("reviews") or {}, body.get("note"), body.get("id"))
        return {"id": sid}
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"기록 저장 오류: {e}")


@router.get("/sessions")
async def admin_list_sessions(limit: int = Query(30, ge=1, le=200)):
    """지난 점검 기록 목록 (최근 순)"""
    return await list_sessions(limit)


@router.get("/sessions/{session_id}")
async def admin_get_session(session_id: int):
    """점검 기록 하나 불러오기 (답 + 단계별 판단)"""
    try:
        return await get_session(session_id)
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))
