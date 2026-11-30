"""
LoRA 파인튜닝용 데이터 변환 스크립트

배경:
  generate_report_training_data.py로 만든 {입력JSON, GPT-4o 리포트} 쌍을
  mlx-lm의 LoRA 파인튜닝이 요구하는 채팅 포맷(train.jsonl / valid.jsonl)으로 변환한다.
  Teacher(GPT-4o)에게 실제로 줬던 것과 동일한 system/user 프롬프트 구조를 그대로 써서,
  Student 모델이 같은 입력-출력 매핑을 배우도록 한다.

사용법:
  python scripts/prepare_lora_data.py
  (backend/data/lora/train.jsonl, valid.jsonl 생성)
"""

import json
import os
import random

INPUT_PATH = os.path.join(os.path.dirname(__file__), "../data/report_training_pairs.jsonl")
OUTPUT_DIR = os.path.join(os.path.dirname(__file__), "../data/lora")

SYSTEM_PROMPT = """당신은 청년 주거 추천 서비스의 부동산 데이터 분석 리포트를 작성하는 애널리스트입니다.
객관적이고 보고서식 톤으로 작성하세요. 감정적 표현이나 과장된 마케팅 문구는 쓰지 마세요.
숫자는 주어진 데이터를 근거로만 언급하고, 데이터에 없는 내용은 추측하지 마세요.
3~5문장 이내로 간결하게 작성하세요."""

VALID_RATIO = 0.15


def build_chat_example(pair: dict) -> dict:
    input_json = pair["input"]
    user_prompt = f"다음 데이터를 바탕으로 리포트를 작성해주세요:\n{json.dumps(input_json, ensure_ascii=False, indent=2)}"
    return {
        "messages": [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": user_prompt},
            {"role": "assistant", "content": pair["output"]},
        ]
    }


def main():
    if not os.path.exists(INPUT_PATH):
        print(f"입력 파일이 없습니다: {INPUT_PATH}")
        print("먼저 python scripts/generate_report_training_data.py 를 실행하세요.")
        return

    pairs = []
    with open(INPUT_PATH, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line:
                pairs.append(json.loads(line))

    print(f"[로드] {len(pairs)}건")

    examples = [build_chat_example(p) for p in pairs]
    random.seed(42)
    random.shuffle(examples)

    n_valid = max(1, int(len(examples) * VALID_RATIO))
    valid_examples = examples[:n_valid]
    train_examples = examples[n_valid:]

    os.makedirs(OUTPUT_DIR, exist_ok=True)

    train_path = os.path.join(OUTPUT_DIR, "train.jsonl")
    valid_path = os.path.join(OUTPUT_DIR, "valid.jsonl")

    with open(train_path, "w", encoding="utf-8") as f:
        for ex in train_examples:
            f.write(json.dumps(ex, ensure_ascii=False) + "\n")

    with open(valid_path, "w", encoding="utf-8") as f:
        for ex in valid_examples:
            f.write(json.dumps(ex, ensure_ascii=False) + "\n")

    print(f"[저장] train={len(train_examples)}건 -> {train_path}")
    print(f"[저장] valid={len(valid_examples)}건 -> {valid_path}")
    print("\n주의: 데이터가 매우 적어(파일럿 24건) LoRA 결과가 불안정할 수 있습니다.")
    print("파이프라인 동작 확인용으로 진행하고, 이후 데이터를 수백~수천 건으로 늘리는 것을 권장합니다.")


if __name__ == "__main__":
    main()
