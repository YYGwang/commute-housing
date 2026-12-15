"""
적정 월세 예측 + 통계 집계 서비스

- predict_rent(): 학습된 XGBoost 모델(rent_model.pkl)로 개별 매물의 적정 월세를 예측
- get_search_summary_stats(): 검색결과 요약형 리포트용 — 서울 전역 대상 (동+주택유형+가격대 그룹) 집계 통계
- get_property_eval(): 개별매물 평가형 리포트용 — 관악구 전용 (가격 예측 모델이 관악구로만 학습됨),
  대상 매물 + 같은 동/주택유형 그룹 집계 통계 + 예측치 대비 차이까지 함께 반환
"""
import asyncio
import os
from typing import Optional

import joblib
import pandas as pd

from app.db.database import get_pool

FEATURE_COLS = ["area_m2", "deposit_man_won", "building_age", "lat", "lng", "subway_distance_m", "floor", "house_type_encoded"]

_model_bundle = None


def _load_model():
    global _model_bundle
    if _model_bundle is None:
        from app.core.config import settings

        if not os.path.exists(settings.RENT_MODEL_PATH):
            raise FileNotFoundError(
                f"적정가 예측 모델 파일을 찾을 수 없습니다: {settings.RENT_MODEL_PATH}"
            )
        _model_bundle = joblib.load(settings.RENT_MODEL_PATH)
    return _model_bundle


def predict_rent(features: dict) -> float:
    """
    features: {area_m2, deposit_man_won, building_age, lat, lng,
               subway_distance_m, floor, house_type}  ('연립' | '다세대')
    """
    bundle = _load_model()
    model = bundle["model"]

    row = dict(features)
    row["house_type_encoded"] = 1 if row.get("house_type") == "다세대" else 0
    # asyncpg는 PostgreSQL의 NUMERIC 컬럼을 Decimal로, int 컬럼을 int로 반환한다.
    # pandas/XGBoost가 이를 숫자가 아닌 object dtype으로 오인하지 않도록 명시적으로 float 변환한다.
    numeric_row = {col: float(row[col]) for col in FEATURE_COLS if col != "house_type_encoded"}
    numeric_row["house_type_encoded"] = row["house_type_encoded"]
    X = pd.DataFrame([{col: numeric_row[col] for col in FEATURE_COLS}])
    return float(model.predict(X)[0])


async def get_search_summary_stats(
    sigungu: str,
    dong: str,
    house_type: str,
    price_tier: Optional[str] = None,  # '저가' | '중가' | '고가' | None(전체)
) -> dict:
    """
    검색결과 요약형 리포트용 집계 통계 (서울 전역 대상, 가격 예측 모델 불필요).
    """
    tier_map = {"저가": 1, "중가": 2, "고가": 3}
    tier_num = tier_map.get(price_tier) if price_tier else None

    pool = await get_pool()
    query = """
        WITH grp AS (
            SELECT
                area_m2, deposit_man_won, monthly_rent_man_won,
                EXTRACT(YEAR FROM deal_date)::int - build_year::int AS building_age,
                NTILE(3) OVER (ORDER BY deposit_man_won) AS tier
            FROM properties
            WHERE contract_type = '월세'
              AND sigungu = $1 AND dong = $2 AND house_type = $3
              AND area_m2 IS NOT NULL AND deposit_man_won IS NOT NULL
              AND monthly_rent_man_won IS NOT NULL
              AND build_year ~ '^\\d{4}$' AND deal_date IS NOT NULL
        )
        SELECT
            COUNT(*) AS n,
            AVG(deposit_man_won) AS avg_deposit,
            AVG(monthly_rent_man_won) AS avg_rent,
            AVG(area_m2) AS avg_area,
            AVG(building_age) AS avg_age
        FROM grp
        WHERE ($4::int IS NULL OR tier = $4)
    """
    async with pool.acquire() as conn:
        row = await conn.fetchrow(query, sigungu, dong, house_type, tier_num)

    if row is None or row["n"] == 0:
        raise ValueError("해당 조건에 맞는 매물이 없습니다.")

    return {
        "필터_조건": {
            "구": sigungu, "동": dong, "주택유형": house_type,
            **({"보증금대": price_tier} if price_tier else {}),
        },
        "집계_통계": {
            "매물수": int(row["n"]),
            "평균보증금_만원": round(float(row["avg_deposit"]), 1),
            "평균월세_만원": round(float(row["avg_rent"]), 1),
            "평균면적_m2": round(float(row["avg_area"]), 1),
            "평균건축연차": round(float(row["avg_age"]), 1),
        },
    }


async def get_property_eval(property_id: int) -> dict:
    """
    개별매물 평가형 리포트용 — 관악구 monthly_rent_model_dataset 전용.
    대상 매물 + 같은 동/주택유형 그룹 통계 + 모델 예측치 대비 차이.
    """
    pool = await get_pool()

    async with pool.acquire() as conn:
        target = await conn.fetchrow(
            """
            SELECT m.area_m2, m.deposit_man_won, m.monthly_rent_man_won,
                   m.building_age, m.lat, m.lng, m.subway_distance_m,
                   m.floor, m.house_type, p.dong
            FROM monthly_rent_model_dataset m
            JOIN properties p ON m.id = p.id
            WHERE m.id = $1
            """,
            property_id,
        )
        if target is None:
            raise ValueError(f"매물을 찾을 수 없습니다 (id={property_id}). 관악구 매물만 조회 가능합니다.")

        # 학습 데이터(generate_report_training_data.py)는 개별매물 평가형을 만들 때
        # 항상 동+주택유형 그룹을 보증금 기준 3등분(저가/중가/고가)한 뒤, 대상 매물과
        # 같은 가격대 안에서만 집계 통계를 계산했다. 여기서도 동일하게 대상 매물이
        # 속한 가격대를 먼저 찾고, 그 가격대 안에서만 평균을 내야 학습 때와 같은
        # 분포로 비교되어 "평균보다 크다/작다" 판단이 안정적으로 맞는다.
        # (가격대 필터 없이 전체를 평균 내면, 학습 때 본 적 없는 극단적인 격차가
        #  생겨 모델이 비교 방향을 틀리는 경우가 실제로 관측되었다.)
        group = await conn.fetchrow(
            """
            WITH grp AS (
                SELECT m.id, m.deposit_man_won, m.monthly_rent_man_won,
                       m.area_m2, m.building_age,
                       NTILE(3) OVER (ORDER BY m.deposit_man_won) AS tier
                FROM monthly_rent_model_dataset m
                JOIN properties p ON m.id = p.id
                WHERE p.dong = $1 AND m.house_type = $2
            ),
            target_tier AS (
                SELECT tier FROM grp WHERE id = $3
            )
            SELECT
                COUNT(*) AS n,
                AVG(deposit_man_won) AS avg_deposit,
                AVG(monthly_rent_man_won) AS avg_rent,
                AVG(area_m2) AS avg_area,
                AVG(building_age) AS avg_age,
                (SELECT tier FROM target_tier) AS matched_tier
            FROM grp
            WHERE tier = (SELECT tier FROM target_tier)
            """,
            target["dong"], target["house_type"], property_id,
        )

    tier_label = {1: "저가", 2: "중가", 3: "고가"}.get(group["matched_tier"]) if group else None

    # ★ 예측은 동기(CPU) 코드라 그대로 부르면 서버 전체(이벤트 루프)가 그동안 멈춘다.
    #   2026-12: 목록에서 관악구 매물 15건의 적정가를 한꺼번에 부르자 서버가 응답을 멈춤 →
    #   별도 스레드에서 돌리고 5초 넘으면 포기 (적정가 배지만 빠지고 다른 기능은 계속 동작)
    predicted_rent = await asyncio.wait_for(asyncio.to_thread(predict_rent, dict(target)), timeout=5)
    actual_rent = float(target["monthly_rent_man_won"])
    diff = actual_rent - predicted_rent
    diff_pct = (diff / predicted_rent * 100) if predicted_rent else 0.0

    return {
        "필터_조건": {
            "동": target["dong"], "주택유형": target["house_type"],
            **({"보증금대": tier_label} if tier_label else {}),
        },
        "집계_통계": {
            "매물수": int(group["n"]),
            "평균보증금_만원": round(float(group["avg_deposit"]), 1),
            "평균월세_만원": round(float(group["avg_rent"]), 1),
            "평균면적_m2": round(float(group["avg_area"]), 1),
            "평균건축연차": round(float(group["avg_age"]), 1),
        },
        "대상_매물": {
            "면적_m2": round(float(target["area_m2"]), 1),
            "보증금_만원": int(target["deposit_man_won"]),
            "실제월세_만원": round(actual_rent, 1),
            "층": int(target["floor"]) if target["floor"] is not None else None,
            "건축연차": round(float(target["building_age"]), 1),
            "모델예측월세_만원": round(predicted_rent, 1),
            "차이_만원": round(diff, 1),
            "차이비율_퍼센트": round(diff_pct, 1),
        },
    }
