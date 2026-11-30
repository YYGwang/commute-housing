# 06. TabNet — 트리의 "피처 고르기"를 attention 으로 미분 가능하게

> 선행: `04_신경망기초.md` (BatchNorm, GLU, sparsemax), `01` §5 (트리의 성질)
> 논문: Arik & Pfister, *TabNet: Attentive Interpretable Tabular Learning* (Google, 2019 / AAAI 2021)
> 한 줄: **"각 단계마다 어떤 피처를 볼지 sparsemax 로 고르고(마스크), 고른 피처만으로 처리한 결과를 누적한다. 트리처럼 순차적이고 희소하지만, 전부 미분 가능하다."**

---

## 1. 설계 동기 — 트리의 장점을 신경망에 이식하기

논문이 꼽은 트리의 장점 세 가지와 TabNet 의 대응:

| 트리의 장점 | TabNet 의 장치 |
|---|---|
| 피처를 **일부만 골라** 쓴다 (희소성) | sparsemax 마스크 $M[i]$ |
| **순차적** 결정 (앞 결정이 뒤에 영향) | $N_{\text{steps}}$ 개의 결정 단계, prior scale $P[i]$ |
| 어떤 피처가 쓰였는지 **해석 가능** | 마스크 자체가 피처 중요도 |

그리고 신경망의 장점(end-to-end 학습, 임베딩, 표현학습, 자기지도 사전학습)을 그대로 가져간다.

**"트리처럼 동작할 수 있다"의 증명 스케치 (논문 Fig. 3).** 피처 2개 $x_1, x_2$ 에 대해 마스크가 $x_1$ 만 통과시키고, FC 가중치를 $[C, -C]$ 처럼 크게 잡아 ReLU 를 통과시키면 출력이 "$x_1 > a$ 이면 큰 값, 아니면 0" 처럼 계단에 가까워진다. 두 단계의 출력을 더하면 $x_1 > a$ 와 $x_2 > b$ 로 나뉜 4개 영역이 만들어진다 — 깊이 2 트리와 같은 결정 경계. 즉 TabNet 은 트리를 **포함**하는 함수족이다.

---

## 2. 전체 구조

```
                ┌─────────────────────────────────────────────────────────────┐
 features ─ BN ─┤  step 1          step 2                 step N              │
   f∈R^{B×D}    │  ┌────────┐      ┌────────┐             ┌────────┐         │
                │  │Attentive│ M[1] │Attentive│ M[2]  ...   │Attentive│ M[N]    │
                │  │Transf.  │──┐   │Transf.  │──┐          │Transf.  │──┐      │
                │  └────▲───┘  │   └────▲───┘  │          └────▲───┘  │      │
                │   a[0]│   M⊙f▼    a[1]│   M⊙f▼           a[N-1]│  M⊙f▼      │
                │  ┌────┴─────────┐┌────┴─────────┐       ┌────┴─────────┐    │
                │  │Feature Transf.││Feature Transf.│  ...  │Feature Transf.│   │
                │  └──┬───────┬───┘└──┬───────┬───┘       └──┬───────┬───┘    │
                │   d[1]     a[1]   d[2]     a[2]          d[N]     a[N]      │
                └────┼────────────────┼─────────────────────┼─────────────────┘
                     └─── ReLU ───────┴──── (+) ────────────┘ ──▶ FC ──▶ ŷ
```

- $B$: 배치 크기, $D$: 피처 수(임베딩 후), $N_{\text{steps}}$: 결정 단계 수 (보통 3~10)
- 각 단계 출력이 둘로 나뉜다: $d[i] \in \mathbb R^{B\times N_d}$ (**decision**, 최종 예측에 기여), $a[i]\in\mathbb R^{B\times N_a}$ (**attention**, 다음 단계 마스크 계산에 사용)

---

## 3. 단계별 수식

### 3.1 입력
원시 피처에 BatchNorm 만 한다 (Ghost BN). 범주형은 임베딩으로 먼저 연속화. 결과 $f \in \mathbb R^{B\times D}$.

### 3.2 Attentive Transformer — 마스크 만들기
이전 단계의 $a[i-1]$ 로부터 "이번엔 어떤 피처를 볼지":

$$
M[i] = \text{sparsemax}\Big( P[i-1] \odot h_i\big(a[i-1]\big) \Big),
\qquad h_i = \text{BN}\circ\text{FC}
$$

- $h_i(a[i-1]) \in \mathbb R^{B\times D}$: 피처별 "관심 점수"
- sparsemax 는 **행(샘플)별로** 적용 → 각 샘플마다 $\sum_j M[i]_{b,j} = 1$, 대부분은 0
- **샘플마다 마스크가 다르다** (instance-wise feature selection). 트리도 샘플마다 지나가는 경로가 다르니 같은 정신.

### 3.3 Prior scale — "이미 쓴 피처는 덜 보기"
$$
P[i] = \prod_{j=1}^{i} \big(\gamma - M[j]\big), \qquad P[0] = \mathbf 1
$$

- $\gamma = 1$: 한 번 완전히($M=1$) 쓴 피처는 $P=0$ → 다시 못 씀. 단계마다 **서로 다른 피처**를 강제.
- $\gamma > 1$ (기본 1.3~1.5): 재사용 허용하되 페널티. 우리 데이터처럼 피처가 8개뿐이면 $\gamma$ 를 크게 잡아야 한다(안 그러면 단계 수 > 피처 수일 때 볼 게 없어진다).
- 이 곱이 sparsemax **안**에 들어가므로 "이미 쓴 피처의 점수를 깎는" 효과.

### 3.4 마스킹
$$
\tilde f[i] = M[i] \odot f
$$

### 3.5 Feature Transformer — 고른 피처 처리
```
 M⊙f ─▶ [FC ─ BN ─ GLU] ─▶ [FC ─ BN ─ GLU] ─▶ [FC ─ BN ─ GLU] ─▶ [FC ─ BN ─ GLU] ─▶ split ─▶ (d[i], a[i])
         └── 모든 단계가 공유 (shared) ──┘  └── 단계별 독립 (step-dependent) ──┘
              각 블록 사이는 residual, √0.5 로 스케일
```

- 공유 블록: 파라미터 효율 + 안정성. 단계별 블록: 각 단계의 특화.
- GLU (`04` §10): 게이트로 정보 선택. residual 에 $\sqrt{0.5}$ 를 곱하는 건 합쳤을 때 분산이 안 커지게 하는 정규화.
- 출력을 $[d[i]\,;\,a[i]]$ 로 자른다. $N_d$, $N_a$ 가 하이퍼파라미터 (보통 같게, 8~64).

### 3.6 출력 집계
$$
d_{\text{out}} = \sum_{i=1}^{N_{\text{steps}}} \text{ReLU}\big(d[i]\big),\qquad \hat y = W_{\text{final}}\, d_{\text{out}}
$$

**부스팅과의 유사성**: 단계별 출력을 **더한다** — 각 단계가 "잔여 정보"를 처리해 기여하는 구조가 $F_m = F_{m-1} + h_m$ 과 닮았다. 차이는 TabNet 은 전체를 한 번에 역전파로 학습한다는 것.

### 3.7 희소성 손실
마스크가 정말 희소해지도록 엔트로피 벌점을 준다:

$$
L_{\text{sparse}} = \frac{1}{N_{\text{steps}}\cdot B}\sum_{i=1}^{N_{\text{steps}}}\sum_{b=1}^{B}\sum_{j=1}^{D} -M[i]_{b,j}\,\log\big(M[i]_{b,j} + \epsilon\big)
$$

$$
L_{\text{total}} = L_{\text{task}} + \lambda_{\text{sparse}}\, L_{\text{sparse}}
$$

엔트로피가 작다 = 확률질량이 몇 개 피처에 몰려 있다. $\lambda_{\text{sparse}}$ (기본 $10^{-3}$)로 조절. 피처가 많고 잡음 피처가 섞인 데이터에서 효과가 크다.

---

## 4. 해석 가능성 — 마스크를 읽는 법

### 4.1 단계별 중요도
$M[i]_{b,j}$ 가 "샘플 $b$ 의 단계 $i$ 에서 피처 $j$ 를 얼마나 봤나". 그 자체로 국소(instance-wise) 설명.

### 4.2 전체 집계 중요도
단계마다 최종 출력에 기여한 크기가 다르므로 그걸로 가중 평균한다:

$$
\eta_b[i] = \sum_{c=1}^{N_d} \text{ReLU}\big(d_{b,c}[i]\big)
\qquad(\text{단계 } i \text{ 가 샘플 } b \text{ 출력에 기여한 양})
$$
$$
M_{\text{agg}, b,j} = \frac{\sum_i \eta_b[i]\, M[i]_{b,j}}{\sum_j \sum_i \eta_b[i]\, M[i]_{b,j}}
$$

SHAP 과의 차이: SHAP 은 "기여의 크기와 방향"(+/−), TabNet 마스크는 "얼마나 참조했나"(0~1, 방향 없음). 둘은 보완적이다.

---

## 5. 자기지도 사전학습 (Self-supervised pretraining)

논문의 두 번째 기여. 라벨 없이도 **피처 일부를 가리고 나머지로 복원**하는 과제(decoder 추가)로 인코더를 먼저 학습한다.

$$
\text{손실} = \sum_{b,j} \left| \frac{(\hat f_{b,j} - f_{b,j})\cdot S_{b,j}}{\sqrt{\sum_b (f_{b,j}-\bar f_j)^2 / B}} \right|^2, \qquad S: \text{가린 위치 마스크}
$$

- 정형 데이터에서 BERT 식 마스킹의 첫 성공 사례 중 하나
- 라벨은 적고 라벨 없는 행은 많은 상황에서 효과. 우리 경우엔 "월세 있는 행"이 곧 전체라 이득이 적지만, 예컨대 **전세 데이터까지 합쳐** 인코더를 사전학습하고 월세만으로 미세조정하는 시나리오는 가능하다.

---

## 6. 하이퍼파라미터 (pytorch-tabnet 기준)

| 파라미터 | 수식 속 기호 | 권장 |
|---|---|---|
| `n_d`, `n_a` | $N_d, N_a$ | 8~64, 보통 같게. 클수록 표현력↑ 과적합↑ |
| `n_steps` | $N_{\text{steps}}$ | 3~10 |
| `gamma` | $\gamma$ | 1.0~2.0. 피처 적으면 크게 |
| `lambda_sparse` | $\lambda_{\text{sparse}}$ | $10^{-4}$~$10^{-2}$ |
| `batch_size` / `virtual_batch_size` | Ghost BN | 큰 배치(1024~16384) / 작은 가상 배치(128~512) |
| `n_shared`, `n_independent` | 공유/독립 GLU 블록 수 | 2 / 2 |
| `optimizer_params.lr` | $\eta$ | $2\times10^{-2}$ 부터, 스케줄러 필수 |
| `mask_type` | sparsemax / entmax | 기본 sparsemax |

TabNet 은 **하이퍼파라미터에 민감**하고 학습률 스케줄 없이는 잘 안 된다. 논문 결과를 재현하려면 큰 배치 + 긴 학습이 필요하다는 게 후속 연구(Gorishniy 2021)의 지적이고, 그 조건이 안 되면 GBDT 에 진다.

---

## 7. 이전 모델에서 무엇이 바뀌었나

| | GBDT | Entity Emb + MLP | TabNet |
|---|---|---|---|
| 피처 선택 | 하드, 트리 구조로 | 없음(전부 사용) | **소프트·희소·샘플별** (sparsemax) |
| 순차성 | 트리를 순차로 더함 | 없음 | **단계를 순차로 더함**, prior 로 연결 |
| 학습 | 트리별 탐욕 + 뉴턴 | 역전파 | 역전파 (end-to-end) |
| 해석 | 분할/SHAP | 없음 | **마스크** |
| 사전학습 | 불가 | 가능 | **내장** (마스크 복원) |

---

## 8. 실습

`pip install pytorch-tabnet` 후 `backend/` 에서 실행.

### 8.1 기본 학습 + 마스크 보기

```python
import sys; sys.path.insert(0, "../docs/study")
from study_utils import load_rent_data, split, report, FEATURE_COLS
import numpy as np, torch
from pytorch_tabnet.tab_model import TabNetRegressor

df = load_rent_data(); X_tr, X_te, y_tr, y_te = split(df)
# TabNet 은 내부에 BN 이 있어 표준화가 필수는 아니지만, 스케일 차가 크면 초반 학습이 흔들린다 → 표준화
mu, sd = X_tr.mean(), X_tr.std() + 1e-8
Xtr = ((X_tr - mu)/sd).values.astype(np.float32); Xte = ((X_te - mu)/sd).values.astype(np.float32)
ytr = y_tr.values.astype(np.float32).reshape(-1, 1); yte = y_te.values.astype(np.float32).reshape(-1, 1)

clf = TabNetRegressor(
    n_d=16, n_a=16, n_steps=4, gamma=1.8, lambda_sparse=1e-3,   # 피처 8개뿐이라 gamma 크게
    optimizer_fn=torch.optim.Adam, optimizer_params=dict(lr=2e-2),
    scheduler_fn=torch.optim.lr_scheduler.StepLR, scheduler_params=dict(step_size=50, gamma=0.9),
    mask_type="sparsemax", seed=42, verbose=0,
)
clf.fit(Xtr, ytr, eval_set=[(Xte, yte)], eval_metric=["rmse"],
        max_epochs=300, patience=40, batch_size=1024, virtual_batch_size=128)
report("TabNet", y_te, clf.predict(Xte).ravel())

# 전체 피처 중요도 (M_agg 를 학습셋 평균)
print("\nTabNet 피처 중요도:")
for f, v in sorted(zip(FEATURE_COLS, clf.feature_importances_), key=lambda t: -t[1]):
    print(f"  {f:20s} {v:.3f}")

# 단계별 마스크: test 앞 5개 샘플
M_agg, M_steps = clf.explain(Xte[:5])
np.set_printoptions(precision=2, suppress=True)
for i, M in M_steps.items():
    print(f"\nstep {i} 마스크 (행=샘플, 열=피처):\n", M)
```

**확인할 것**
- 각 행의 마스크가 정말 희소한가(0 이 많은가)? `mask_type="softmax"` 로 바꾸면 0 이 사라지는가?
- 단계마다 다른 피처를 보는가? `gamma=1.0` 으로 낮추면 단계 간 피처가 더 겹치지 않게 되는가?
- TabNet 중요도 순위와 XGBoost 의 `feature_importances_` 순위가 비슷한가?

### 8.2 GBDT 와 정면 비교 + 데이터 양에 따른 격차

```python
# 8.1 이어서. 학습 데이터를 10%, 30%, 100% 만 써서 두 모델 격차가 어떻게 변하는지
import xgboost as xgb
rng = np.random.default_rng(0)
for frac in [0.1, 0.3, 1.0]:
    n = int(len(Xtr)*frac); idx = rng.choice(len(Xtr), n, replace=False)
    xm = xgb.XGBRegressor(n_estimators=400, max_depth=5, learning_rate=0.05, random_state=42).fit(X_tr.iloc[idx], y_tr.iloc[idx])
    tn = TabNetRegressor(n_d=16, n_a=16, n_steps=4, gamma=1.8, seed=42, verbose=0,
                         optimizer_params=dict(lr=2e-2), scheduler_fn=torch.optim.lr_scheduler.StepLR, scheduler_params=dict(step_size=50, gamma=0.9))
    tn.fit(Xtr[idx], ytr[idx], eval_set=[(Xte, yte)], eval_metric=["rmse"], max_epochs=300, patience=40, batch_size=min(1024, n), virtual_batch_size=128)
    print(f"\n학습 {n}건:")
    report("  XGBoost", y_te, xm.predict(X_te)); report("  TabNet", y_te, tn.predict(Xte).ravel())
```

**확인할 것**: 데이터가 줄수록 TabNet 이 더 크게 무너지는가? (`01` §2 편향·분산의 실증)

### 8.3 (선택) 자기지도 사전학습

```python
from pytorch_tabnet.pretraining import TabNetPretrainer
pre = TabNetPretrainer(n_d=16, n_a=16, n_steps=4, gamma=1.8, seed=42, verbose=0, optimizer_params=dict(lr=2e-2))
pre.fit(Xtr, eval_set=[Xte], max_epochs=100, patience=20, batch_size=1024, virtual_batch_size=128, pretraining_ratio=0.5)
tn = TabNetRegressor(n_d=16, n_a=16, n_steps=4, gamma=1.8, seed=42, verbose=0, optimizer_params=dict(lr=2e-2))
tn.fit(Xtr, ytr, eval_set=[(Xte, yte)], eval_metric=["rmse"], max_epochs=300, patience=40, batch_size=1024, virtual_batch_size=128, from_unsupervised=pre)
report("TabNet (사전학습 후)", y_te, tn.predict(Xte).ravel())
```

---

## 9. 자기 점검

1. sparsemax 대신 softmax 를 쓰면 TabNet 의 어떤 주장이 무너지는가?
2. $\gamma = 1$ 과 $\gamma = 2$ 에서 $P[i]$ 가 어떻게 달라지는지 피처 3개, 단계 2개 예시로 손으로 계산.
3. "TabNet 은 트리를 포함하는 함수족"이라는 말을 §1 의 스케치로 설명.
4. $d_{\text{out}} = \sum_i \text{ReLU}(d[i])$ 가 부스팅과 닮았지만 다른 점은?
5. 희소성 손실을 0 으로 두면 무슨 일이 생길 수 있나? 피처가 8개인 우리 데이터에선 그게 문제인가?
6. TabNet 마스크 중요도와 SHAP 값의 의미 차이.

---

**이 챕터 한 줄 요약 (직접 채우기):** _______________________________________________
