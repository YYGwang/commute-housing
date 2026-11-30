"""
관악구 월세 적정가 판별 모델 학습 스크립트

사용법:
  python scripts/train_rent_model.py

설명:
  monthly_rent_model_dataset 테이블(전처리 완료본)을 읽어와
  XGBoost 회귀 모델로 월세를 예측하고, SHAP으로 피처별 기여도를 분석한다.

  타겟: monthly_rent_man_won
  피처: area_m2, deposit_man_won, building_age, lat, lng, subway_distance_m,
        floor, house_type(연립/다세대 이진 인코딩)

  결과물:
    - models/rent_model.pkl        학습된 모델
    - models/feature_importance.png  피처 중요도 그래프
    - models/shap_summary.png        SHAP 요약 플롯
"""

import os
import sys
import joblib
import numpy as np
import pandas as pd
import psycopg2
import matplotlib
matplotlib.use("Agg")  # 화면 없는 환경에서도 그래프 저장 가능하게
import matplotlib.pyplot as plt

from sklearn.model_selection import train_test_split, RandomizedSearchCV
from sklearn.metrics import mean_absolute_error, mean_squared_error, r2_score
import xgboost as xgb
import shap

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from dotenv import load_dotenv
load_dotenv(os.path.join(os.path.dirname(__file__), "../../.env"))

NUMERIC_FEATURE_COLS = ["area_m2", "deposit_man_won", "building_age", "lat", "lng", "subway_distance_m", "floor"]
CATEGORICAL_COL = "house_type"  # 연립 / 다세대
FEATURE_COLS = NUMERIC_FEATURE_COLS + ["house_type_encoded"]
TARGET_COL = "monthly_rent_man_won"

MODELS_DIR = os.path.join(os.path.dirname(__file__), "../models")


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

    # floor, subway_distance_m 등 결측치 있는 행 제거
    before = len(df)
    df = df.dropna(subset=NUMERIC_FEATURE_COLS + [CATEGORICAL_COL, TARGET_COL])
    print(f"[결측치 제거] {before}건 -> {len(df)}건")

    # house_type 이진 인코딩 (다세대=1, 연립=0)
    df["house_type_encoded"] = (df[CATEGORICAL_COL] == "다세대").astype(int)
    print(f"[인코딩] house_type 분포: {df[CATEGORICAL_COL].value_counts().to_dict()}")

    return df


PARAM_DIST = {
    "n_estimators": [100, 200, 300, 500, 800, 1000],
    "max_depth": [3, 4, 5, 6, 7, 8],
    "learning_rate": [0.01, 0.02, 0.03, 0.05, 0.08, 0.1, 0.2],
    "subsample": [0.6, 0.7, 0.8, 0.9, 1.0],
    "colsample_bytree": [0.6, 0.7, 0.8, 0.9, 1.0],
    "min_child_weight": [1, 3, 5, 7, 10],
    "gamma": [0, 0.1, 0.2, 0.3, 0.5],
    "reg_alpha": [0, 0.01, 0.1, 1],
    "reg_lambda": [0.5, 1, 1.5, 2, 3],
}


def train_and_evaluate(df: pd.DataFrame, n_iter: int = 50, cv: int = 5):
    X = df[FEATURE_COLS]
    y = df[TARGET_COL]

    X_train, X_test, y_train, y_test = train_test_split(
        X, y, test_size=0.2, random_state=42
    )
    print(f"[분할] train={len(X_train)}건, test={len(X_test)}건")

    base_model = xgb.XGBRegressor(random_state=42, n_jobs=-1)

    print(f"\n[하이퍼파라미터 튜닝] RandomizedSearchCV 시작 (n_iter={n_iter}, cv={cv})")
    print("  (데이터 규모에 따라 수 분 정도 걸릴 수 있습니다...)")

    search = RandomizedSearchCV(
        estimator=base_model,
        param_distributions=PARAM_DIST,
        n_iter=n_iter,
        scoring="neg_root_mean_squared_error",
        cv=cv,
        random_state=42,
        n_jobs=-1,
        verbose=1,
    )
    search.fit(X_train, y_train)

    print("\n[튜닝 완료] 최적 하이퍼파라미터:")
    for k, v in search.best_params_.items():
        print(f"  {k:20s}: {v}")
    print(f"  (CV 기준 best RMSE: {-search.best_score_:.2f} 만원)")

    model = search.best_estimator_

    y_pred = model.predict(X_test)
    mae = mean_absolute_error(y_test, y_pred)
    rmse = np.sqrt(mean_squared_error(y_test, y_pred))
    r2 = r2_score(y_test, y_pred)

    print("\n" + "=" * 50)
    print("모델 평가 결과 (test set, 튜닝된 모델)")
    print(f"  MAE  (평균 절대 오차) : {mae:.2f} 만원")
    print(f"  RMSE (평균 제곱근 오차): {rmse:.2f} 만원")
    print(f"  R²   (설명력)         : {r2:.4f}")
    print("=" * 50)

    return model, X_train, X_test, y_test, y_pred


def analyze_feature_importance(model, X_train):
    importance = model.feature_importances_
    sorted_idx = np.argsort(importance)[::-1]

    print("\n피처 중요도 (XGBoost 내장 기준):")
    for idx in sorted_idx:
        print(f"  {FEATURE_COLS[idx]:20s}: {importance[idx]:.4f}")

    os.makedirs(MODELS_DIR, exist_ok=True)
    plt.figure(figsize=(8, 5))
    plt.barh(
        [FEATURE_COLS[i] for i in sorted_idx],
        [importance[i] for i in sorted_idx],
    )
    plt.xlabel("Importance")
    plt.title("Feature Importance (XGBoost)")
    plt.tight_layout()
    plt.savefig(os.path.join(MODELS_DIR, "feature_importance.png"))
    plt.close()
    print(f"\n[저장] {MODELS_DIR}/feature_importance.png")


def analyze_shap(model, X_train, X_test):
    print("\n[SHAP] 값 계산 중...")
    explainer = shap.TreeExplainer(model)
    shap_values = explainer.shap_values(X_test)

    plt.figure()
    shap.summary_plot(shap_values, X_test, show=False)
    plt.tight_layout()
    plt.savefig(os.path.join(MODELS_DIR, "shap_summary.png"))
    plt.close()
    print(f"[저장] {MODELS_DIR}/shap_summary.png")

    return explainer


def main():
    df = load_data()

    if len(df) == 0:
        print("데이터가 없습니다. monthly_rent_model_dataset 테이블을 확인하세요.")
        return

    model, X_train, X_test, y_test, y_pred = train_and_evaluate(df)
    analyze_feature_importance(model, X_train)
    explainer = analyze_shap(model, X_train, X_test)

    os.makedirs(MODELS_DIR, exist_ok=True)
    joblib.dump({"model": model, "explainer": explainer, "features": FEATURE_COLS},
                os.path.join(MODELS_DIR, "rent_model.pkl"))
    print(f"\n[저장] {MODELS_DIR}/rent_model.pkl")

    # 샘플 예측 5건 비교
    print("\n샘플 예측 비교 (실제 vs 예측):")
    sample = pd.DataFrame({"실제": y_test.values[:5], "예측": y_pred[:5].round(1)})
    print(sample.to_string(index=False))


if __name__ == "__main__":
    main()
