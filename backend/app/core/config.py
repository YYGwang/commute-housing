import os
from dotenv import load_dotenv

load_dotenv()


class Settings:
    DATABASE_URL: str = os.getenv("DATABASE_URL", "")
    ODSAY_API_KEY: str = os.getenv("ODSAY_API_KEY", "")
    NAVER_CLIENT_ID: str = os.getenv("NAVER_CLIENT_ID", "")
    NAVER_CLIENT_SECRET: str = os.getenv("NAVER_CLIENT_SECRET", "")
    KAKAO_REST_API_KEY: str = os.getenv("KAKAO_REST_API_KEY", "")
    MOLIT_API_KEY: str = os.getenv("MOLIT_API_KEY", "")
    MOCK_ISOCHRONE: bool = os.getenv("MOCK_ISOCHRONE", "false").lower() == "true"
    OPENAI_API_KEY: str = os.getenv("OPENAI_API_KEY", "")

    # 관리자 로그인 (JWT) — 비밀 키는 .env 에만 (32자 이상 무작위), 토큰 유효 시간(분)
    JWT_SECRET: str = os.getenv("JWT_SECRET", "")
    JWT_EXPIRE_MIN: int = int(os.getenv("JWT_EXPIRE_MIN", "480"))

    # 동네 온톨로지 그래프 (Neo4j Aura) — 역세권/상권밀집도 등 동 단위 개념 저장
    NEO4J_URI: str = os.getenv("NEO4J_URI", "")
    NEO4J_USER: str = os.getenv("NEO4J_USER", "")
    NEO4J_PASSWORD: str = os.getenv("NEO4J_PASSWORD", "")

    # 적정가 예측 모델 (XGBoost, joblib 저장본)
    RENT_MODEL_PATH: str = os.getenv(
        "RENT_MODEL_PATH",
        os.path.join(os.path.dirname(__file__), "../../models/rent_model.pkl"),
    )

    # AI 리포트 생성 (지식 증류 LoRA 모델, MLX 기반 — Apple Silicon 로컬 전용)
    REPORT_LLM_ENABLED: bool = os.getenv("REPORT_LLM_ENABLED", "true").lower() == "true"
    REPORT_LLM_BASE_MODEL: str = os.getenv(
        "REPORT_LLM_BASE_MODEL", "mlx-community/Llama-3.2-1B-Instruct-4bit"
    )
    REPORT_LLM_ADAPTER_PATH: str = os.getenv(
        "REPORT_LLM_ADAPTER_PATH",
        os.path.join(os.path.dirname(__file__), "../../models/lora_adapters_v2"),
    )
    REPORT_LLM_MAX_TOKENS: int = int(os.getenv("REPORT_LLM_MAX_TOKENS", "300"))


settings = Settings()
