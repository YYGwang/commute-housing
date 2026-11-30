# 03. LightGBM과 CatBoost — XGBoost의 두 가지 후속 진화

> 선행: `02_XGBoost.md`
> 두 모델 모두 XGBoost의 목적함수(2차 테일러 + 정규화)는 **그대로** 쓴다. 바뀐 것은
> "분할점을 얼마나 빨리 찾나"(LightGBM)와 "범주형 변수와 편향(bias)을 어떻게 다루나"(CatBoost)다.

---

## Part A. LightGBM (Microsoft, 2017)

논문 제목이 *A Highly Efficient Gradient Boosting Decision Tree* 다. 목표는 정확도가 아니라 **속도와 메모리**. 다섯 가지 장치가 있다.

### A.1 히스토그램 기반 분할 (Histogram-based)

`02` §7.3 에서 본 것. 연속값 피처를 학습 전에 $B$개(기본 255) 구간으로 이산화한다.

- Exact greedy: 노드마다 피처별 $O(n)$ 후보 → 총 $O(n \cdot d)$
- Histogram: 노드마다 피처별 $O(B)$ 후보. 히스토그램 만드는 데 $O(n\cdot d)$ 는 여전히 들지만, 이건 정렬이 아니라 카운팅이라 훨씬 싸다.

**히스토그램 뺄셈 트릭.** 부모 노드의 히스토그램을 알고 형제 노드 하나를 계산하면, 나머지 하나는 뺄셈으로 얻는다.

$$
\text{Hist}(\text{right}) = \text{Hist}(\text{parent}) - \text{Hist}(\text{left})
$$

샘플 수가 적은 쪽만 계산하면 되니 노드당 비용이 절반 이하로 떨어진다.

### A.2 Leaf-wise 성장 (Best-first)

XGBoost(기본)는 **level-wise**: 같은 깊이의 모든 노드를 한꺼번에 나눈다. LightGBM은 **leaf-wise**: 현재 존재하는 모든 리프 중 **Gain이 가장 큰 리프 하나만** 골라 나눈다.

```
level-wise (XGBoost)          leaf-wise (LightGBM)
      ●                             ●
    /   \                         /   \
   ●     ●                       ●     ●
  / \   / \                     / \
 ●   ● ●   ●                   ●   ●
                                  / \
                                 ●   ●
```

- 같은 리프 수라면 leaf-wise 쪽 손실이 더 작다 (항상 최대 Gain을 취하니까).
- 대신 트리가 **비대칭으로 깊어져** 과적합하기 쉽다 → `num_leaves`(리프 수 상한), `min_data_in_leaf`, `max_depth` 로 눌러야 한다.
- 경험칙: `num_leaves` ≤ $2^{\text{max\_depth}}$, 그리고 XGBoost `max_depth=6` 감각으로 옮기면 `num_leaves` 는 31~63 정도.

### A.3 GOSS (Gradient-based One-Side Sampling)

부스팅에서 그래디언트 $|g_i|$ 가 작은 샘플은 "이미 잘 맞추는" 샘플이다. 그런 샘플은 일부만 써도 된다는 발상.

1. $|g_i|$ 기준 상위 $a \times 100\%$ 는 **전부** 유지
2. 나머지에서 $b \times 100\%$ 를 **무작위 추출**
3. 추출된 나머지 샘플의 그래디언트에 $\dfrac{1-a}{b}$ 를 곱해 규모를 보정

3번이 핵심이다. 그냥 버리면 데이터 분포가 "어려운 샘플" 쪽으로 쏠린다. 가중치를 곱해 **기대값을 원래와 같게** 맞춘다 (불편 추정). Gain 식에 넣으면

$$
\tilde V_j(t) = \frac{1}{n}\left( \frac{\big(\sum_{i\in A_L} g_i + \frac{1-a}{b}\sum_{i\in B_L} g_i\big)^2}{n_L} + \frac{\big(\sum_{i\in A_R} g_i + \frac{1-a}{b}\sum_{i\in B_R} g_i\big)^2}{n_R} \right)
$$

($A$: 상위 집합, $B$: 샘플링된 나머지.) 논문은 이 추정의 오차가 $O(1/\sqrt n)$ 로 줄어듦을 보인다.

### A.4 EFB (Exclusive Feature Bundling)

원-핫 인코딩된 피처처럼 **동시에 0이 아닌 경우가 거의 없는** 피처들은 하나로 합쳐도 정보 손실이 없다. 예: `is_다세대`, `is_연립` 은 둘 다 1일 수 없으므로 한 컬럼 `{0: 없음, 1: 다세대, 2: 연립}` 으로 묶는다.

- 그래프 색칠 문제로 환원해 근사 해결(충돌 허용치 이하로 묶기). 피처 수 $d$ 를 유효 피처 수로 줄여 히스토그램 비용 $O(n\cdot d)$ 를 낮춘다.
- 우리 데이터는 피처 8개, 희소하지 않아서 효과 없음. 수천 개 원-핫 컬럼이 있는 데이터에서 빛난다.

### A.5 범주형 네이티브 처리

범주형 피처를 원-핫 없이 직접 분할한다. $k$개 범주를 두 그룹으로 나누는 경우의 수는 $2^{k-1}-1$ 이라 다 볼 수 없으니, **각 범주의 $G/H$ 값으로 정렬**한 뒤 정렬 순서상 한 지점에서 자른다(Fisher 1958). 이렇게 하면 $O(k \log k)$ 로 최적 분할을 찾는다.

---

## Part B. CatBoost (Yandex, 2018)

논문 제목 *CatBoost: unbiased boosting with categorical features*. 두 개의 "편향"을 잡는 것이 핵심이다.

### B.1 문제 1: 범주형 → 타깃 통계(Target Statistics)의 누수

범주 $c$ 를 "그 범주의 타깃 평균"으로 바꾸는 것이 **타깃 인코딩**이다.

$$
\text{TS}(c) = \frac{\sum_{i: x_i = c} y_i}{\#\{i: x_i = c\}}
$$

문제: 샘플 $i$ 의 인코딩 값에 **$y_i$ 자신**이 들어간다. 범주에 샘플이 1개뿐이면 인코딩 값 = $y_i$ 그 자체 → 완벽한 누수. 이걸 **prediction shift** 라 부른다: 학습 시 피처 분포와 추론 시 피처 분포가 달라진다.

### B.2 해법 1: Ordered Target Statistics

샘플을 무작위 순열 $\sigma$ 로 줄 세운 뒤, 샘플 $i$ 의 인코딩에는 **자기보다 앞선 샘플들만** 쓴다.

$$
\text{TS}_i = \frac{\sum_{j:\ \sigma(j) < \sigma(i),\ x_j = x_i} y_j \;+\; a\cdot p}{\#\{j:\ \sigma(j)<\sigma(i),\ x_j=x_i\} \;+\; a}
$$

- $p$: 사전 확률(전체 타깃 평균), $a > 0$: 스무딩. 앞선 샘플이 없으면 $p$ 로 시작한다.
- "온라인 학습에서 시간 순서대로 도착하는 데이터"를 흉내낸 것. 순열을 여러 개 써서 분산을 줄인다.
- 추론 시에는 학습 데이터 전체로 계산한 TS를 쓴다.

### B.3 문제 2: 부스팅 자체의 그래디언트 편향

`02` 에서 $g_i = \partial\ell/\partial\hat y$ 를 $\hat y^{(t-1)}(x_i)$ 에서 계산했다. 그런데 $\hat y^{(t-1)}$ 는 **$x_i$ 를 포함한 데이터로 학습된 모델**이다. 그래서 $g_i$ 의 분포가 "새 데이터의 그래디언트 분포"와 다르다 — 이것도 prediction shift 다. 얕게 쌓을 때는 작지만 트리가 많아지면 누적된다.

### B.4 해법 2: Ordered Boosting

같은 순열 아이디어. 샘플 $i$ 의 잔차를 계산할 때 쓰는 모델 $M_i$ 는 **$\sigma$ 상 $i$ 보다 앞선 샘플들로만** 학습된 모델이어야 한다.

- 순진하게 하면 샘플마다 모델을 따로 두어야 해서 $O(n)$ 개 모델 → 실제 구현은 $\log n$ 개의 "접두사 모델"을 유지하고, 순열도 여러 개를 돌린다.
- 결과적으로 그래디언트가 **불편(unbiased)** 추정이 된다. 작은 데이터셋에서 특히 효과가 크다(논문 실험).

### B.5 대칭 트리 (Oblivious / Symmetric Trees)

CatBoost 트리는 **같은 깊이의 모든 노드가 같은 (피처, 임계값)** 으로 나뉜다.

```
          area < 30 ?
         /          \
   dist < 500 ?   dist < 500 ?      ← 같은 조건
   /     \        /      \
  ●      ●       ●       ●          ← 리프 2^depth 개
```

- 리프 인덱스가 "각 깊이의 조건 결과 비트열"이라 **추론이 매우 빠르다** (비트 연산).
- 표현력은 낮지만 그것이 정규화 역할을 해 과적합에 강하다.
- 깊이 6이면 리프 64개, 조건은 6개뿐.

### B.6 기타
- 범주형 피처 **조합**(두 개 이상 범주를 붙여 새 범주로)을 탐욕적으로 자동 생성
- 기본 하이퍼파라미터가 잘 잡혀 있어 튜닝 없이도 준수 — "튜닝 없이 쓰기 좋은 GBDT"로 유명

---

## Part C. 세 모델 비교

| | XGBoost | LightGBM | CatBoost |
|---|---|---|---|
| 트리 성장 | level-wise (hist도 가능) | **leaf-wise** | **대칭(oblivious)** |
| 분할 탐색 | exact / 근사 / hist | hist + GOSS + EFB | hist |
| 범주형 | 원-핫 필요(최근 버전은 네이티브 실험적) | 네이티브(G/H 정렬) | **Ordered TS + 조합** |
| 편향 보정 | 없음 | 없음 | **Ordered Boosting** |
| 속도(대용량) | 중 | **최고** | 중(학습) / **최고**(추론) |
| 튜닝 민감도 | 중 | 높음(`num_leaves`) | **낮음** |
| 작은 데이터 | 좋음 | 과적합 주의 | **가장 안정적** |

**우리 프로젝트 관점**: 1만 건, 피처 8개, 범주형 1개(이진). 세 모델 차이가 크게 날 조건이 아니다. 실습으로 확인하자. 만약 `dong`(동 이름, 수십 개 범주) 같은 고카디널리티 범주형을 피처로 추가한다면 CatBoost의 Ordered TS가 유리해질 수 있다 — `03` 실습 9.3.

---

## 9. 실습

`backend/` 에서 실행. `pip install lightgbm catboost` 필요.

### 9.1 세 모델 기본값 벤치마크 (같은 분할)

```python
import sys; sys.path.insert(0, "../docs/study")
from study_utils import load_rent_data, split, report
import time, xgboost as xgb, lightgbm as lgb, catboost as cb

df = load_rent_data(); X_tr, X_te, y_tr, y_te = split(df)

models = {
    "XGBoost (hist)": xgb.XGBRegressor(n_estimators=500, learning_rate=0.05, max_depth=6, tree_method="hist", random_state=42, n_jobs=-1),
    "LightGBM":       lgb.LGBMRegressor(n_estimators=500, learning_rate=0.05, num_leaves=63, random_state=42, n_jobs=-1, verbose=-1),
    "CatBoost":       cb.CatBoostRegressor(iterations=500, learning_rate=0.05, depth=6, random_seed=42, verbose=0),
}
for name, m in models.items():
    t0 = time.time(); m.fit(X_tr, y_tr); fit_s = time.time() - t0
    t0 = time.time(); p = m.predict(X_te); pred_s = time.time() - t0
    r = report(name, y_te, p); print(f"{'':32s} fit {fit_s:.2f}s / predict {pred_s*1000:.1f}ms")
```

**확인할 것**: 정확도 차이보다 학습/추론 시간 차이를 보자. CatBoost 추론이 왜 빠른가(대칭 트리).

### 9.2 leaf-wise 의 과적합 — `num_leaves` 민감도

```python
import sys; sys.path.insert(0, "../docs/study")
from study_utils import load_rent_data, split, report
import lightgbm as lgb

df = load_rent_data(); X_tr, X_te, y_tr, y_te = split(df)
for nl in [7, 15, 31, 63, 127, 255, 511]:
    m = lgb.LGBMRegressor(n_estimators=300, learning_rate=0.05, num_leaves=nl, min_child_samples=20,
                          random_state=42, verbose=-1).fit(X_tr, y_tr)
    tr = m.predict(X_tr); te = m.predict(X_te)
    from sklearn.metrics import mean_squared_error; import numpy as np
    print(f"num_leaves={nl:4d}  train RMSE={np.sqrt(mean_squared_error(y_tr,tr)):6.2f}  test RMSE={np.sqrt(mean_squared_error(y_te,te)):6.2f}")
```

### 9.3 Ordered TS 를 손으로 — 누수 눈으로 보기

동 이름처럼 카디널리티 있는 범주형이 우리 학습 테이블에는 없으므로, `lat`/`lng`를 격자로 잘라 가짜 "동네 ID"를 만든 뒤 순진한 TS 와 Ordered TS 를 비교한다.

```python
import sys; sys.path.insert(0, "../docs/study")
from study_utils import load_rent_data, split, report, FEATURE_COLS
import numpy as np, pandas as pd, xgboost as xgb

df = load_rent_data()
df["zone"] = (pd.cut(df.lat, 12, labels=False) * 12 + pd.cut(df.lng, 12, labels=False)).astype(int)  # 144개 격자
print("격자 개수:", df.zone.nunique(), "| 격자당 평균 샘플:", round(len(df)/df.zone.nunique(), 1))

X_tr, X_te, y_tr, y_te = split(df)
ztr, zte = df.loc[X_tr.index, "zone"], df.loc[X_te.index, "zone"]

# (a) 순진한 TS: 학습 데이터 전체로 격자별 평균 (자기 자신 포함 → 누수)
naive = y_tr.groupby(ztr).mean()
X_tr_a = X_tr.assign(zone_ts=ztr.map(naive).values)
X_te_a = X_te.assign(zone_ts=zte.map(naive).fillna(y_tr.mean()).values)

# (b) Ordered TS: 무작위 순열에서 자기보다 앞선 샘플만 사용, 스무딩 a=10, prior p=전체평균
rng = np.random.default_rng(0); perm = rng.permutation(len(X_tr))
p, a = y_tr.mean(), 10.0
sum_, cnt = {}, {}
ord_ts = np.empty(len(X_tr))
for pos in perm:
    z = ztr.iloc[pos]
    ord_ts[pos] = (sum_.get(z, 0.0) + a * p) / (cnt.get(z, 0) + a)
    sum_[z] = sum_.get(z, 0.0) + y_tr.iloc[pos]; cnt[z] = cnt.get(z, 0) + 1
full_ts = {z: (sum_[z] + a*p) / (cnt[z] + a) for z in sum_}          # 추론용: 학습셋 전체
X_tr_b = X_tr.assign(zone_ts=ord_ts)
X_te_b = X_te.assign(zone_ts=zte.map(full_ts).fillna(p).values)

params = dict(n_estimators=400, learning_rate=0.05, max_depth=5, random_state=42, n_jobs=-1)
report("zone 없이 (기준)", y_te, xgb.XGBRegressor(**params).fit(X_tr, y_tr).predict(X_te))
report("(a) 순진한 TS",   y_te, xgb.XGBRegressor(**params).fit(X_tr_a, y_tr).predict(X_te_a))
report("(b) Ordered TS",  y_te, xgb.XGBRegressor(**params).fit(X_tr_b, y_tr).predict(X_te_b))
```

**확인할 것**: (a)는 train 에서 매우 좋고 test 에서 기대만큼 안 나오거나 오히려 나빠지는가? 격자를 더 잘게(30×30) 잘라 격자당 샘플 수를 줄이면 누수 효과가 커지는지 실험해보기.

### 9.4 CatBoost 에 범주형을 그대로 넘기기

```python
import sys; sys.path.insert(0, "../docs/study")
from study_utils import load_rent_data, split, report
import catboost as cb, pandas as pd

df = load_rent_data()
df["zone"] = (pd.cut(df.lat, 12, labels=False) * 12 + pd.cut(df.lng, 12, labels=False)).astype(str)
X_tr, X_te, y_tr, y_te = split(df)
X_tr = X_tr.assign(zone=df.loc[X_tr.index, "zone"], house_type=df.loc[X_tr.index, "house_type"])
X_te = X_te.assign(zone=df.loc[X_te.index, "zone"], house_type=df.loc[X_te.index, "house_type"])
cat_cols = ["zone", "house_type"]

m = cb.CatBoostRegressor(iterations=600, learning_rate=0.05, depth=6, random_seed=42, verbose=0,
                         cat_features=cat_cols)
m.fit(X_tr.drop(columns=["house_type_encoded"]), y_tr)
report("CatBoost + 네이티브 범주형", y_te, m.predict(X_te.drop(columns=["house_type_encoded"])))
```

---

## 10. 자기 점검

1. 히스토그램 뺄셈 트릭이 성립하는 이유를 $G, H$ 정의로 설명.
2. leaf-wise 가 level-wise 보다 같은 리프 수에서 손실이 작은 이유, 그리고 그럼에도 과적합에 취약한 이유.
3. GOSS 에서 $\frac{1-a}{b}$ 를 곱하지 않으면 어떤 편향이 생기는가?
4. Ordered TS 에서 순열의 **첫 번째** 샘플의 인코딩 값은 무엇인가?
5. "Ordered Boosting 은 작은 데이터셋에서 효과가 크다"는 주장이 왜 타당한가? (편향의 크기가 $n$ 과 어떤 관계?)
6. 대칭 트리가 일반 트리보다 표현력이 낮은데도 성능이 비슷하게 나오는 이유를 편향·분산으로 설명.

---

**이 챕터 한 줄 요약 (직접 채우기):** _______________________________________________
