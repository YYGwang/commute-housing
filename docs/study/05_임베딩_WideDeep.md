# 05. Entity Embedding 과 Wide & Deep — 신경망이 정형 데이터에 처음 발을 들이다

> 선행: `04_신경망기초.md` §7 (임베딩)
> 이 두 논문(2016)은 "정형 데이터 = 트리" 공식에 균열을 낸 출발점이다. 둘 다 구조가 단순하니
> 한 챕터에 묶는다. 핵심 질문은 하나: **범주형 변수를 신경망이 어떻게 먹게 할 것인가.**

---

## Part A. Entity Embeddings of Categorical Variables (Guo & Berkhahn, 2016)

### A.1 배경
Kaggle *Rossmann Store Sales* 3위 솔루션. 매장 ID(1,115개), 요일, 월, 주(state) 같은 범주형이 대부분인 데이터였다. 원-핫으로 넣으면 입력이 수천 차원이고, 매장 간 "비슷함"을 표현할 방법이 없다.

### A.2 구조
범주형 피처마다 임베딩 층을 하나씩 두고, 연속형 피처와 **이어붙여(concat)** MLP 에 넣는다.

```
store_id ──▶ Embedding(1115 → 10) ─┐
day_of_week ▶ Embedding(7 → 6) ────┤
month ─────▶ Embedding(12 → 6) ────┼─ concat ─▶ Dense(1000) ─▶ Dense(500) ─▶ y
promo, dist ▶ (연속값 그대로) ──────┘
```

$$
h_0 = \big[\,E^{(1)}_{c_1}\ ;\ E^{(2)}_{c_2}\ ;\ \cdots\ ;\ x_{\text{num}}\,\big],\qquad \hat y = \text{MLP}(h_0)
$$

임베딩 차원 $m_k$ 는 경험칙으로 $\min(50, \lceil K_k/2\rceil)$ 또는 $\lceil K_k^{0.25}\cdot 1.6\rceil$ 정도.

### A.3 왜 되는가
- 임베딩 행렬 $E^{(k)}$ 는 **타깃을 잘 맞추는 방향으로** 학습된다. 매출이 비슷한 매장은 임베딩 공간에서 가까워진다.
- 논문의 유명한 그림: 독일 주(state) 임베딩을 2D 로 찍었더니 **실제 지도 상 인접 관계**가 나타났다. 모델이 지리 정보를 준 적이 없는데도.
- 학습된 임베딩을 **다른 모델(랜덤포레스트, GBDT)의 입력**으로 넣어도 성능이 오른다 — 임베딩이 "범주형의 좋은 연속 표현"이라는 증거.

### A.4 트리와 비교했을 때 바뀐 것
| | 트리(원-핫/네이티브) | Entity Embedding |
|---|---|---|
| 범주 간 관계 | 없음(각 범주가 독립 분기) | 거리로 표현, 데이터에서 학습 |
| 고카디널리티 | 약함 | 강함 |
| 데이터 요구량 | 적음 | 범주당 충분한 샘플 필요 |
| 희귀 범주 | 그냥 분기 안 함 | 임베딩이 노이즈 → 과적합 위험 |

우리 프로젝트에 `dong`(동), 나아가 `건물명`이나 `도로명` 같은 범주형을 넣게 되면 정확히 이 논의가 적용된다.

---

## Part B. Wide & Deep Learning (Google, 2016)

### B.1 배경
Google Play 앱 추천. "사용자가 A앱을 설치했으면 B앱도 설치" 같은 **정확한 규칙(암기, memorization)** 과 "본 적 없는 조합에도 일반화(generalization)"가 둘 다 필요했다.

- 선형 모델 + 교차 피처: 암기는 잘하지만 본 적 없는 조합은 0
- 임베딩 + DNN: 일반화는 잘하지만 희귀한 정확 규칙을 뭉갠다(over-generalize)

### B.2 구조
둘을 **한 출력에서 더한다**.

$$
\hat y = \sigma\Big( \underbrace{w_{\text{wide}}^\top [x;\ \phi(x)]}_{\text{Wide}} + \underbrace{w_{\text{deep}}^\top a^{(L)}}_{\text{Deep}} + b \Big)
$$

- **Wide**: 원-핫 입력 $x$ 와 교차 피처 $\phi(x)$ (예: `AND(house_type=다세대, zone=17)`) 에 대한 **선형 모델**
- **Deep**: 임베딩 → MLP → 마지막 은닉층 $a^{(L)}$
- 두 로짓을 더한 뒤 한 번에 학습(joint training). 앙상블(따로 학습 후 평균)과 다르다 — Wide 는 Deep 이 못 잡는 것만 보완하면 되므로 교차 피처를 몇 개만 넣어도 된다.

### B.3 교차 피처 $\phi(x)$
$$
\phi_k(x) = \prod_{i} x_i^{c_{ki}},\qquad c_{ki} \in \{0,1\}
$$
이진 피처들의 AND. "다세대 이면서 17번 격자"가 하나의 새 이진 피처가 된다. 트리가 두 번의 분기로 자동 발견하는 상호작용을 **사람이 지정**해 주는 것.

### B.4 이후로 이어지는 흐름
- **DeepFM(2017)**: Wide 를 사람이 정하는 교차 피처 대신 **Factorization Machine**(임베딩 내적으로 모든 2차 상호작용 자동)으로 교체
- **DCN(2017)**: 교차를 층으로 쌓아 고차 상호작용을 명시적으로
- 이 계열은 추천/광고 CTR 예측에서 표준이 됐고, "정형 데이터에서 신경망도 된다"는 인식을 만들었다. 다만 그 무대는 **수억 건** 데이터였다는 점을 기억하자.

---

## 9. 실습

`backend/` 에서 실행. 우리 학습 테이블엔 카디널리티 있는 범주형이 없으므로 `03` 처럼 위도·경도 격자로 `zone` 을 만들어 쓴다.

### 9.1 Entity Embedding 으로 zone 학습하고 2D 로 찍어보기

```python
import sys; sys.path.insert(0, "../docs/study")
from study_utils import load_rent_data, split, report, NUMERIC_FEATURE_COLS
import numpy as np, pandas as pd, torch, torch.nn as nn
import matplotlib; matplotlib.use("Agg"); import matplotlib.pyplot as plt
torch.manual_seed(0)

df = load_rent_data()
G = 10
df["zi"], df["zj"] = pd.cut(df.lat, G, labels=False), pd.cut(df.lng, G, labels=False)
df["zone"] = (df.zi * G + df.zj).astype(int)
X_tr, X_te, y_tr, y_te = split(df)
num_cols = NUMERIC_FEATURE_COLS + ["house_type_encoded"]

mu, sd = X_tr[num_cols].mean(), X_tr[num_cols].std() + 1e-8
def tensors(idx):
    Xn = torch.tensor(((df.loc[idx, num_cols] - mu)/sd).values, dtype=torch.float32)
    Xz = torch.tensor(df.loc[idx, "zone"].values, dtype=torch.long)
    return Xn, Xz
Xn_tr, Xz_tr = tensors(X_tr.index); Xn_te, Xz_te = tensors(X_te.index)
ymu, ysd = y_tr.mean(), y_tr.std()
yt = torch.tensor(((y_tr - ymu)/ysd).values, dtype=torch.float32).unsqueeze(1)

class EntityEmbNet(nn.Module):
    def __init__(self, n_zone, emb_dim=4, n_num=len(num_cols)):
        super().__init__()
        self.emb = nn.Embedding(n_zone, emb_dim)          # zone → R^4
        self.mlp = nn.Sequential(nn.Linear(n_num + emb_dim, 128), nn.ReLU(), nn.Linear(128, 64), nn.ReLU(), nn.Linear(64, 1))
    def forward(self, xn, xz):
        return self.mlp(torch.cat([xn, self.emb(xz)], dim=1))

net = EntityEmbNet(G*G)
opt = torch.optim.Adam(net.parameters(), lr=1e-3, weight_decay=1e-4)
for ep in range(150):
    perm = torch.randperm(len(yt))
    for i in range(0, len(yt), 256):
        b = perm[i:i+256]
        loss = nn.functional.mse_loss(net(Xn_tr[b], Xz_tr[b]), yt[b])
        opt.zero_grad(); loss.backward(); opt.step()
net.eval()
with torch.no_grad():
    pred = net(Xn_te, Xz_te).squeeze(1).numpy()*ysd + ymu
report("MLP + zone 임베딩", y_te, pred)

# 임베딩을 2D(PCA)로 찍어서 실제 격자 위치와 비교
E = net.emb.weight.detach().numpy()
used = np.sort(df.zone.unique())
E = E[used]; E = E - E.mean(0)
U, S, Vt = np.linalg.svd(E, full_matrices=False); P = E @ Vt[:2].T
fig, ax = plt.subplots(1, 2, figsize=(11, 5))
ax[0].scatter(used % G, used // G, c=np.arange(len(used)), cmap="viridis"); ax[0].set_title("실제 격자 위치 (lng, lat)")
ax[1].scatter(P[:,0], P[:,1], c=np.arange(len(used)), cmap="viridis"); ax[1].set_title("학습된 zone 임베딩 (PCA 2D)")
for a in ax: a.set_xticks([]); a.set_yticks([])
plt.savefig("../docs/study/zone_embedding.png", dpi=120); print("saved zone_embedding.png")
```

**확인할 것**: 오른쪽 그림에서 색이 비슷한(=위치가 가까운) 점들이 뭉쳐 있는가? 모델은 격자 번호만 받았고 좌표는 못 봤다(수치 피처에 lat/lng 가 있긴 하니, 더 엄밀히 보려면 `num_cols` 에서 lat/lng 를 빼고 다시 돌려보자). Rossmann 논문의 "독일 지도" 실험의 축소판이다.

### 9.2 Wide & Deep — 교차 피처가 도움이 되는가

```python
# 9.1 이어서. Wide 파트 = (zone × house_type) 원-핫 교차 피처의 선형모델
n_cross = G*G*2
cross_tr = torch.tensor((df.loc[X_tr.index, "zone"]*2 + df.loc[X_tr.index, "house_type_encoded"]).values, dtype=torch.long)
cross_te = torch.tensor((df.loc[X_te.index, "zone"]*2 + df.loc[X_te.index, "house_type_encoded"]).values, dtype=torch.long)

class WideDeep(nn.Module):
    def __init__(self):
        super().__init__()
        self.deep = EntityEmbNet(G*G)
        self.wide = nn.Embedding(n_cross, 1)        # 교차 피처 원-핫 × 가중치 = 룩업
        nn.init.zeros_(self.wide.weight)
    def forward(self, xn, xz, xc):
        return self.deep(xn, xz) + self.wide(xc)     # 로짓 합 (회귀이므로 σ 없음)

net = WideDeep()
opt = torch.optim.Adam(net.parameters(), lr=1e-3, weight_decay=1e-4)
for ep in range(150):
    perm = torch.randperm(len(yt))
    for i in range(0, len(yt), 256):
        b = perm[i:i+256]
        loss = nn.functional.mse_loss(net(Xn_tr[b], Xz_tr[b], cross_tr[b]), yt[b])
        opt.zero_grad(); loss.backward(); opt.step()
net.eval()
with torch.no_grad():
    pred = net(Xn_te, Xz_te, cross_te).squeeze(1).numpy()*ysd + ymu
report("Wide & Deep", y_te, pred)
```

**확인할 것**: Wide 를 붙였을 때 개선이 있는가? 없다면 왜인가 — Deep 이 이미 그 상호작용을 잡고 있거나, 교차 피처 200개 중 대부분이 샘플이 너무 적어 학습이 안 되는 것. `wide.weight` 값을 출력해서 0 에 가까운 게 얼마나 되는지 세어보자.

### 9.3 임베딩을 XGBoost 피처로 넘기기 (논문 §5 재현)

```python
# 9.1 의 net.emb 를 재사용. zone 임베딩 4차원을 XGBoost 입력에 붙인다.
import xgboost as xgb
E_all = net.deep.emb.weight.detach().numpy() if hasattr(net, "deep") else net.emb.weight.detach().numpy()
def with_emb(X, idx):
    Z = E_all[df.loc[idx, "zone"].values]
    return np.hstack([X.values, Z])
report("XGBoost (기준)",        y_te, xgb.XGBRegressor(n_estimators=400, max_depth=5, learning_rate=0.05, random_state=42).fit(X_tr, y_tr).predict(X_te))
report("XGBoost + zone 임베딩", y_te, xgb.XGBRegressor(n_estimators=400, max_depth=5, learning_rate=0.05, random_state=42).fit(with_emb(X_tr, X_tr.index), y_tr).predict(with_emb(X_te, X_te.index)))
```

---

## 10. 자기 점검

1. 임베딩이 "원-핫 × 가중치 행렬"과 같다면, 원-핫을 그냥 MLP 에 넣는 것과 무엇이 다른가? (파라미터 수, 그리고 첫 층의 역할)
2. Rossmann 논문에서 임베딩이 지리 구조를 학습한 이유는? 모델에 어떤 정보가 들어갔길래?
3. Wide 파트는 왜 "암기", Deep 파트는 왜 "일반화" 인가? 각각 본 적 없는 (zone, house_type) 조합에 대해 어떤 출력을 내는가?
4. joint training 과 앙상블의 차이. Wide & Deep 이 굳이 joint 를 택한 이유.
5. 이 두 논문의 무대(수십만~수억 건)와 우리 데이터(1만 건)의 차이가 실습 결과에 어떻게 드러났나?

---

**이 챕터 한 줄 요약 (직접 채우기):** _______________________________________________
