# 08. TabPFN — 학습을 하지 않는 모델: 사전학습된 베이지안 추론기

> 선행: `07_Transformer계열.md` Part C (intersample attention), `01` §2 (편향·분산), `04` §9 (attention)
> 논문: Müller et al., *Transformers Can Do Bayesian Inference* (PFN, ICLR 2022) → Hollmann et al., *TabPFN* (ICLR 2023) → *Nature* (2025) → TabPFN-2.5/3.x (2025~26)
> 한 줄: **"우리 데이터로 모델을 학습하지 않는다. 수백만 개의 가상 데이터셋으로 미리 학습된 Transformer 에 우리 학습 데이터를 통째로 '문맥'으로 넣으면, 한 번의 순전파로 베이지안 사후예측을 근사한다."**

---

## 1. 발상의 전환 — 무엇을 학습하는가

| | 지금까지의 모델 | TabPFN |
|---|---|---|
| 학습 대상 | 함수 $f: x \mapsto y$ | **학습 알고리즘** $\mathcal A: (D_{\text{train}}, x) \mapsto y$ |
| 학습 데이터 | 우리 데이터셋 하나 | **데이터셋 수백만 개** (합성) |
| 우리 데이터의 역할 | 파라미터를 맞추는 재료 | 추론 시 **입력(문맥)** |
| 추론 | $f(x)$ | $\mathcal A(D_{\text{train}}, x)$ — 한 번의 forward |

이것이 **메타러닝(learning to learn)** 이고, GPT 의 few-shot 과 같은 **in-context learning** 이다. GPT 에 예시 몇 개를 프롬프트로 주면 파라미터 갱신 없이 패턴을 따라 하듯, TabPFN 에 $(x_i, y_i)$ 1만 개를 주면 파라미터 갱신 없이 새 $x$ 의 $y$ 를 낸다.

---

## 2. 베이지안 관점 — 왜 "사후예측 근사"인가

### 2.1 목표량
가설(함수) $\varphi$ 에 대한 사전분포 $p(\varphi)$ 가 있을 때, 데이터 $D$ 를 본 뒤 새 점의 예측분포는

$$
p(y \mid x, D) = \int p(y \mid x, \varphi)\, p(\varphi \mid D)\, d\varphi,
\qquad p(\varphi\mid D) \propto p(D\mid\varphi)\,p(\varphi)
$$

이게 **사후예측분포(posterior predictive)** 다. 편향·분산 관점에서 이상적인 예측기이지만, 적분이 거의 항상 불가능하다.

### 2.2 PFN 의 핵심 정리
신경망 $q_\theta(y \mid x, D)$ 를 다음 손실로 학습한다:

$$
\mathcal L(\theta) = \mathbb E_{D \cup \{(x,y)\} \sim p(\mathcal D)}\Big[-\log q_\theta(y \mid x, D)\Big]
$$

- $p(\mathcal D)$: **데이터셋에 대한 사전분포**. 여기서 데이터셋을 하나 뽑아, 일부를 $D$(문맥), 하나를 $(x,y)$(맞출 점)로 쓴다.
- 이 기대 교차엔트로피를 최소화하는 $q_\theta$ 는 정확히 **$p(y\mid x, D)$ 그 자체**다 (교차엔트로피의 최솟값은 참 분포에서 달성되므로). 즉 **네트워크가 충분히 크고 데이터셋을 충분히 뽑으면, 사전분포 $p(\mathcal D)$ 아래에서의 베이지안 추론을 근사한다.**

**직관**: 수백만 개 데이터셋에서 "이런 점들이 주어졌을 때 다음 점은 보통 이렇더라"를 외운 것. 그 "보통"이 곧 사전분포 하의 사후예측이다.

### 2.3 편향·분산으로 다시 보기
`01` §2 에서 "데이터가 적으면 분산 낮은 모델이 유리"했다. TabPFN 은 **매우 강한 사전분포**를 가진 모델이다 — 사전학습으로 "정형 데이터는 대체로 이렇게 생겼다"를 이미 안다. 강한 사전 = 낮은 분산. 그래서 작은 데이터셋에서 강하다. 대신 사전분포에서 벗어난 데이터(예: 합성 prior 가 못 만드는 구조)에서는 편향이 생긴다.

---

## 3. 구조

### 3.1 토큰화 — 한 행 = 한 토큰
- 학습 샘플 $i$: $\;t_i = \text{Linear}_x(x_i) + \text{Linear}_y(y_i)$ (피처와 라벨을 각각 임베딩해 **더한다**)
- 테스트 샘플 $j$: $\;t^{\ast}_j = \text{Linear}_x(x^{\ast}_j)$ (라벨 없음)
- 위치 인코딩 **없음** → 샘플 순서에 불변(permutation invariant). 데이터셋은 집합이므로 당연히 그래야 한다.

### 3.2 Attention 마스크
```
              학습 토큰들      테스트 토큰들
 학습 토큰   [  서로 참조  ]  [   불가    ]
 테스트 토큰 [  참조 가능  ]  [   불가    ]   ← 테스트끼리는 서로 못 봄
```
- 학습 토큰은 서로 attention (데이터셋 전체를 요약)
- 테스트 토큰은 학습 토큰만 본다 → 각 테스트 예측이 독립적. `07` SAINT 의 intersample attention 을 "라벨 포함 학습셋 전체"로 확장한 것.

### 3.3 출력 헤드
- **분류**: 클래스별 softmax
- **회귀**: $y$ 를 정규화한 뒤 **구간(bin) 수천 개로 이산화**해 "어느 구간인가"를 분류 → 구간별 확률 = **예측분포 전체**. 평균·중앙값·분위수·불확실성이 공짜로 나온다 ("Riemann distribution" 헤드). XGBoost 는 점 하나를 내지만 TabPFN 은 분포를 낸다.

### 3.4 v2 이후의 개선 (Nature 2025 → 2.5/3.x)
- 피처·샘플 두 축으로 attention 하는 2D 구조(피처 순서에도 불변)
- 결측치·이상치·범주형을 prior 단계에서 흉내내 자연스럽게 처리
- 문맥 길이: v1 1천 행 → v2 1만 행 → 3.x 는 수십만~백만 행(2026 기준 공식 문서). 다만 CPU 에서는 수천 행이 현실적 상한.

---

## 4. 사전분포 $p(\mathcal D)$ — "가상 데이터셋"은 어떻게 만드나

TabPFN 의 진짜 비밀은 아키텍처가 아니라 **prior 설계**다. 실제 데이터셋은 수천 개뿐이라 메타러닝에 부족하므로, **구조적 인과 모델(SCM)** 로 무한히 생성한다.

1. 랜덤 DAG 를 하나 뽑는다 (노드 수, 연결 밀도 랜덤)
2. 각 노드 값 = 부모 노드들의 비선형 함수(작은 MLP, 다양한 활성화) + 노이즈
3. 노드 일부를 **피처 $x$** 로, 하나를 **타깃 $y$** 로 선택 (관측되지 않는 노드 = 잠재 변수)
4. 피처에 변환(로그, 양자화, 결측 삽입, 이상치), 타깃 이산화(분류) 등을 랜덤 적용
5. 이렇게 뽑은 $(x_i, y_i)$ 몇백~몇천 개가 데이터셋 하나

**왜 SCM 인가**: 실제 정형 데이터의 피처는 "공통 원인"으로 얽힌 경우가 많다(면적↔보증금↔월세). SCM 은 그 구조를 포괄하는 넓은 사전분포다. 여기에 **단순한 것을 선호하는 Occam 편향**(작은 그래프가 더 자주 뽑히도록)을 넣어 일반화를 돕는다.

> 이 부분이 곧 TabPFN 의 한계이기도 하다: prior 가 만들 수 없는 종류의 데이터(예: 강한 시계열 구조, 매우 고차원 희소 데이터)에서는 성능이 보장되지 않는다.

---

## 5. 추론 — 무엇이 공짜이고 무엇이 비싼가

| 공짜 | 비쌈 |
|---|---|
| 학습 시간 (0) | **추론 시간** — 학습셋 $n$ 개가 매번 문맥으로 들어감. attention $O((n+m)^2)$ |
| 하이퍼파라미터 튜닝 (없음) | 메모리 — $n$ 이 크면 GPU 필요 |
| 예측분포·불확실성 | 문맥 상한 (버전별) |
| 앙상블 — 피처 순서/변환을 바꿔 여러 번 돌려 평균 (`n_estimators`) | 모델 파일 크기 (수백 MB) |

**배포 관점**: XGBoost 는 학습 1회 + 추론 마이크로초. TabPFN 은 요청마다 학습셋 전체를 GPU 에 태워야 한다. 우리 서비스처럼 "매물 하나 적정가"를 실시간으로 내려면 (a) 학습셋 요약(캐시), (b) KV 캐시 재사용, (c) 아니면 TabPFN 예측을 배치로 미리 계산해 두는 설계가 필요하다. 최신 버전은 "학습셋 fit 후 문맥을 캐시" 하는 API 를 제공한다.

---

## 6. 정리 — 발전 흐름의 종착점

```
 GBDT        : 우리 데이터로 트리를 탐욕적으로 학습        (데이터셋 1개, 학습 O)
 TabNet/NODE : 우리 데이터로 소프트 트리를 역전파로 학습     (데이터셋 1개, 학습 O)
 FT-Trans.   : 우리 데이터로 피처 간 attention 을 학습      (데이터셋 1개, 학습 O)
 SAINT       : + 배치 안 샘플 간 attention                 (데이터셋 1개, 학습 O)
 TabPFN      : 수백만 데이터셋으로 "추론기"를 사전학습,     (데이터셋 ∞개, 우리 데이터로는 학습 X)
               우리 학습셋 전체 + 라벨을 문맥으로 attention
```

세 축(`00_README`)으로 보면: 범주형 → prior 에서 처리 / 분기 → attention / **학습 패러다임 → in-context**. 마지막 축의 변화가 가장 크다.

---

## 7. 한계와 비판적으로 볼 점

1. **prior 의존**: 합성 SCM 이 못 담는 구조에서는 GBDT 에 진다. 벤치마크는 "중소형 정형 데이터셋"에서의 우위이지 만능이 아니다.
2. **추론 비용과 문맥 상한**: 대용량에선 GBDT 가 여전히 실용적.
3. **해석**: 트리처럼 구조를 읽을 수 없다. SHAP 은 모델 무관(KernelSHAP)으로 가능하지만 비싸다.
4. **재현성·라이선스**: 가중치는 공개(비상업 조건이 붙는 버전 있음). 서비스 도입 전 확인.
5. **범주형·텍스트**: v2 부터 개선됐지만, 고카디널리티 범주형은 여전히 전처리(타깃 인코딩·임베딩)가 필요할 수 있다.

---

## 8. 실습

### 8.1 벤치마크 재확인 (이미 만든 스크립트)
```bash
cd backend && python3 scripts/benchmark_tabpfn_vs_xgboost.py
```
결과를 아래 표에 직접 채워 넣자.

| 모델 | MAE | RMSE | R² | 시간 |
|---|---|---|---|---|
| 기본 XGBoost | | | | |
| TabPFN | | | | |

### 8.2 학습 곡선 — 데이터가 적을수록 TabPFN 이 유리한가

```python
import sys; sys.path.insert(0, "../docs/study")
from study_utils import load_rent_data, split, report
import numpy as np, xgboost as xgb
from tabpfn import TabPFNRegressor

df = load_rent_data(); X_tr, X_te, y_tr, y_te = split(df)
rng = np.random.default_rng(0)
Xte_s = X_te.iloc[:500]; yte_s = y_te.iloc[:500]         # 추론 비용 때문에 test 500건만
for n in [100, 300, 1000, 3000]:
    idx = rng.choice(len(X_tr), n, replace=False)
    xm = xgb.XGBRegressor(n_estimators=300, max_depth=4, learning_rate=0.05, random_state=42).fit(X_tr.iloc[idx], y_tr.iloc[idx])
    tp = TabPFNRegressor(random_state=42).fit(X_tr.iloc[idx].values, y_tr.iloc[idx].values)
    print(f"\n학습 {n}건:")
    report("  XGBoost", yte_s, xm.predict(Xte_s)); report("  TabPFN", yte_s, tp.predict(Xte_s.values))
```

**확인할 것**: $n = 100$ 에서의 격차와 $n = 3000$ 에서의 격차. TabPFN 의 "강한 사전분포 = 낮은 분산"이 작은 $n$ 에서 어떻게 드러나는가.

### 8.3 예측분포 — 분위수와 커버리지

```python
import sys; sys.path.insert(0, "../docs/study")
from study_utils import load_rent_data, split
import numpy as np
from tabpfn import TabPFNRegressor

df = load_rent_data(); X_tr, X_te, y_tr, y_te = split(df)
tp = TabPFNRegressor(random_state=42).fit(X_tr.values[:2000], y_tr.values[:2000])
Xte_s, yte_s = X_te.values[:300], y_te.values[:300]
q = tp.predict(Xte_s, output_type="quantiles", quantiles=[0.1, 0.5, 0.9])   # 버전에 따라 인자명이 다를 수 있음 → help(tp.predict)
lo, med, hi = q[0], q[1], q[2]
cover = np.mean((yte_s >= lo) & (yte_s <= hi))
print(f"80% 예측구간 실제 커버리지: {cover:.2%}  (잘 보정됐다면 ≈ 80%)")
print(f"평균 구간 폭: {np.mean(hi-lo):.1f} 만원")
for i in range(5):
    print(f"  실제 {yte_s[i]:6.1f} | 예측구간 [{lo[i]:6.1f}, {hi[i]:6.1f}]  중앙값 {med[i]:6.1f}")
```

**확인할 것**: 커버리지가 80% 근처인가? 우리 서비스의 "적정가 범위" 표현에 이 구간을 쓸 수 있을지 생각해보기. (XGBoost 로 같은 걸 하려면 quantile regression 을 3개 따로 학습해야 한다.)

### 8.4 미니 PFN — in-context learning 이 "생기는" 것을 직접 보기

TabPFN 의 본질을 80줄로. prior 를 **"1차원 선형함수 $y = ax + b + \epsilon$"** 로 극단적으로 단순화해서, 작은 Transformer 가 "문맥의 점들을 보고 기울기·절편을 추론"하는 능력을 사전학습만으로 갖게 되는지 본다.

```python
import torch, torch.nn as nn, numpy as np
torch.manual_seed(0)

def sample_task(n_ctx=20, n_q=5):
    """prior: a~N(0,1), b~N(0,1), x~U(-2,2), y = ax+b+0.1ε.  데이터셋 하나를 뽑는다."""
    a, b = torch.randn(1), torch.randn(1)
    x = torch.rand(n_ctx + n_q, 1)*4 - 2
    y = a*x + b + 0.1*torch.randn_like(x)
    return x[:n_ctx], y[:n_ctx], x[n_ctx:], y[n_ctx:]

class MiniPFN(nn.Module):
    def __init__(self, d=64):
        super().__init__()
        self.ex, self.ey = nn.Linear(1, d), nn.Linear(1, d)          # x 임베딩, y 임베딩 (더한다)
        layer = nn.TransformerEncoderLayer(d, nhead=4, dim_feedforward=128, batch_first=True, norm_first=True)
        self.enc = nn.TransformerEncoder(layer, num_layers=3)
        self.out = nn.Linear(d, 1)
    def forward(self, xc, yc, xq):
        tc = self.ex(xc) + self.ey(yc)                                 # 문맥 토큰: x+y
        tq = self.ex(xq)                                               # 질의 토큰: x만
        T = torch.cat([tc, tq], dim=1)                                 # (B, n_ctx+n_q, d)
        n_c, n_q = xc.size(1), xq.size(1); N = n_c + n_q
        mask = torch.zeros(N, N, dtype=torch.bool)
        mask[:, n_c:] = True                                           # 아무도 질의 토큰을 보지 못함 (질의끼리 포함)
        mask.fill_diagonal_(False)                                     # 자기 자신은 허용
        H = self.enc(T, mask=mask)
        return self.out(H[:, n_c:])                                    # 질의 위치의 출력

net = MiniPFN(); opt = torch.optim.Adam(net.parameters(), lr=3e-4)
B = 64
for step in range(3000):                                               # "사전학습": 매 스텝 새 데이터셋 64개
    xs, ys, xq, yq = zip(*[sample_task() for _ in range(B)])
    xc, yc, xq, yq = (torch.stack(t) for t in (xs, ys, xq, yq))
    loss = nn.functional.mse_loss(net(xc, yc, xq), yq)                 # (-log q 의 가우시안 버전 = MSE)
    opt.zero_grad(); loss.backward(); opt.step()
    if step % 500 == 0: print(f"step {step}: prior 손실 {loss.item():.4f}")

# 사전학습 끝. 이제 "본 적 없는" 새 데이터셋을 문맥으로 주고 파라미터 갱신 없이 예측
net.eval()
with torch.no_grad():
    xc, yc, xq, yq = sample_task(n_ctx=20, n_q=5)
    pred = net(xc[None], yc[None], xq[None])[0]
    a_hat, b_hat = np.polyfit(xc.squeeze().numpy(), yc.squeeze().numpy(), 1)   # 비교용: 최소제곱
    print("\n새 데이터셋 (문맥 20점) → 질의 5점 예측")
    for i in range(5):
        print(f"  x={xq[i].item():+.2f}  실제 {yq[i].item():+.2f}  PFN {pred[i].item():+.2f}  최소제곱 {a_hat*xq[i].item()+b_hat:+.2f}")
```

**확인할 것**: 학습 중 한 번도 본 적 없는 $(a, b)$ 조합에 대해, PFN 이 문맥 20점만 보고 최소제곱과 비슷한 답을 내는가? 문맥을 3점으로 줄이면 어떻게 되는가(사전분포 쪽으로 끌려가는 "수축" 이 보이는가)? — 이것이 §2 의 "사후예측 근사"가 실제로 일어나는 모습이고, TabPFN 은 이 prior 를 SCM 으로, 모델을 수억 파라미터로 키운 것이다.

---

## 9. 자기 점검

1. "TabPFN 은 우리 데이터로 학습하지 않는다"가 맞다면, `fit()` 은 무엇을 하는가?
2. 기대 교차엔트로피 최소해가 사후예측분포라는 주장을 한 문단으로 증명해보기 (힌트: $\mathbb E_{p}[-\log q]$ 는 $q = p$ 에서 최소).
3. 위치 인코딩이 없어야 하는 이유. 있으면 무엇이 깨지나?
4. 테스트 토큰끼리 서로 못 보게 막는 이유는? 보게 하면 무슨 문제가 생기나?
5. SCM prior 에 "단순한 그래프 선호"를 넣는 것이 편향·분산 언어로 무엇을 하는 것인가?
6. 우리 서비스에 TabPFN 을 넣는다면 실시간 추론 비용을 어떻게 다룰지 설계안을 세 문장으로.
7. 8.4 의 미니 PFN 에서 문맥 점 수를 늘릴수록 최소제곱에 가까워지는 이유를 §2 로 설명.

---

## 10. 전체 로드맵을 마치며 — 자기 말로 정리하기

아래 세 질문에 각각 5문장 이내로 답을 써보자. 이걸 막힘없이 쓸 수 있으면 이 로드맵의 목표는 달성된 것이다.

1. 우리 프로젝트(관악구 1만 건, 피처 8개)에서 XGBoost 를 쓰는 것이 왜 합리적인가?
2. 데이터가 서울 전역 100만 건, 피처 50개(동·건물명·도로명 포함)로 커지면 어떤 모델을 검토할 것이며, 왜인가?
3. TabPFN 이 "학습 없이" 되는 원리를 부동산을 모르는 친구에게 비유로 설명한다면?

---

**이 챕터 한 줄 요약 (직접 채우기):** _______________________________________________
