"""
AI 리포트 생성 서비스 (지식 증류 모델)

GPT-4o가 생성한 300건의 예시로 LoRA 파인튜닝한 소형 모델(Llama 3.2 1B, MLX)을 이용해
집계 통계/개별매물 데이터를 자연어 리포트로 변환한다.

주의: mlx-lm은 Apple Silicon(M1/M2/...) 전용이다. 이 백엔드를 그 외 환경(리눅스 서버 등)에서
돌릴 경우 mlx가 설치되어 있지 않거나 GPU가 없어 실패하므로, import/로드 실패 시
REPORT_LLM_ENABLED를 자동으로 끄고 502로 안내만 반환한다 (서비스 전체가 죽지 않도록).
"""
import asyncio
import json
from concurrent.futures import ThreadPoolExecutor

from app.core.config import settings

SYSTEM_PROMPT = """당신은 청년 주거 추천 서비스의 부동산 데이터 분석 리포트를 작성하는 애널리스트입니다.
객관적이고 보고서식 톤으로 작성하세요. 감정적 표현이나 과장된 마케팅 문구는 쓰지 마세요.
숫자는 주어진 데이터를 근거로만 언급하고, 데이터에 없는 내용은 추측하지 마세요.
3~5문장 이내로 간결하게 작성하세요. 접두어("리포트:", "보고서:" 등) 없이 바로 본문으로 시작하세요."""

# MLX는 GPU 스트림을 스레드별로 관리한다. 모델을 로드한 스레드와 다른 스레드에서
# 추론을 실행하면 "There is no Stream(gpu, 1) in current thread." 오류가 난다.
# 그래서 로드/생성을 항상 이 전용 단일 스레드 안에서만 실행한다.
_executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="mlx-report")

_state = {"loaded": False, "available": None, "model": None, "tokenizer": None}


def _lazy_load():
    """(mlx 전용 스레드 안에서만 호출) 최초 호출 시 한 번만 모델+어댑터를 메모리에 로드."""
    if _state["loaded"]:
        return
    _state["loaded"] = True

    if not settings.REPORT_LLM_ENABLED:
        _state["available"] = False
        return

    try:
        import mlx.core as mx

        # mlx.core는 "메인 스레드"에서 처음 import될 때만 기본 GPU 스트림을 자동으로
        # 만들어준다. 우리가 만든 전용 워커 스레드는 메인 스레드가 아니므로 그 자동
        # 초기화 혜택을 못 받는다 — 그래서 이 스레드용 스트림을 직접 만들어 등록해준다.
        mx.set_default_stream(mx.new_stream(mx.default_device()))

        from mlx_lm import load

        model, tokenizer = load(
            settings.REPORT_LLM_BASE_MODEL,
            adapter_path=settings.REPORT_LLM_ADAPTER_PATH,
        )
        _state["model"] = model
        _state["tokenizer"] = tokenizer
        _state["available"] = True
    except Exception as e:
        # mlx 미설치(비-Apple Silicon 환경) 또는 어댑터 경로 오류 등
        print(f"[report_llm] AI 리포트 모델 로드 실패 — 이 기능은 비활성화됩니다: {e!r}")
        _state["available"] = False


def _load_and_generate_sync(input_json: dict) -> str:
    """mlx 전용 스레드에서 실행되는 함수. 로드와 생성을 같은 스레드 안에서 처리한다."""
    _lazy_load()
    if not _state["available"]:
        raise RuntimeError(
            "AI 리포트 모델을 사용할 수 없습니다. Apple Silicon(M1/M2/...) 환경에서 "
            "mlx-lm이 설치되어 있고 REPORT_LLM_ADAPTER_PATH가 올바른지 확인하세요."
        )

    from mlx_lm import generate as mlx_generate

    model = _state["model"]
    tokenizer = _state["tokenizer"]

    user_prompt = f"다음 데이터를 바탕으로 리포트를 작성해주세요:\n{json.dumps(input_json, ensure_ascii=False, indent=2)}"
    messages = [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": user_prompt},
    ]
    prompt = tokenizer.apply_chat_template(messages, tokenize=False, add_generation_prompt=True)

    text = mlx_generate(
        model, tokenizer, prompt=prompt,
        max_tokens=settings.REPORT_LLM_MAX_TOKENS,
        verbose=False,
    )
    return text.strip()


async def generate_report(input_json: dict) -> str:
    """
    input_json: valuation.get_search_summary_stats() 또는 get_property_eval()의 반환값.
    동기(블로킹) 추론이므로 이벤트 루프를 막지 않도록, 그리고 MLX 스트림 문제를 피하려고
    항상 동일한 전용 스레드(_executor)에서 실행한다.
    """
    loop = asyncio.get_event_loop()
    return await loop.run_in_executor(_executor, _load_and_generate_sync, input_json)
