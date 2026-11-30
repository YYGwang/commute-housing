# 07. NODE · FT-Transformer · SAINT — 소프트 트리에서 "피처를 토큰처럼"까지

> 선행: `04_신경망기초.md` §8 (entmax), §9 (attention); `06_TabNet.md`
> 세 논문은 2019~2021년, TabNet 과 거의 동시대다. 방향이 둘로 갈린다.
> - **NODE**: 트리를 끝까지 밀어붙여 "미분 가능한 트리 앙상블" 자체를 만든다.
> - **FT-Transformer / SAINT**: 트리를 버리고, 피처를 NLP 의 토큰처럼 다뤄 Transformer 를 그대로 쓴다.

---

## Part A. NODE — Neural Oblivious Decision Ensembles (Popov et al., 2019)

### A.1 아이디어
CatBoost 의 **대칭 트리(oblivious tree)** (`03` §B.5)를 통째로 미분 가능하게 만든다. 대칭 트리는 깊이 $d$ 에 조건이 $d$ 개뿐이라 "소프트화"하기 쉽다.

### A.2 미분 가능한 대칭 트리 (ODT)
깊이 $d$ 트리 하나는 세 가지를 학습한다: 각 깊이 $i$ 의 **피처 선택** $f_i$, **임계값** $b_i$, **온도** $\tau_i$, 그리고 리프 응답 텐서 $R \in \mathbb R^{2\times2\times\cdots\times2}$ ($d$차원).

**(1) 피처 선택 — 하드 인덱스 대신 entmax 가중합**
$$
f_i(x) = \sum_{j=1}^{n} x_j \cdot \text{entmax}_\alpha(F_i)_j,\qquad F_i \in \mathbb R^{n}\ \text{(학습 파라미터)}
$$
entmax 는 대부분 0 이므로 학습이 진행되면 사실상 피처 하나(또는 몇 개)를 고른다. sparsemax 보다 부드러운 $\alpha = 1.5$ 사용.

**(2) 임계값 비교 — 하드 스텝 대신 2-클래스 entmax**
$$
c_i(x) = \text{entmax}_\alpha\!\left(\Big[\frac{f_i(x)-b_i}{\tau_i},\ -\frac{f_i(x)-b_i}{\tau_i}\Big]\right) \in \mathbb R^2
$$
"오른쪽/왼쪽으로 갈 확률". 임계값에서 멀면 entmax 특성상 **정확히 $(1,0)$ 또는 $(0,1)$** 이 되어 하드 트리와 같아진다. 가까우면 부드럽게 섞인다. $\tau_i$ 가 작을수록 날카롭다.

**(3) 리프 선택과 출력 — 외적으로 $2^d$ 리프 가중치**
$$
C(x) = c_1(x)\otimes c_2(x)\otimes\cdots\otimes c_d(x) \in \mathbb R^{2\times\cdots\times2},\qquad
h(x) = \sum_{\text{모든 리프}} R \odot C(x)
$$
$C(x)$ 는 각 리프에 떨어질 "확률", $R$ 은 리프 값. 하드 트리라면 $C$ 가 원-핫이라 리프 하나의 값이 나온다.

### A.3 NODE 층과 다층 구조
- **NODE 층** = 트리 $m$ 개의 출력을 이어붙인 것 ($\mathbb R^m$ 또는 다차원)
- **다층 NODE** = DenseNet 처럼 각 층이 **원본 입력 + 이전 모든 층의 출력**을 입력으로 받는다. 부스팅의 "잔차를 다음 트리가"와 정신이 같지만, 역전파로 **모든 트리를 동시에** 학습한다.
- 최종 출력 = 모든 층 모든 트리 출력의 평균.

### A.4 바뀐 것
- GBDT: 트리를 **탐욕적으로 하나씩** 만든다 → NODE: 모든 트리의 피처 선택·임계값·리프값을 **동시에 경사하강**으로.
- TabNet 은 "트리 같은 행동을 attention 으로 유도", NODE 는 "트리 구조 자체를 파라미터화". NODE 가 더 직접적이다.
- 대가: 피처 선택이 처음엔 모든 피처의 가중합이라 트리의 "스케일 무관" 성질을 잃는다 → 입력 표준화(quantile transform) 필요.

---

## Part B. FT-Transformer (Gorishniy et al., 2021)

논문 제목 *Revisiting Deep Learning Models for Tabular Data*. 절반은 모델 제안, 절반은 **"지금까지 나온 정형 DL 모델들을 공정하게 다시 재보니"** 벤치마크다.

### B.1 Feature Tokenizer — 피처 하나 = 토큰 하나
NLP 에서 단어를 $d$차원 벡터로 만들듯, 피처 $k$ 개를 각각 $d$차원 벡터로 만든다.

- 연속형 피처 $j$: $\;T_j = b_j + x_j \cdot W_j,\qquad W_j, b_j \in \mathbb R^d$ (숫자 하나를 벡터 하나로 "펼침")
- 범주형 피처 $j$: $\;T_j = b_j + E_j[x_j]$ (임베딩 룩업)
- 모두 쌓아 $T \in \mathbb R^{k\times d}$, 여기에 학습되는 `[CLS]` 토큰을 하나 붙여 $(k+1)\times d$.

### B.2 Transformer 인코더
표준 pre-norm Transformer 블록 $L$ 개 (`04` §9.4):
$$
T \leftarrow T + \text{MHSA}(\text{LN}(T)),\qquad T \leftarrow T + \text{FFN}(\text{LN}(T))
$$
마지막 층의 `[CLS]` 토큰만 뽑아 $\hat y = \text{Linear}(\text{ReLU}(\text{LN}(T_{\text{CLS}})))$.

### B.3 무엇을 학습하는가
Self-attention 의 $QK^\top$ 은 **피처 × 피처 유사도 행렬**이다. "면적 토큰이 역거리 토큰을 얼마나 참조하나"가 헤드마다 학습된다. 트리는 상호작용을 "깊이"를 통해 간접적으로만 잡지만, attention 은 모든 쌍을 매 층마다 직접 본다. 이게 `06` 까지 이야기한 "데이터가 많으면 강한 이유"이자 "적으면 약한 이유"(추정해야 할 게 너무 많다).

### B.4 이 논문의 벤치마크가 남긴 것
11개 데이터셋에서 GBDT, MLP, ResNet, TabNet, NODE, AutoInt, DCN, … 을 같은 튜닝 예산으로 비교:
1. **FT-Transformer 는 대부분의 데이터셋에서 DL 중 가장 안정적**
2. 그런데 잘 튜닝한 **ResNet(단순 MLP + residual)** 이 TabNet, NODE 등 "정형 특화" 모델과 대등하거나 낫다 — 이전 논문들의 비교가 공정하지 않았다는 뜻
3. **GBDT 가 여전히 여러 데이터셋에서 최고**. 보편적 승자는 없다.
4. FT-Transformer 는 attention 이 $O(k^2)$ 라 피처 수백 개 이상에서는 비싸다

---

## Part C. SAINT (Somepalli et al., 2021)

*Self-Attention and Intersample Attention Transformer*. FT-Transformer 와 같은 "피처 = 토큰" 틀에 두 가지를 더했다.

### C.1 Intersample Attention — 행(샘플) 사이의 attention
FT-Transformer 의 self-attention 은 **한 샘플 안의** 피처끼리다. SAINT 는 여기에 **배치 안의 다른 샘플**을 참조하는 attention 을 번갈아 넣는다.

- 샘플 $b$ 의 토큰 행렬 $T_b \in \mathbb R^{k\times d}$ 를 **한 줄로 펴서** $\mathbf t_b \in \mathbb R^{kd}$
- 배치 $\{\mathbf t_1,\dots,\mathbf t_B\}$ 를 토큰 시퀀스로 보고 self-attention → 샘플 $b$ 가 배치 내 비슷한 샘플들의 표현을 가져온다.
- 직관: "이 매물과 비슷한 다른 매물들은 얼마였지?" — **kNN 을 학습 가능한 형태로 넣은 것**. 노이즈가 있거나 결측이 있는 행이 이웃에게서 정보를 빌린다.

### C.2 대조 학습 사전학습 (Contrastive pretraining)
라벨 없이: 한 행을 두 가지로 변형(**CutMix**: 다른 행의 값을 일부 섞음, **mixup**: 임베딩 공간에서 섞음)해 "같은 원본에서 나온 두 변형은 가깝게, 다른 행은 멀게" 학습 + 원본 복원 손실. TabNet 의 마스크 복원보다 강한 사전학습.

### C.3 연속형 임베딩
FT-Transformer 의 선형 $b_j + x_j W_j$ 대신 피처마다 작은 MLP 로 임베딩. 비선형 스케일 변환을 학습한다.

### C.4 왜 중요한가 — TabPFN 으로 가는 다리
Intersample attention 은 "예측할 때 **다른 샘플을 본다**"는 개념을 Transformer 안에 넣었다. 배치 안의 이웃만 보던 것을, **학습 데이터 전체를 문맥(context)으로 넣고 라벨까지 같이 참조**하도록 확장하면 그게 `08` 의 TabPFN 이다.

---

## Part D. 세 모델 비교

| | NODE | FT-Transformer | SAINT |
|---|---|---|---|
| 기본 단위 | 소프트 대칭 트리 | 피처 토큰 + self-attention | + 샘플 간 attention |
| 피처 선택 | entmax (희소) | attention (dense) | attention (dense) |
| 상호작용 | 트리 깊이 | 피처 쌍 전부, 매 층 | 피처 쌍 + 샘플 쌍 |
| 사전학습 | 없음 | 없음(후속 연구에서) | 대조학습 내장 |
| 데이터 요구 | 중 | 많음 | 많음 |
| 비용 | 트리 수 × $2^d$ | $O(k^2 d)$ | $O(k^2 d + B^2 kd)$ |
| 트리와의 관계 | 트리를 **일반화** | 트리를 **버림** | 트리를 버림 |

**공통점**: 세 모델 모두 "잘 튜닝된 GBDT 를 꾸준히 이기지는 못한다"는 것이 2021~2022 벤치마크(Gorishniy, Grinsztajn)의 결론이다. 다만 (a) 데이터가 크고, (b) 범주형이 많거나, (c) 사전학습·멀티태스크·이미지/텍스트와 결합이 필요할 때는 신경망 계열이 유리하다.

---

## 8. 실습

`backend/` 에서 실행. `pip install entmax` (없으면 코드가 softmax 로 대체한다).

### 8.1 미니 NODE — 미분 가능한 대칭 트리 40줄

```python
import sys; sys.path.insert(0, "../docs/study")
from study_utils import load_rent_data, split, report
import numpy as np, torch, torch.nn as nn
torch.manual_seed(0)
try:
    from entmax import entmax15 as sparse_fn
except ImportError:
    sparse_fn = lambda z, dim=-1: torch.softmax(z, dim=dim); print("entmax 없음 → softmax 대체")

df = load_rent_data(); X_tr, X_te, y_tr, y_te = split(df)
mu, sd = X_tr.mean(), X_tr.std()+1e-8
Xtr = torch.tensor(((X_tr-mu)/sd).values, dtype=torch.float32); Xte = torch.tensor(((X_te-mu)/sd).values, dtype=torch.float32)
ymu, ysd = y_tr.mean(), y_tr.std(); ytr = torch.tensor(((y_tr-ymu)/ysd).values, dtype=torch.float32)

class ODTLayer(nn.Module):
    """트리 n_trees 개, 깊이 depth 인 미분가능 대칭 트리 층."""
    def __init__(self, n_feat, n_trees=64, depth=4):
        super().__init__()
        self.depth, self.n_trees = depth, n_trees
        self.F   = nn.Parameter(torch.randn(n_trees, depth, n_feat) * 0.1)   # 피처 선택 로짓
        self.b   = nn.Parameter(torch.zeros(n_trees, depth))                  # 임계값
        self.tau = nn.Parameter(torch.ones(n_trees, depth))                   # 온도
        self.R   = nn.Parameter(torch.randn(n_trees, 2**depth) * 0.1)         # 리프 응답
    def forward(self, x):                                                     # x: (B, n_feat)
        sel = sparse_fn(self.F, dim=-1)                                       # (T, d, n_feat)
        f = torch.einsum("bn,tdn->btd", x, sel)                               # (B, T, d)  선택된 피처 값
        z = (f - self.b) / self.tau.abs().clamp_min(1e-3)
        c = sparse_fn(torch.stack([z, -z], dim=-1), dim=-1)                   # (B, T, d, 2) 좌/우 확률
        C = c[..., 0, :]
        for i in range(1, self.depth):                                        # 외적으로 2^d 리프 확률
            C = (C.unsqueeze(-1) * c[..., i, :].unsqueeze(-2)).flatten(-2)
        return (C * self.R).sum(-1)                                           # (B, T)

net = nn.Sequential(ODTLayer(Xtr.shape[1], n_trees=128, depth=4), nn.Linear(128, 1))
opt = torch.optim.Adam(net.parameters(), lr=5e-3)
for ep in range(120):
    perm = torch.randperm(len(Xtr))
    for i in range(0, len(Xtr), 512):
        b = perm[i:i+512]
        loss = nn.functional.mse_loss(net(Xtr[b]).squeeze(1), ytr[b])
        opt.zero_grad(); loss.backward(); opt.step()
with torch.no_grad():
    report("미니 NODE (128트리, 깊이4)", y_te, net(Xte).squeeze(1).numpy()*ysd + ymu)

# 첫 트리의 각 깊이에서 어떤 피처를 골랐나
sel = sparse_fn(net[0].F, dim=-1)[0].detach()
for i in range(4):
    print(f"depth {i}: ", {c: round(float(v),2) for c, v in zip(X_tr.columns, sel[i]) if v > 0.01})
```

**확인할 것**: 학습이 끝난 뒤 피처 선택 벡터가 정말 희소한가(피처 1~2개만 남는가)? softmax 대체 버전과 비교하면?

### 8.2 미니 FT-Transformer — 피처 토큰화 + `nn.TransformerEncoder`

```python
import sys; sys.path.insert(0, "../docs/study")
from study_utils import load_rent_data, split, report
import numpy as np, torch, torch.nn as nn
torch.manual_seed(0)

df = load_rent_data(); X_tr, X_te, y_tr, y_te = split(df)
mu, sd = X_tr.mean(), X_tr.std()+1e-8
Xtr = torch.tensor(((X_tr-mu)/sd).values, dtype=torch.float32); Xte = torch.tensor(((X_te-mu)/sd).values, dtype=torch.float32)
ymu, ysd = y_tr.mean(), y_tr.std(); ytr = torch.tensor(((y_tr-ymu)/ysd).values, dtype=torch.float32)

class FTTransformer(nn.Module):
    def __init__(self, n_feat, d=32, n_heads=4, n_layers=2):
        super().__init__()
        self.W = nn.Parameter(torch.randn(n_feat, d) * 0.1)      # 연속형 토크나이저: T_j = b_j + x_j W_j
        self.b = nn.Parameter(torch.zeros(n_feat, d))
        self.cls = nn.Parameter(torch.randn(1, 1, d) * 0.1)
        layer = nn.TransformerEncoderLayer(d_model=d, nhead=n_heads, dim_feedforward=4*d, dropout=0.1, batch_first=True, norm_first=True)
        self.enc = nn.TransformerEncoder(layer, num_layers=n_layers)
        self.head = nn.Sequential(nn.LayerNorm(d), nn.ReLU(), nn.Linear(d, 1))
    def tokens(self, x):                                           # (B, k) → (B, k+1, d)
        T = self.b.unsqueeze(0) + x.unsqueeze(-1) * self.W.unsqueeze(0)
        return torch.cat([self.cls.expand(x.size(0), -1, -1), T], dim=1)
    def forward(self, x):
        return self.head(self.enc(self.tokens(x))[:, 0]).squeeze(1)  # [CLS] 토큰만

net = FTTransformer(Xtr.shape[1])
opt = torch.optim.AdamW(net.parameters(), lr=1e-3, weight_decay=1e-4)
for ep in range(150):
    net.train(); perm = torch.randperm(len(Xtr))
    for i in range(0, len(Xtr), 256):
        b = perm[i:i+256]
        loss = nn.functional.mse_loss(net(Xtr[b]), ytr[b])
        opt.zero_grad(); loss.backward(); opt.step()
net.eval()
with torch.no_grad():
    report("미니 FT-Transformer", y_te, net(Xte).numpy()*ysd + ymu)
```

### 8.3 attention 가중치 들여다보기 — [CLS] 가 어떤 피처를 보나

```python
# 8.2 이어서. 첫 층 첫 헤드의 attention 을 훅으로 뽑는다.
from study_utils import FEATURE_COLS
attn_store = {}
layer0 = net.enc.layers[0]
def hook_forward(x):
    h = layer0.norm1(x)
    _, w = layer0.self_attn(h, h, h, need_weights=True, average_attn_weights=False)   # (B, heads, k+1, k+1)
    return w
with torch.no_grad():
    w = hook_forward(net.tokens(Xte[:200]))
cls_to_feat = w[:, :, 0, 1:].mean(0)                       # (heads, k): [CLS] 행, 피처 열, 샘플 평균
np.set_printoptions(precision=2, suppress=True)
for h in range(cls_to_feat.size(0)):
    print(f"head {h}:", dict(zip(FEATURE_COLS, cls_to_feat[h].numpy().round(2))))
```

**확인할 것**: 헤드마다 다른 피처에 집중하는가? XGBoost 중요도 상위 피처와 겹치는가?

### 8.4 Intersample attention 맛보기 — 배치 안 이웃 참조

```python
# 8.2 의 FTTransformer 에 샘플 간 attention 한 층을 추가한 변형
class SAINTLite(FTTransformer):
    def __init__(self, n_feat, d=32, **kw):
        super().__init__(n_feat, d=d, **kw)
        k1 = n_feat + 1
        self.inter = nn.MultiheadAttention(embed_dim=k1*d, num_heads=1, batch_first=True)
        self.inter_norm = nn.LayerNorm(k1*d)
    def forward(self, x):
        T = self.enc(self.tokens(x))                                 # (B, k+1, d)  피처 간 attention
        flat = T.flatten(1).unsqueeze(0)                             # (1, B, (k+1)d)  배치를 시퀀스로
        z, _ = self.inter(self.inter_norm(flat), self.inter_norm(flat), self.inter_norm(flat))
        T = T + z.squeeze(0).reshape(T.shape)                        # residual
        return self.head(T[:, 0]).squeeze(1)

net = SAINTLite(Xtr.shape[1])
opt = torch.optim.AdamW(net.parameters(), lr=1e-3, weight_decay=1e-4)
for ep in range(150):
    net.train(); perm = torch.randperm(len(Xtr))
    for i in range(0, len(Xtr), 256):
        b = perm[i:i+256]
        loss = nn.functional.mse_loss(net(Xtr[b]), ytr[b])
        opt.zero_grad(); loss.backward(); opt.step()
net.eval()
with torch.no_grad():   # 추론 때도 배치 단위로 — 배치 구성이 결과에 영향을 준다는 점을 기억
    preds = torch.cat([net(Xte[i:i+256]) for i in range(0, len(Xte), 256)])
    report("SAINT-lite (샘플 간 attention)", y_te, preds.numpy()*ysd + ymu)
```

**확인할 것**: 추론 시 `Xte` 의 순서를 섞으면 결과가 (조금) 바뀌는가? 그게 intersample attention 의 본질적 성질이다 — 그리고 `08` TabPFN 은 이 "다른 샘플을 본다"를 학습 데이터 전체로 확장한다.

---

## 9. 자기 점검

1. NODE 의 $c_i(x)$ 가 임계값에서 멀 때 정확히 $(1,0)$ 이 되는 이유를 entmax 의 성질로 설명.
2. NODE 가 GBDT 와 달리 입력 표준화가 필요한 이유.
3. FT-Transformer 에서 연속형 피처를 $b_j + x_j W_j$ 로 토큰화하는 것과 그냥 MLP 에 넣는 것의 차이는? (피처마다 별도의 $W_j$ 가 있다는 것의 의미)
4. self-attention 이 피처 상호작용을 "직접" 본다는 말과, 그래서 데이터가 더 필요하다는 말의 관계.
5. Gorishniy 2021 이 "잘 튜닝한 ResNet 이 TabNet/NODE 와 대등"이라고 한 것이 연구 방법론적으로 왜 중요한 지적인가?
6. SAINT 의 intersample attention 과 kNN 회귀의 공통점·차이점.

---

**이 챕터 한 줄 요약 (직접 채우기):** _______________________________________________
