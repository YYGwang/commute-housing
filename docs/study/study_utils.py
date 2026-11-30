"""
공부자료 실습 공통 유틸.

사용법 (backend 디렉토리에서):
    import sys; sys.path.insert(0, "../docs/study")
    from study_utils import load_rent_data, split

또는 docs/study 디렉토리에서 바로 실행해도 된다 (.env 경로를 자동으로 찾는다).
"""
import os

import numpy as np
import pandas as pd
import psycopg2
from dotenv import load_dotenv
from sklearn.model_selection import train_test_split

# .env는 프로젝트 루트(commute-housing/.env)에 있다.
_HERE = os.path.dirname(os.path.abspath(__file__))
load_dotenv(os.path.join(_HERE, "../../.env"))

NUMERIC_FEATURE_COLS = ["area_m2", "deposit_man_won", "building_age", "lat", "lng", "subway_distance_m", "floor"]
CATEGORICAL_COL = "house_type"
FEATURE_COLS = NUMERIC_FEATURE_COLS + ["house_type_encoded"]
TARGET_COL = "monthly_rent_man_won"


def _conn():
    url = os.getenv("DATABASE_URL", "")
    url = url.replace("postgresql+asyncpg://", "postgresql://").replace("postgresql+psycopg2://", "postgresql://")
    return psycopg2.connect(url, sslmode="require")


def load_rent_data() -> pd.DataFrame:
    """관악구 월세 모델 학습용 데이터셋. train_rent_model.py와 동일한 전처리."""
    with _conn() as conn:
        df = pd.read_sql(
            f"SELECT {', '.join(NUMERIC_FEATURE_COLS)}, {CATEGORICAL_COL}, {TARGET_COL} FROM monthly_rent_model_dataset",
            conn,
        )
    df = df.dropna(subset=NUMERIC_FEATURE_COLS + [CATEGORICAL_COL, TARGET_COL]).reset_index(drop=True)
    df["house_type_encoded"] = (df[CATEGORICAL_COL] == "다세대").astype(int)
    return df


def split(df: pd.DataFrame, test_size: float = 0.2, seed: int = 42):
    """모든 실습이 같은 분할을 쓰도록 고정 (random_state=42, train_rent_model.py와 동일)."""
    X = df[FEATURE_COLS]
    y = df[TARGET_COL]
    return train_test_split(X, y, test_size=test_size, random_state=seed)


def report(name: str, y_true, y_pred) -> dict:
    """MAE / RMSE / R² 한 줄 출력."""
    from sklearn.metrics import mean_absolute_error, mean_squared_error, r2_score

    mae = mean_absolute_error(y_true, y_pred)
    rmse = float(np.sqrt(mean_squared_error(y_true, y_pred)))
    r2 = r2_score(y_true, y_pred)
    print(f"{name:32s} MAE={mae:7.2f}  RMSE={rmse:7.2f}  R²={r2:.4f}")
    return {"name": name, "mae": mae, "rmse": rmse, "r2": r2}
