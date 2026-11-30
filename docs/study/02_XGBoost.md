# 02. XGBoost — 목적함수에서 하이퍼파라미터까지

> 선행: `01_사전지식.md` (특히 §4 테일러 전개, §7 그래디언트 부스팅)
> 목표: `train_rent_model.py`의 `PARAM_DIST`에 있는 파라미터 하나하나가 **어느 수식의 어느 기호**인지 짚을 수 있게 된다.

---

## 1. 모델 정의: 트리의 합

$K$개의 트리를 더한 것이 예측이다.

$$
\hat y_i = \sum_{k=1}^{K} f_k(x_i), \qquad f_k \in \mathcal F
$$

트리 하나 $f$는 두 부분으로 쓴다.

$$
f(x) = w_{q(x)}, \qquad q: \mathbb R^d \to \{1,\dots,T\}, \quad w \in \mathbb R^T
$$

- $q$: 입력을 리프 번호로 보내는 **구조**(어느 피처를 어디서 자르나)
- $w$: 각 리프의 **출력값** (리프 가중치)
- $T$: 리프 개수

이렇게 구조와 값을 분리해 두는 것이 뒤의 유도를 깔끔하게 만든다.

---

## 2. 목적함수 = 손실 + 복잡도 벌점

$$
\text{Obj} = \sum_{i=1}^{n} \ell(y_i, \hat y_i) + \sum_{k=1}^{K} \Omega(f_k),
\qquad
\Omega(f) = \gamma T + \tfrac12 \lambda \lVert w \rVert_2^2 \;(+\; \alpha \lVert w\rVert_1)
$$

| 기호 | 뜻 | XGBoost 파라미터 |
|---|---|---|
| $\gamma$ | 리프 하나 늘릴 때 벌점 | `gamma` (= `min_split_loss`) |
| $\lambda$ | 리프 값 크기에 대한 L2 벌점 | `reg_lambda` (기본 1) |
| $\alpha$ | 리프 값에 대한 L1 벌점 | `reg_alpha` (기본 0) |

> Friedman의 GBM과의 첫 번째 차이: **복잡도 벌점이 목적함수 안에 명시적으로 들어있다.** 그래서 "어디서 자를까"를 결정할 때 벌점까지 고려한다.

---

## 3. 가법적 학습 (Additive Training)

트리 $K$개를 한 번에 최적화할 수 없으니, 한 번에 하나씩 더한다.

$$
\hat y_i^{(t)} = \hat y_i^{(t-1)} + f_t(x_i)
$$

$t$번째 단계의 목적함수는 (이전 트리들은 고정이므로 상수 취급)

$$
\text{Obj}^{(t)} = \sum_{i=1}^n \ell\big(y_i,\ \hat y_i^{(t-1)} + f_t(x_i)\big) + \Omega(f_t) + \text{const}
$$

---

## 4. 2차 테일러 전개 — 핵심 유도

$\ell(y_i, \hat y_i^{(t-1)} + f_t(x_i))$ 를 $\hat y_i^{(t-1)}$ 근처에서 2차까지 전개한다. `01` §4 그대로다.

$$
\ell\big(y_i, \hat y_i^{(t-1)} + f_t(x_i)\big) \approx \ell\big(y_i, \hat y_i^{(t-1)}\big) + g_i f_t(x_i) + \tfrac12 h_i f_t(x_i)^2
$$

$$
g_i = \frac{\partial \ell(y_i, \hat y)}{\partial \hat y}\Big|_{\hat y = \hat y_i^{(t-1)}},
\qquad
h_i = \frac{\partial^2 \ell(y_i, \hat y)}{\partial \hat y^2}\Big|_{\hat y = \hat y_i^{(t-1)}}
$$

첫 항은 $f_t$와 무관한 상수이므로 버리면

$$
\boxed{\ \text{Obj}^{(t)} \approx \sum_{i=1}^n \Big[ g_i f_t(x_i) + \tfrac12 h_i f_t(x_i)^2 \Big] + \Omega(f_t)\ }
$$

**왜 이렇게 하나.** 손실함수가 무엇이든(제곱오차, 로지스틱, 포아송, …) 그 트리 단계에서는 **$g_i, h_i$ 라는 숫자 $2n$개**만 있으면 된다. 트리 학습 코드가 손실함수와 완전히 분리된다. 이게 XGBoost가 `objective`를 갈아끼울 수 있는 이유다.

**우리 경우(제곱오차).** $\ell = \tfrac12(y-\hat y)^2$ 이므로

$$
g_i = \hat y_i^{(t-1)} - y_i \;(= -\text{잔차}), \qquad h_i = 1
$$

---

## 5. 리프별로 다시 묶기 → 리프 가중치의 닫힌 해

$f_t(x_i) = w_{q(x_i)}$ 를 대입하고, 같은 리프에 떨어지는 샘플끼리 묶는다. 리프 $j$에 속하는 샘플 집합을 $I_j = \{i \mid q(x_i) = j\}$ 라 하면

$$
\text{Obj}^{(t)} \approx \sum_{j=1}^{T} \Big[ \Big(\sum_{i\in I_j} g_i\Big) w_j + \tfrac12 \Big(\sum_{i\in I_j} h_i + \lambda\Big) w_j^2 \Big] + \gamma T
$$

$G_j = \sum_{i\in I_j} g_i,\; H_j = \sum_{i\in I_j} h_i$ 로 줄여 쓰면

$$
\text{Obj}^{(t)} \approx \sum_{j=1}^T \Big[ G_j w_j + \tfrac12 (H_j + \lambda) w_j^2 \Big] + \gamma T
$$

이제 각 리프의 $w_j$는 **서로 독립인 2차식**이다. $w_j$로 미분해서 0:

$$
G_j + (H_j + \lambda) w_j = 0 \;\Rightarrow\;
\boxed{\ w_j^* = -\frac{G_j}{H_j + \lambda}\ }
$$

대입하면 그 구조 $q$에서의 최적 목적함수 값:

$$
\boxed{\ \text{Obj}^* = -\tfrac12 \sum_{j=1}^T \frac{G_j^2}{H_j + \lambda} + \gamma T\ }
$$

**직관.**
- $w_j^* = -G_j/(H_j+\lambda)$: `01` §4의 뉴턴 스텝 $-g/h$ 에 정규화 $\lambda$가 분모에 더해진 것. $\lambda$가 크면 리프 값이 0 쪽으로 눌린다(shrink).
- 제곱오차에서는 $G_j = -\sum(\text{잔차})$, $H_j = |I_j|$ 이므로 $w_j^* = \dfrac{\sum \text{잔차}}{|I_j| + \lambda}$ — "리프 내 잔차 평균을 $\lambda$만큼 눌러놓은 값"이다.
- $\text{Obj}^*$ 는 **트리 구조의 점수**다. 작을수록 좋은 구조. 이걸로 "어디서 자를까"를 결정한다.

---

## 6. 분할 이득 (Split Gain)

리프 하나를 $L, R$ 로 나누면 목적함수가 얼마나 줄어드는가. $\text{Obj}^*$ 의 차이를 계산하면

$$
\boxed{\ \text{Gain} = \tfrac12\left[ \frac{G_L^2}{H_L+\lambda} + \frac{G_R^2}{H_R+\lambda} - \frac{(G_L+G_R)^2}{H_L+H_R+\lambda} \right] - \gamma\ }
$$

- 대괄호 안: 나눴을 때 얻는 이득 (왼쪽 점수 + 오른쪽 점수 − 안 나눴을 때 점수)
- $-\gamma$: 리프가 하나 늘어나는 벌점. **Gain < 0 이면 자르지 않는다** → 가지치기가 자동으로 일어난다.

트리 성장 알고리즘은 단순하다: 각 노드에서 모든 피처 × 모든 후보 임계값에 대해 Gain을 계산 → 최대 Gain으로 분할 → Gain ≤ 0 이거나 `max_depth` 도달이면 멈춤.

### 하이퍼파라미터가 어디에 붙는지

| 파라미터 | 수식 속 위치 | 효과 |
|---|---|---|
| `gamma` | Gain 식의 $-\gamma$ | 클수록 분할이 어려워짐 → 트리가 단순해짐 |
| `reg_lambda` | 분모의 $+\lambda$ | 클수록 리프 값이 눌리고 Gain도 작아짐 |
| `reg_alpha` | $w_j^*$ 에 soft-thresholding 적용 | 작은 리프 값을 0으로 |
| `min_child_weight` | 자식 노드의 $H$ 하한 | 제곱오차에선 $H = $ 샘플 수이므로 "리프당 최소 샘플 수" |
| `max_depth` | 트리 깊이 상한 | 편향↔분산 직접 조절 |
| `learning_rate` (`eta`) | $\hat y^{(t)} = \hat y^{(t-1)} + \eta f_t$ | shrinkage. 작을수록 트리를 많이 필요로 하지만 일반화 좋아짐 |
| `subsample` | 각 트리가 쓰는 샘플 비율 | 확률적 GBM (Friedman 1999). 분산 감소 |
| `colsample_bytree` | 각 트리가 쓰는 피처 비율 | 랜덤포레스트 아이디어 차용. 피처 간 상관 완화 |
| `n_estimators` | $K$ | 많을수록 편향↓ 분산↑ → early stopping과 같이 씀 |

`train_rent_model.py`의 `PARAM_DIST`를 이 표와 나란히 놓고 읽어보자.

---

## 7. 분할점 찾기 — 시스템 관점

### 7.1 Exact Greedy
피처마다 값을 정렬해 두고 모든 인접 값 사이를 후보로 삼는다. 정확하지만 $O(n \log n)$ 정렬 + 메모리에 다 올려야 한다.

### 7.2 Approximate — Weighted Quantile Sketch
후보 임계값을 **분위수**로 몇십 개만 뽑는다. 그런데 그냥 분위수가 아니라 **$h_i$ 로 가중한** 분위수다. 왜? §5의 목적함수를 다시 쓰면

$$
\sum_i \tfrac12 h_i \Big(f_t(x_i) - \big(-\tfrac{g_i}{h_i}\big)\Big)^2 + \text{const}
$$

즉 각 샘플이 **가중치 $h_i$ 를 가진 제곱오차** 문제다. 그래서 후보 분할점도 $h_i$ 가중 분포에서 골고루 뽑아야 공평하다. (제곱오차에선 $h_i=1$ 이라 그냥 분위수.)

### 7.3 Histogram (`tree_method="hist"`)
피처 값을 미리 256개 등 구간(bin)으로 이산화해 두고 구간 경계만 후보로 쓴다. LightGBM이 먼저 대중화했고 XGBoost도 채택. 지금은 사실상 기본값.

### 7.4 Sparsity-aware — 결측치 처리
각 노드마다 "결측이면 왼쪽/오른쪽 중 어디로 보낼지"를 **Gain이 큰 쪽으로 학습**한다. 그래서 XGBoost는 NaN을 그대로 넣어도 된다. (우리 스크립트는 `dropna`를 하고 있는데, 이 기능을 쓰면 `floor`/`subway_distance_m` 결측 행을 버리지 않아도 된다 — 실습 9.4.)

### 7.5 병렬화
부스팅은 트리 간에는 순차적이라 병렬화가 안 된다. XGBoost는 **한 트리 안에서 피처별 분할점 탐색**을 병렬로 돌린다 (`n_jobs`). 데이터를 피처별 정렬 블록(CSC)으로 미리 저장해 두는 것이 논문의 "column block" 이다.

---

## 8. SHAP — 예측을 피처별 기여로 분해

우리 서비스의 "왜 이 가격이 적정한가" 설명이 여기서 나온다.

### 8.1 Shapley 값 (게임이론)
피처 집합 $N$, 피처 $j$의 기여:

$$
\phi_j = \sum_{S \subseteq N\setminus\{j\}} \frac{|S|!\,(|N|-|S|-1)!}{|N|!}\Big[ v(S\cup\{j\}) - v(S) \Big]
$$

"$j$ 를 뺐을 때와 넣었을 때 예측 차이"를 **가능한 모든 피처 부분집합 순서**에 대해 평균낸 것. 성질: $\sum_j \phi_j = f(x) - \mathbb E[f(x)]$ (**가법성** — 기여도를 다 더하면 예측값과 평균의 차이가 된다).

### 8.2 TreeSHAP
일반 Shapley는 $2^d$ 부분집합이라 불가능하지만, 트리 구조에서는 다항 시간에 정확히 계산하는 알고리즘이 있다(Lundberg 2018). `shap.TreeExplainer(model)`이 그것. 우리 `rent_model.pkl`에 같이 저장된 `explainer`가 이 객체다.

### 8.3 읽는 법
- `shap_values[i, j]` > 0: $j$번 피처가 $i$번 매물의 예측 월세를 **올리는** 방향으로 기여
- `summary_plot`: 피처별 기여 분포. 색은 피처 값 크기.
- 우리 리포트 문장 "역까지 거리가 가까워 시세보다 높게 형성"은 `subway_distance_m`의 SHAP 값이 양수라는 뜻.

---

## 9. 실습 — 관악구 데이터

`backend/`에서 실행.

### 9.1 리프 가중치 공식 눈으로 확인

깊이 1, 트리 1개, 학습률 1, $\lambda = 1$, 초기값 0으로 학습하면 리프 값이 $-G/(H+\lambda)$ 여야 한다.

```python
import sys; sys.path.insert(0, "../docs/study")
from study_utils import load_rent_data, split
import xgboost as xgb, numpy as np, json

df = load_rent_data()
X_tr, X_te, y_tr, y_te = split(df)

m = xgb.XGBRegressor(n_estimators=1, max_depth=1, learning_rate=1.0,
                     reg_lambda=1.0, gamma=0, base_score=0.0, tree_method="exact")
m.fit(X_tr, y_tr)

# 트리 덤프에서 분할 피처/임계값/리프값 읽기
tree = json.loads(m.get_booster().get_dump(dump_format="json")[0])
feat, thr = tree["split"], tree["split_condition"]
leaf_vals = {c["nodeid"]: c["leaf"] for c in tree["children"]}
print("분할:", feat, "<", thr, "| 리프값:", leaf_vals)

# 손으로 계산: base_score=0 이므로 g_i = 0 - y_i = -y_i, h_i = 1
g = -y_tr.values; h = np.ones(len(y_tr))
left = X_tr[feat].values < thr
for name, mask in [("left", left), ("right", ~left)]:
    G, H = g[mask].sum(), h[mask].sum()
    print(f"{name}: -G/(H+λ) = {-G/(H+1.0):.4f}   (샘플 {mask.sum()}개, 잔차평균 {y_tr.values[mask].mean():.4f})")
```

**확인할 것**: 손으로 계산한 값이 덤프의 리프값과 일치하는가? 잔차 평균과 살짝 다른 이유는? ($\lambda = 1$ 때문. `reg_lambda=0`으로 바꿔서 다시 돌려보기.)

### 9.2 Gain 공식으로 "첫 분할이 왜 그 피처인지" 재현

```python
# 9.1 이어서. 모든 피처·임계값에 대해 Gain을 직접 계산해 최대값이 XGBoost 선택과 같은지 본다.
lam, gamma = 1.0, 0.0
def gain(mask):
    GL, HL = g[mask].sum(), h[mask].sum()
    GR, HR = g[~mask].sum(), h[~mask].sum()
    return 0.5 * (GL**2/(HL+lam) + GR**2/(HR+lam) - (GL+GR)**2/(HL+HR+lam)) - gamma

best = (-1, None, None)
for col in X_tr.columns:
    vals = np.unique(X_tr[col].values)
    for t in (vals[:-1] + vals[1:]) / 2:          # 인접값 중점 = exact greedy 후보
        gval = gain(X_tr[col].values < t)
        if gval > best[0]:
            best = (gval, col, t)
print("내 계산 최적 분할:", best[1], "<", best[2], "gain=", round(best[0], 1))
print("XGBoost 선택     :", feat, "<", thr)
```

(피처 값이 많으면 몇 초 걸린다. 위도/경도는 후보가 수천 개라 그렇다.)

### 9.3 정규화 파라미터 민감도

```python
import sys; sys.path.insert(0, "../docs/study")
from study_utils import load_rent_data, split, report
import xgboost as xgb

df = load_rent_data(); X_tr, X_te, y_tr, y_te = split(df)
base = dict(n_estimators=300, max_depth=4, learning_rate=0.05, random_state=42, n_jobs=-1)

for lam in [0, 1, 10, 100]:
    m = xgb.XGBRegressor(reg_lambda=lam, **base).fit(X_tr, y_tr)
    report(f"reg_lambda={lam}", y_te, m.predict(X_te))
print()
for gmm in [0, 1, 10, 100]:
    m = xgb.XGBRegressor(gamma=gmm, **base).fit(X_tr, y_tr)
    report(f"gamma={gmm}", y_te, m.predict(X_te))
print()
for mcw in [1, 10, 50, 200]:
    m = xgb.XGBRegressor(min_child_weight=mcw, **base).fit(X_tr, y_tr)
    report(f"min_child_weight={mcw}", y_te, m.predict(X_te))
```

**확인할 것**: 각 파라미터를 키웠을 때 test RMSE가 U자를 그리는가? `min_child_weight=200`이면 왜 급격히 나빠지는가 (리프당 200건 이상 강제 → 트리가 거의 못 자람 → 편향 폭발).

### 9.4 결측치를 버리지 않고 학습 (sparsity-aware)

```python
import sys; sys.path.insert(0, "../docs/study")
import study_utils as su, xgboost as xgb, pandas as pd
from sklearn.model_selection import train_test_split

# dropna 전 원본 (결측 포함) 불러오기
with su._conn() as conn:
    raw = pd.read_sql(f"SELECT {', '.join(su.NUMERIC_FEATURE_COLS)}, {su.CATEGORICAL_COL}, {su.TARGET_COL} FROM monthly_rent_model_dataset", conn)
raw = raw.dropna(subset=[su.TARGET_COL])
raw["house_type_encoded"] = (raw[su.CATEGORICAL_COL] == "다세대").astype(int)
print("결측 개수:\n", raw[su.NUMERIC_FEATURE_COLS].isna().sum())

X = raw[su.FEATURE_COLS]; y = raw[su.TARGET_COL]
X_tr, X_te, y_tr, y_te = train_test_split(X, y, test_size=0.2, random_state=42)
m = xgb.XGBRegressor(n_estimators=300, max_depth=4, learning_rate=0.05, random_state=42).fit(X_tr, y_tr)
su.report("결측 포함 학습 (NaN 그대로)", y_te, m.predict(X_te))
print(f"학습 데이터 {len(X_tr)}건 (dropna 버전보다 몇 건 더 쓰는지 비교)")
```

### 9.5 Early stopping — 트리 개수는 몇 개가 적당한가

```python
import sys; sys.path.insert(0, "../docs/study")
from study_utils import load_rent_data, split
import xgboost as xgb, matplotlib; matplotlib.use("Agg"); import matplotlib.pyplot as plt

df = load_rent_data(); X_tr, X_te, y_tr, y_te = split(df)
m = xgb.XGBRegressor(n_estimators=2000, max_depth=4, learning_rate=0.03, random_state=42,
                     early_stopping_rounds=50, eval_metric="rmse")
m.fit(X_tr, y_tr, eval_set=[(X_tr, y_tr), (X_te, y_te)], verbose=False)
ev = m.evals_result()
plt.plot(ev["validation_0"]["rmse"], label="train"); plt.plot(ev["validation_1"]["rmse"], label="test")
plt.axvline(m.best_iteration, ls="--", c="gray", label=f"best={m.best_iteration}")
plt.xlabel("trees"); plt.ylabel("RMSE"); plt.legend(); plt.savefig("../docs/study/xgb_early_stopping.png")
print("best_iteration:", m.best_iteration)
```

**확인할 것**: train 곡선은 계속 내려가고 test 곡선은 어느 지점에서 평평해지거나 올라간다. `train_rent_model.py`의 `n_estimators` 후보(100~1000)가 이 그림과 맞는가?

### 9.6 SHAP으로 매물 하나 설명하기

```python
import sys; sys.path.insert(0, "../docs/study")
from study_utils import load_rent_data, split, FEATURE_COLS
import xgboost as xgb, shap, numpy as np

df = load_rent_data(); X_tr, X_te, y_tr, y_te = split(df)
m = xgb.XGBRegressor(n_estimators=300, max_depth=4, learning_rate=0.05, random_state=42).fit(X_tr, y_tr)
ex = shap.TreeExplainer(m)
sv = ex.shap_values(X_te.iloc[:1])
print("평균 예측(base):", round(float(ex.expected_value), 2))
print("이 매물 예측  :", round(float(m.predict(X_te.iloc[:1])[0]), 2))
for f, v, x in sorted(zip(FEATURE_COLS, sv[0], X_te.iloc[0]), key=lambda t: -abs(t[1])):
    print(f"  {f:20s} 값={x:>10.2f}  기여={v:+7.2f}")
print("기여 합 + base =", round(float(ex.expected_value + sv[0].sum()), 2), "(예측값과 같아야 함)")
```

---

## 10. 자기 점검

1. $g_i, h_i$ 만 있으면 손실함수 종류와 무관하게 트리를 학습할 수 있는 이유는?
2. $\lambda$ 를 키우면 리프 값과 Gain 이 각각 어떻게 변하나? 수식으로.
3. `min_child_weight` 가 제곱오차에서는 "샘플 수"이고 로지스틱 손실에서는 아닌 이유는? ($h_i = p_i(1-p_i)$)
4. Gain 식의 $-\gamma$ 가 "사후 가지치기"와 같은 역할을 한다는 말의 뜻은?
5. 부스팅에서 병렬화가 가능한 부분과 불가능한 부분을 구분해서 설명.
6. SHAP 값의 합이 "예측 − 평균"이 되는 성질이 우리 리포트 문장 생성에 왜 유용한가?

---

**이 챕터 한 줄 요약 (직접 채우기):** _______________________________________________
