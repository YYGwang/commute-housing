from typing import Optional
from fastapi import APIRouter, HTTPException, Query

from app.services import valuation, report_llm

router = APIRouter(prefix="/valuation", tags=["valuation"])


@router.get("/summary")
async def valuation_summary(
    sigungu: str = Query(..., description="시군구 (예: 서울 관악구)"),
    dong: str = Query(..., description="행정동 (예: 신림동)"),
    house_type: str = Query(..., description="주택 유형: '연립' 또는 '다세대'"),
    price_tier: Optional[str] = Query(None, description="가격대 필터: '저가' | '중가' | '고가' (미입력 시 전체)"),
    with_ai_report: bool = Query(True, description="AI 자연어 리포트 포함 여부 (mac 로컬 전용 기능)"),
):
    """
    검색결과 요약형 — 특정 지역/주택유형(+가격대)의 시세 집계 통계와 AI 리포트를 반환.
    서울 전역 대상으로 조회 가능 (가격 예측 모델 불필요).
    """
    try:
        data = await valuation.get_search_summary_stats(sigungu, dong, house_type, price_tier)
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"집계 통계 조회 오류: {str(e)}")

    report = None
    report_error = None
    if with_ai_report:
        try:
            report = await report_llm.generate_report(data)
        except Exception as e:
            report_error = str(e)

    return {**data, "ai_report": report, "ai_report_error": report_error}


@router.get("/property/{property_id}")
async def valuation_property(
    property_id: int,
    with_ai_report: bool = Query(True, description="AI 자연어 리포트 포함 여부 (mac 로컬 전용 기능)"),
):
    """
    개별매물 평가형 — 대상 매물의 시세 대비 적정성 평가와 AI 리포트를 반환.
    현재 가격 예측 모델이 관악구 데이터로만 학습되어 있어, 관악구 매물만 조회 가능.
    """
    try:
        data = await valuation.get_property_eval(property_id)
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except FileNotFoundError as e:
        raise HTTPException(status_code=500, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"매물 평가 오류: {str(e)}")

    report = None
    report_error = None
    if with_ai_report:
        try:
            report = await report_llm.generate_report(data)
        except Exception as e:
            report_error = str(e)

    return {**data, "ai_report": report, "ai_report_error": report_error}
