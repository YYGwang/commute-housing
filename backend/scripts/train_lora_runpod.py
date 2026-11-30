"""
RunPod GPU에서 실행할 LoRA 파인튜닝 스크립트

배경:
  prepare_lora_data.py로 만든 data/lora/train.jsonl, valid.jsonl(채팅 포맷)을
  이용해 소형 오픈소스 모델을 LoRA로 파인튜닝한다. RunPod GPU 팟에서 실행하도록
  transformers + peft + trl(SFTTrainer) 표준 스택을 사용한다.

사용법 (RunPod 팟 안에서):
  pip install -r requirements_lora.txt
  python train_lora_runpod.py

결과물:
  ./lora_adapters/ 에 LoRA 어댑터 가중치 저장
"""

import json
import os

import torch
from datasets import Dataset
from peft import LoraConfig
from transformers import AutoModelForCausalLM, AutoTokenizer, BitsAndBytesConfig
from trl import SFTTrainer, SFTConfig

# 기본은 게이팅 없는 Qwen2.5 1.5B — 로그인/라이선스 동의 없이 바로 다운로드됨.
# Llama 3.2 1B를 쓰고 싶으면 아래 MODEL_NAME을 바꾸고 huggingface-cli login 먼저 실행
# (meta-llama/Llama-3.2-1B-Instruct는 HF에서 라이선스 동의 필요, 승인은 보통 즉시)
MODEL_NAME = os.getenv("LORA_BASE_MODEL", "Qwen/Qwen2.5-1.5B-Instruct")

DATA_DIR = "./data/lora"
OUTPUT_DIR = "./lora_adapters"


def load_jsonl_as_dataset(path: str) -> Dataset:
    rows = []
    with open(path, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line:
                rows.append(json.loads(line))
    return Dataset.from_list(rows)


def main():
    print(f"[모델] {MODEL_NAME} 로드 중...")
    tokenizer = AutoTokenizer.from_pretrained(MODEL_NAME)
    if tokenizer.pad_token is None:
        tokenizer.pad_token = tokenizer.eos_token

    bnb_config = BitsAndBytesConfig(
        load_in_4bit=True,
        bnb_4bit_quant_type="nf4",
        bnb_4bit_compute_dtype=torch.bfloat16,
    )

    model = AutoModelForCausalLM.from_pretrained(
        MODEL_NAME,
        quantization_config=bnb_config,
        device_map="auto",
    )

    train_dataset = load_jsonl_as_dataset(os.path.join(DATA_DIR, "train.jsonl"))
    valid_dataset = load_jsonl_as_dataset(os.path.join(DATA_DIR, "valid.jsonl"))
    print(f"[데이터] train={len(train_dataset)}건, valid={len(valid_dataset)}건")

    lora_config = LoraConfig(
        r=16,
        lora_alpha=32,
        lora_dropout=0.05,
        target_modules=["q_proj", "k_proj", "v_proj", "o_proj"],
        task_type="CAUSAL_LM",
    )

    training_args = SFTConfig(
        output_dir=OUTPUT_DIR,
        num_train_epochs=3,          # 데이터가 24건뿐이라 여러 epoch 필요
        per_device_train_batch_size=2,
        gradient_accumulation_steps=2,
        learning_rate=2e-4,
        logging_steps=1,
        eval_strategy="epoch",
        save_strategy="epoch",
        bf16=True,
        report_to="none",
        max_length=1024,
    )

    trainer = SFTTrainer(
        model=model,
        args=training_args,
        train_dataset=train_dataset,
        eval_dataset=valid_dataset,
        peft_config=lora_config,
    )

    print("[학습] 시작...")
    trainer.train()

    trainer.save_model(OUTPUT_DIR)
    tokenizer.save_pretrained(OUTPUT_DIR)
    print(f"\n[완료] LoRA 어댑터 저장 -> {OUTPUT_DIR}")


if __name__ == "__main__":
    main()
