"""
리포트 생성 증류(distillation) 모델용 학습 데이터 생성 스크립트 (v2 — 서울 전역 확장)

배경:
  8.1(적정가 판별 회귀 모델)은 관악구 데이터로만 학습·검증됐다(R²=0.79).
  다른 구 매물에 이 모델을 그대로 적용하면 신뢰할 수 없으므로, 리포트 유형별로
  데이터 소스를 분리한다.

  - 검색결과 요약형(search_summary): 집계 통계만 필요 → properties 테이블에서
    서울 전역 대상으로 생성 가능 (가격 모델 불필요)
  - 개별매물 평가형(individual_eval): 가격 모델 예측치가 필요 → monthly_rent_model_dataset
    (관악구 전용)에서만 생성. 대신 그룹당 여러 매물을 샘플링해 건수를 늘린다.

사용법:
  python scripts/generate_report_training_data.py --n_search_summary 300 --n_individual 300
  python scripts/generate_report_training_data.py --n_search_summary 300 --n_individual 300 --dry_run
"""

import argparse
import json
import os
import random
import sys

import joblib
import pandas as pd
import psycopg2
from openai import OpenAI

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from dotenv import load_dotenv
load_dotenv(os.path.join(os.path.dirname(__file__), "../../.env"))

from app.core.config import settings

MODELS_DIR = os.path.join(os.path.dirname(__file__), "../models")
OUTPUT_PATH = os.path.join(os.path.dirname(__file__), "../data/report_training_pairs.jsonl")

FEATURE_COLS = ["area_m2", "deposit_man_won", "building_age", "lat", "lng", "subway_distance_m", "floor", "house_type_encoded"]

SYSTEM_PROMPT = """당신은 청년 주거 추천 서비스의 부동산 데이터 분석 리포트를 작성하는 애널리스트입니다.
객관적이고 보고서식 톤으로 작성하세요. 감정적 표현이나 과장된 마케팅 문구는 쓰지 마세요.
숫자는 주어진 데이터를 근거로만 언급하고, 데이터에 없는 내용은 추측하지 마세요.
3~5문장 이내로 간결하게 작성하세요. 접두어("리포트:", "보고서:" 등) 없이 바로 본문으로 시작하세요."""

PRICE_TIERS = [("저가", 0.0, 1 / 3), ("중가", 1 / 3, 2 / 3), ("고가", 2 / 3, 1.0)]
MIN_GROUP_SIZE = 8


def get_db_conn():
    db_url = os.getenv("DATABASE_URL", "")
    db_url = db_url.replace("postgresql+asyncpg://", "postgresql://")
    db_url = db_url.replace("postgresql+psycopg2://", "postgresql://")
    return psycopg2.connect(db_url, sslmode="require")


def load_seoul_properties() -> pd.DataFrame:
    """검색결과 요약형용 — 서울 전역 원본 매물 데이터"""
    conn = get_db_conn()
    query = """
        SELECT sigungu, dong, house_type, area_m2, deposit_man_won,
               monthly_rent_man_won,
               EXTRACT(YEAR FROM deal_date)::int - build_year::int AS building_age
        FROM properties
        WHERE contract_type = '월세'
          AND area_m2 IS NOT NULL
          AND deposit_man_won IS NOT NULL
          AND monthly_rent_man_won IS NOT NULL
          AND house_type IS NOT NULL
          AND build_year ~ '^\\d{4}$'
          AND deal_date IS NOT NULL
    """
    df = pd.read_sql(query, conn)
    conn.close()
    print(f"[서울 전역 데이터 로드] {len(df)}건")
    return df


def load_gwanak_model_data() -> pd.DataFrame:
    """개별매물 평가형용 — 관악구 모델링 데이터셋(+동 정보)"""
    conn = get_db_conn()
    query = """
        SELECT m.*, p.dong
        FROM monthly_rent_model_dataset m
        JOIN properties p ON m.id = p.id
    """
    df = pd.read_sql(query, conn)
    conn.close()
    df["house_type_encoded"] = (df["house_type"] == "다세대").astype(int)
    print(f"[관악구 모델 데이터 로드] {len(df)}건")
    return df


def split_price_tiers(df: pd.DataFrame, group_keys: list[str]) -> list[dict]:
    """group_keys 기준으로 그룹핑 후, 표본이 충분하면 보증금 구간(저/중/고가)으로 세분화"""
    candidates = []
    grouped = df.groupby(group_keys)

    for keys, group in grouped:
        if not isinstance(keys, tuple):
            keys = (keys,)
        key_dict = dict(zip(group_keys, keys))

        if len(group) < MIN_GROUP_SIZE:
            continue

        if len(group) >= MIN_GROUP_SIZE * 3:
            sorted_group = group.sort_values("deposit_man_won")
            n = len(sorted_group)
            for label, lo_frac, hi_frac in PRICE_TIERS:
                lo, hi = int(n * lo_frac), int(n * hi_frac)
                sub = sorted_group.iloc[lo:hi]
                if len(sub) >= MIN_GROUP_SIZE:
                    candidates.append({**key_dict, "price_tier": label, "group": sub})
        else:
            candidates.append({**key_dict, "price_tier": None, "group": group})

    return candidates


def compute_aggregate_stats(group: pd.DataFrame) -> dict:
    return {
        "매물수": int(len(group)),
        "평균보증금_만원": round(float(group["deposit_man_won"].mean()), 1),
        "평균월세_만원": round(float(group["monthly_rent_man_won"].mean()), 1),
        "평균면적_m2": round(float(group["area_m2"].mean()), 1),
        "평균건축연차": round(float(group["building_age"].mean()), 1),
    }


def build_search_summary_combos(df_seoul: pd.DataFrame, n_pairs: int, seed: int = 42) -> list[dict]:
    candidates = split_price_tiers(df_seoul, ["sigungu", "dong", "house_type"])
    random.Random(seed).shuffle(candidates)

    combos = []
    for c in candidates[:n_pairs]:
        combos.append({
            "report_type": "search_summary",
            "filter_condition": {
                "구": c["sigungu"], "동": c["dong"], "주택유형": c["house_type"],
                **({"보증금대": c["price_tier"]} if c.get("price_tier") else {}),
            },
            "group": c["group"],
        })
    return combos


def build_individual_combos(df_gwanak: pd.DataFrame, n_pairs: int, samples_per_group: int = 15, seed: int = 42) -> list[dict]:
    candidates = split_price_tiers(df_gwanak, ["dong", "house_type"])
    rng = random.Random(seed)

    raw_combos = []
    for c in candidates:
        group = c["group"]
        n_sample = min(samples_per_group, len(group))
        sampled_targets = group.sample(n_sample, random_state=seed)
        for _, target_row in sampled_targets.iterrows():
            raw_combos.append({
                "report_type": "individual_eval",
                "filter_condition": {
                    "동": c["dong"], "주택유형": c["house_type"],
                    **({"보증금대": c["price_tier"]} if c.get("price_tier") else {}),
                },
                "group": group,
                "target": target_row,
            })

    rng.shuffle(raw_combos)
    return raw_combos[:n_pairs]


def build_input_json(combo: dict, model=None) -> dict:
    payload = {
        "필터_조건": combo["filter_condition"],
        "집계_통계": compute_aggregate_stats(combo["group"]),
    }

    if combo["report_type"] == "individual_eval":
        target = combo["target"]
        X_target = pd.DataFrame([target[FEATURE_COLS]])
        predicted_rent = float(model.predict(X_target)[0])
        actual_rent = float(target["monthly_rent_man_won"])
        diff = actual_rent - predicted_rent
        diff_pct = (diff / predicted_rent * 100) if predicted_rent else 0.0

        payload["대상_매물"] = {
            "면적_m2": round(float(target["area_m2"]), 1),
            "보증금_만원": int(target["deposit_man_won"]),
            "실제월세_만원": round(actual_rent, 1),
            "층": int(target["floor"]) if pd.notna(target["floor"]) else None,
            "건축연차": round(float(target["building_age"]), 1),
            "모델예측월세_만원": round(predicted_rent, 1),
            "차이_만원": round(diff, 1),
            "차이비율_퍼센트": round(diff_pct, 1),
        }

    return payload


def call_gpt4o(client: OpenAI, input_json: dict) -> str:
    user_prompt = f"다음 데이터를 바탕으로 리포트를 작성해주세요:\n{json.dumps(input_json, ensure_ascii=False, indent=2)}"
    response = client.chat.completions.create(
        model="gpt-4o",
        messages=[
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": user_prompt},
        ],
        temperature=0.3,
    )
    return response.choices[0].message.content.strip()


def main():
    parser = argparse.ArgumentParser(description="리포트 생성 증류 모델용 학습 데이터 생성 (v2)")
    parser.add_argument("--n_search_summary", type=int, default=150, help="검색결과 요약형 생성 개수 (서울 전역)")
    parser.add_argument("--n_individual", type=int, default=150, help="개별매물 평가형 생성 개수 (관악구 전용)")
    parser.add_argument("--samples_per_group", type=int, default=15, help="개별매물 평가형: 그룹당 샘플링할 매물 수")
    parser.add_argument("--dry_run", action="store_true", help="GPT 호출 없이 입력 JSON 개수/예시만 확인")
    args = parser.parse_args()

    df_seoul = load_seoul_properties()
    df_gwanak = load_gwanak_model_data()

    if len(df_seoul) == 0 or len(df_gwanak) == 0:
        print("데이터가 없습니다.")
        return

    model_bundle = joblib.load(os.path.join(MODELS_DIR, "rent_model.pkl"))
    model = model_bundle["model"]

    search_combos = build_search_summary_combos(df_seoul, args.n_search_summary)
    individual_combos = build_individual_combos(df_gwanak, args.n_individual, args.samples_per_group)
    all_combos = search_combos + individual_combos
    random.Random(42).shuffle(all_combos)

    print(f"[콤보 생성] 검색요약형={len(search_combos)}건, 개별평가형={len(individual_combos)}건, 총={len(all_combos)}건")

    if args.dry_run:
        for i, combo in enumerate(all_combos[:5], start=1):
            print(f"\n[예시 {i}] {combo['report_type']}")
            print(json.dumps(build_input_json(combo, model), ensure_ascii=False, indent=2))
        print(f"\n(dry_run: 위는 처음 5건 예시만 표시. 전체 {len(all_combos)}건 생성 준비됨)")
        return

    if not settings.OPENAI_API_KEY:
        print("OPENAI_API_KEY가 설정되어 있지 않습니다. .env를 확인하세요.")
        return

    client = OpenAI(api_key=settings.OPENAI_API_KEY)
    os.makedirs(os.path.dirname(OUTPUT_PATH), exist_ok=True)
    pairs = []

    for idx, combo in enumerate(all_combos, start=1):
        input_json = build_input_json(combo, model)

        try:
            report = call_gpt4o(client, input_json)
        except Exception as e:
            print(f"  [{idx}/{len(all_combos)}] [실패] GPT-4o 호출 오류: {e}")
            continue

        pairs.append({"input": input_json, "report_type": combo["report_type"], "output": report})

        if idx % 20 == 0 or idx == len(all_combos):
            print(f"  [{idx}/{len(all_combos)}] 처리 중... (누적 성공: {len(pairs)}건)")

    with open(OUTPUT_PATH, "w", encoding="utf-8") as f:
        for pair in pairs:
            f.write(json.dumps(pair, ensure_ascii=False) + "\n")
    print(f"\n[저장] {len(pairs)}건 -> {OUTPUT_PATH}")


if __name__ == "__main__":
    main()
