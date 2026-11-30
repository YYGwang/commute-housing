"""
TabPFN(테이블 파운데이션 모델) vs XGBoost 벤치마크.

같은 데이터/같은 train-test 분할(random_state=42, 기존 train_rent_model.py와 동일)로
세 가지를 비교한다:
  1) 기존 프로덕션 모델 (models/rent_model.pkl — RandomizedSearchCV로 튜닝된 XGBoost)
  2) 튜닝 없는 기본 XGBoost (공정 비교용 — TabPFN도 튜닝 없이 쓰는 게 원래 목적이라)
  3) TabPFNRegressor (튜닝 없이 그대로 사용 — 이게 TabPFN의 핵심 장점)

실행 방법 (backend 디렉토리에서):
    pip install -r requirements.txt   # tabpfn 설치 안 됐으면
    python3 scripts/benchmark_tabpfn_vs_xgboost.py

주의: TabPFN은 첫 실행 시 사전학습 체크포인트를 다운로드한다 (수백MB, 인터넷 필요).
CPU에서도 동작하지만 샘플 수가 많으면(수천 건 이상) 느릴 수 있다.
"""
import os
import sys
import time

import joblib
import numpy as np
import pandas as pd
import psycopg2
import xgboost as xgb
from sklearn.metrics import mean_absolute_error, mean_squared_error, r2_score
from sklearn.model_selection import train_test_split

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from dotenv import load_dotenv
load_dotenv(os.path.join(os.path.dirname(__file__), "../../.env"))

MODELS_DIR = os.path.join(os.path.dirname(__file__), "../models")

# train_rent_model.py와 완전히 동일한 피처/타겟 정의를 여기 직접 복사해서 사용한다.
# (train_rent_model.py를 그대로 import하면 shap이 딸려 들어오는데, shap이 numpy 2.x와
#  호환 문제가 있어서 별도로 둔다 — 둘의 피처 정의가 달라지지 않도록 주의해서 유지할 것)
NUMERIC_FEATURE_COLS = ["area_m2", "deposit_man_won", "building_age", "lat", "lng", "subway_distance_m", "floor"]
CATEGORICAL_COL = "house_type"
FEATURE_COLS = NUMERIC_FEATURE_COLS + ["house_type_encoded"]
TARGET_COL = "monthly_rent_man_won"


def get_db_conn():
    db_url = os.getenv("DATABASE_URL", "")
    db_url = db_url.replace("postgresql+asyncpg://", "postgresql://")
    db_url = db_url.replace("postgresql+psycopg2://", "postgresql://")
    return psycopg2.connect(db_url, sslmode="require")


def load_data() -> pd.DataFrame:
    conn = get_db_conn()
    query = f"""
        SELECT {', '.join(NUMERIC_FEATURE_COLS)}, {CATEGORICAL_COL}, {TARGET_COL}
        FROM monthly_rent_model_dataset
    """
    df = pd.read_sql(query, conn)
    conn.close()
    print(f"[데이터 로드] {len(df)}건 (결측치 처리 전)")

    df = df.dropna(subset=NUMERIC_FEATURE_COLS + [CATEGORICAL_COL, TARGET_COL])
    df["house_type_encoded"] = (df[CATEGORICAL_COL] == "다세대").astype(int)
    return df


def evaluate(name: str, y_test, y_pred, elapsed_s: float) -> dict:
    mae = mean_absolute_error(y_test, y_pred)
    rmse = np.sqrt(mean_squared_error(y_test, y_pred))
    r2 = r2_score(y_test, y_pred)
    print(f"\n[{name}]")
    print(f"  MAE  : {mae:.2f} 만원")
    print(f"  RMSE : {rmse:.2f} 만원")
    print(f"  R²   : {r2:.4f}")
    print(f"  학습+예측 소요시간: {elapsed_s:.1f}초")
    return {"model": name, "mae": mae, "rmse": rmse, "r2": r2, "seconds": elapsed_s}


def main():
    df = load_data()
    if len(df) == 0:
        print("데이터가 없습니다. monthly_rent_model_dataset 테이블을 확인하세요.")
        return

    X = df[FEATURE_COLS]
    y = df[TARGET_COL]
    X_train, X_test, y_train, y_test = train_test_split(
        X, y, test_size=0.2, random_state=42
    )
    print(f"[분할] train={len(X_train)}건, test={len(X_test)}건, 피처={FEATURE_COLS}")

    results = []

    # ── 1) 기존 프로덕션 모델 (튜닝된 XGBoost) ──
    prod_path = os.path.join(MODELS_DIR, "rent_model.pkl")
    if os.path.exists(prod_path):
        try:
            bundle = joblib.load(prod_path)
            prod_model = bundle["model"]
            t0 = time.time()
            y_pred = prod_model.predict(X_test)
            elapsed = time.time() - t0
            results.append(evaluate("① 기존 프로덕션 XGBoost (튜닝됨)", y_test, y_pred, elapsed))
        except Exception as e:
            print(f"\n⚠️  기존 모델(rent_model.pkl) 로딩 실패 (shap/numpy 버전 충돌) — 1번 비교는 건너뜁니다.")
            print(f"    (에러: {e})")
    else:
        print(f"\n⚠️  {prod_path} 없음 — 1번 비교는 건너뜁니다. (먼저 train_rent_model.py 실행 필요)")

    # ── 2) 튜닝 없는 기본 XGBoost (공정 비교용) ──
    t0 = time.time()
    base_xgb = xgb.XGBRegressor(random_state=42, n_jobs=-1)
    base_xgb.fit(X_train, y_train)
    y_pred = base_xgb.predict(X_test)
    elapsed = time.time() - t0
    results.append(evaluate("② 튜닝 없는 기본 XGBoost", y_test, y_pred, elapsed))

    # ── 3) TabPFN (튜닝 없이 그대로) ──
    try:
        from tabpfn import TabPFNRegressor

        print("\n[TabPFN] 사전학습 체크포인트 로딩 중... (최초 1회는 다운로드 시간 소요)")
        t0 = time.time()
        tabpfn_model = TabPFNRegressor(random_state=42)
        tabpfn_model.fit(X_train.values, y_train.values)
        y_pred = tabpfn_model.predict(X_test.values)
        elapsed = time.time() - t0
        results.append(evaluate("③ TabPFN (튜닝 없음)", y_test, y_pred, elapsed))
    except ImportError:
        print("\n⚠️  tabpfn 패키지가 설치되어 있지 않습니다. `pip install tabpfn` 후 다시 실행하세요.")
    except Exception as e:
        print(f"\n❌ TabPFN 실행 실패: {e}")

    # ── 요약 ──
    print("\n" + "=" * 60)
    print("요약 비교 (test set, MAE/RMSE는 낮을수록, R²는 높을수록 좋음)")
    print("=" * 60)
    for r in results:
        print(f"  {r['model']:32s} MAE={r['mae']:7.2f}  RMSE={r['rmse']:7.2f}  R²={r['r2']:.4f}  ({r['seconds']:.1f}s)")


if __name__ == "__main__":
    main()
