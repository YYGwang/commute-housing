# 정형 데이터 ML 공부 로드맵 — XGBoost부터 TabPFN까지

> 이 자료는 `commute-housing` 프로젝트의 관악구 월세 적정가 모델(XGBoost)을 출발점으로,
> "왜 지금 XGBoost를 쓰는가"와 "그 다음 세대 모델들은 무엇이 다른가"를 스스로 설명할 수 있게
> 되는 것을 목표로 한다. 각 챕터 끝에는 우리 프로젝트 데이터(`monthly_rent_model_dataset`)로
> 직접 돌려보는 실습이 붙어 있다.

## 학습 순서와 예상 시간

| 순서 | 파일 | 주제 | 예상 시간 | 선행 |
|---|---|---|---|---|
| 0 | `01_사전지식.md` | 회귀·손실함수·미분·테일러 전개·결정트리·앙상블·그래디언트 부스팅 | 6~8h | 없음 |
| 1 | `02_XGBoost.md` | XGBoost 목적함수 유도, 리프 가중치, 분할 이득, 정규화, SHAP | 5~6h | 0 |
| 2 | `03_LightGBM_CatBoost.md` | 히스토그램/leaf-wise/GOSS/EFB, Ordered TS, Ordered Boosting | 3~4h | 1 |
| 3 | `04_신경망기초.md` | MLP·역전파·임베딩·BatchNorm·Dropout·softmax/sparsemax·attention | 6~8h | 0 |
| 4 | `05_임베딩_WideDeep.md` | Entity Embedding, Wide & Deep | 2~3h | 3 |
| 5 | `06_TabNet.md` | 순차 attention, sparsemax 마스크, prior scale, 희소성 손실 | 4~5h | 4 |
| 6 | `07_Transformer계열.md` | NODE, FT-Transformer, SAINT | 4~5h | 5 |
| 7 | `08_TabPFN.md` | PFN, 베이지안 사후예측, in-context learning, 합성 prior | 4~5h | 6 |

총 35~45시간. 하루 1.5시간이면 한 달 코스.

## 이 자료를 읽는 법

- **수식이 나오면 손으로 한 번 따라 쓰기.** 눈으로만 읽으면 "본 것 같은" 느낌만 남는다.
- 각 챕터의 **"직접 확인해보기"** 실습은 반드시 돌려본다. 결과가 예상과 다르면 그게 배우는 지점이다.
- **"이 모델이 이전 모델의 무엇을 바꿨는가"** 한 줄 요약을 챕터마다 자기 말로 써본다 (각 파일 끝에 빈칸이 있다).
- 챕터를 다 읽고 나면 `commute-housing` 코드에서 그 개념이 쓰인 곳을 찾아본다.
  예) `backend/scripts/train_rent_model.py`의 `PARAM_DIST`에 있는 `gamma`, `reg_lambda`, `min_child_weight`가
  `02_XGBoost.md`의 어느 수식에 해당하는지.

## 발전 흐름 한 장 요약

```
  [결정트리]  ──배깅──▶ 랜덤포레스트
      │
      └──부스팅──▶ AdaBoost ──▶ Gradient Boosting(Friedman) ──▶ XGBoost ──┬──▶ LightGBM
                                                                          └──▶ CatBoost
  ─────────────────────────────── 신경망 진입 ───────────────────────────────
  [MLP]  ──범주형 처리──▶ Entity Embedding ──▶ Wide & Deep
                                                   │
                        "트리의 분기를 미분 가능하게" ──▶ TabNet(sparsemax 마스크) / NODE(entmax 소프트 트리)
                                                   │
                        "피처를 토큰처럼"           ──▶ FT-Transformer ──▶ SAINT(샘플 간 attention)
                                                   │
                        "학습 없이 즉석 추론"       ──▶ TabPFN(사전학습 + in-context)
```

세 가지 축으로 보면 정리가 된다.

1. **범주형 표현**: 원-핫 → 학습되는 임베딩
2. **분기(decision) 방식**: 하드 분기(트리) → 소프트/미분가능 분기(sparsemax, entmax) → attention으로 전역 상호작용
3. **학습 패러다임**: 데이터셋마다 처음부터 학습 → 사전학습+미세조정 → 학습 없이 in-context 추론

## 실습 환경

```bash
cd commute-housing/backend
source .venv/bin/activate
pip install -r requirements.txt                       # 앱 의존성 (xgboost, torch, tabpfn 포함)
pip install -r ../docs/study/requirements-study.txt   # 실습 전용 (lightgbm, catboost, pytorch-tabnet, entmax, shap 최신)
python3 -c "import xgboost, lightgbm, catboost, torch, tabpfn; print('ok')"
```

실습 코드는 전부 `backend/` 디렉토리에서 실행하는 것을 전제로 하고,
데이터는 `scripts/benchmark_tabpfn_vs_xgboost.py`의 `load_data()`와 같은 방식으로 불러온다.
공통 유틸을 `docs/study/study_utils.py`에 두었으니 실습마다 `from study_utils import load_rent_data`로 쓰면 된다.

> `shap` 패키지가 numpy 2.x와 충돌하는 문제가 있으면 `pip install "numpy<2"` 로 내리거나
> `pip install -U shap` 으로 올려서 해결한다. (TabPFN은 numpy 2.x가 필요할 수 있으니 실습용 venv를 따로 파는 것도 방법)

## 추천 외부 자료 (순서대로)

- StatQuest (YouTube) — "Gradient Boost Part 1~4", "XGBoost Part 1~4": 수식 없이 직관부터 잡기에 최고
- 원 논문: Chen & Guestrin, *XGBoost: A Scalable Tree Boosting System* (2016) — `02` 읽은 뒤 2장만 읽어도 된다
- Ke et al., *LightGBM* (2017) / Prokhorenkova et al., *CatBoost* (2018)
- Arik & Pfister, *TabNet* (2019)
- Gorishniy et al., *Revisiting Deep Learning Models for Tabular Data* (2021) — FT-Transformer, 그리고 "왜 아직 GBDT가 강한가"의 실증
- Grinsztajn et al., *Why do tree-based models still outperform deep learning on tabular data?* (2022)
- Hollmann et al., *TabPFN* (2022) 및 Nature (2025) 버전
