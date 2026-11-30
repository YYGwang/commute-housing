"""
실제 길(도로·보행로)로 걷는 시간 — R5(Conveyal) 방식을 참고해 우리 코드로 새로 짬 (docs/study/R5_코드분석.md)

지금까지: 걷는 시간 = 직선 거리 ÷ 분당 75m  → 하천·철길·큰길·막다른 골목을 무시해서 실제보다 짧게 나옴
           (R5 비교: 우리가 평균 2분 짧게 봄)
이제:     걷는 시간 = 보행 그래프(OpenStreetMap)에서 가장 짧은 길 ÷ 분당 75m

R5에서 가져온 생각 (코드 복사 아님)
  1) 지점(집·정류장·도착지)을 가까운 길에 붙인다 (snap). 붙이는 거리는 직선으로 더한다.
     R5는 길의 중간을 잘라 붙이고, 우리는 가까운 꼭짓점(노드) 몇 개(SNAP_K)에 동시에 붙인다.
  2) 정류장에서 걸어서 퍼지는 시간을 길 위로 한 번에 퍼뜨린다 (R5 PerTargetPropagater 와 같은 생각).
     → 여러 정류장을 동시에 출발점으로 둔 다익스트라 1번으로 모든 길 위 지점의 소요시간이 나온다.

그래프 파일: data/walk/walk_graph.npz  (scripts/build_walk_graph.py 로 만듦)
  lat, lon   노드 좌표 (float64)
  indptr, indices, length_m   양방향 CSR (float32 미터)
지도 데이터 © OpenStreetMap contributors (ODbL)
"""
import os
from functools import lru_cache

import numpy as np

from app.core.ontology_rules import WALK_M_PER_MIN

try:
    from numba import njit
except ImportError:  # numba가 없으면 파이썬으로 (느림)
    def njit(*args, **kwargs):
        if args and callable(args[0]):
            return args[0]
        return lambda f: f

GRAPH_PATH = os.path.join(os.path.dirname(__file__), "../../../data/walk/walk_graph.npz")
SEC_PER_M = 60.0 / WALK_M_PER_MIN
INF = 1e18


def available() -> bool:
    return os.path.exists(GRAPH_PATH)


@lru_cache(maxsize=1)
def load_graph() -> dict:
    from scipy.spatial import cKDTree
    g = np.load(GRAPH_PATH)
    lat, lon = g["lat"], g["lon"]
    lat0 = float(np.radians(lat.mean()))
    kx, ky = 111_320.0 * np.cos(lat0), 110_574.0
    tree = cKDTree(np.column_stack([lon * kx, lat * ky]))
    return {"lat": lat, "lon": lon, "indptr": g["indptr"].astype(np.int64), "indices": g["indices"].astype(np.int64),
            "sec": (g["length_m"].astype(np.float64) * SEC_PER_M), "tree": tree, "kx": kx, "ky": ky}


SNAP_K = 4          # 가까운 노드 몇 개에 붙일지
SNAP_MAX_M = 150    # 가장 가까운 것 말고는 이 거리 안의 노드만


def snap(lats, lons):
    """좌표들 → (가까운 노드 SNAP_K개 [n, k], 거기까지 직선으로 걷는 초 [n, k], 못 쓰는 칸은 INF)

    노드 1개에만 붙이면 고가도로·다리 위 노드나 하천 건너편 길에 붙어 크게 돌아가는 일이 생긴다
    (R5 비교 o23·o24). R5는 가까운 '길(선)'에 붙는데, 우리는 근처 노드 여러 개를 동시에 출발점으로 둬서 비슷하게 만든다."""
    g = load_graph()
    lats, lons = np.atleast_1d(np.asarray(lats, float)), np.atleast_1d(np.asarray(lons, float))
    d, idx = g["tree"].query(np.column_stack([lons * g["kx"], lats * g["ky"]]), k=SNAP_K)
    d = d.reshape(len(lats), SNAP_K)
    idx = idx.reshape(len(lats), SNAP_K)
    far = (d > SNAP_MAX_M) | (idx >= len(g["lat"]))
    far[:, 0] = False                                   # 가장 가까운 노드는 멀어도 씀
    sec = np.where(far, INF, d * SEC_PER_M)
    return np.where(far, 0, idx).astype(np.int64), sec


def best_at(dist, nodes, secs):
    """노드별 초(dist)에서, 지점마다 붙은 노드들 중 가장 짧은 값 (노드 값 + 붙이는 초)"""
    return (dist[nodes] + secs).min(axis=1)


@njit(cache=True)
def _heap_push(hk, hv, n, k, v):
    i = n
    hk[i] = k
    hv[i] = v
    while i > 0:
        p = (i - 1) // 2
        if hk[p] <= hk[i]:
            break
        hk[p], hk[i] = hk[i], hk[p]
        hv[p], hv[i] = hv[i], hv[p]
        i = p
    return n + 1


@njit(cache=True)
def _heap_pop(hk, hv, n):
    k, v = hk[0], hv[0]
    n -= 1
    hk[0], hv[0] = hk[n], hv[n]
    i = 0
    while True:
        l, r, m = 2 * i + 1, 2 * i + 2, i
        if l < n and hk[l] < hk[m]:
            m = l
        if r < n and hk[r] < hk[m]:
            m = r
        if m == i:
            break
        hk[m], hk[i] = hk[i], hk[m]
        hv[m], hv[i] = hv[i], hv[m]
        i = m
    return k, v, n


@njit(cache=True)
def _dijkstra(indptr, indices, w, seed_nodes, seed_vals, limit, dist):
    """여러 출발점(seed)에서 동시에 퍼지는 다익스트라. dist 는 INF 로 채워서 넘김. limit 넘는 곳은 안 감.
    반환: 값이 정해진(limit 이내) 노드 목록"""
    cap = len(indices) + len(seed_nodes) + 1
    hk = np.empty(cap, np.float64)
    hv = np.empty(cap, np.int64)
    n = 0
    for i in range(len(seed_nodes)):
        s, v = seed_nodes[i], seed_vals[i]
        if v < dist[s] and v <= limit:
            dist[s] = v
            n = _heap_push(hk, hv, n, v, s)
    done = np.empty(len(dist), np.int64)
    nd = 0
    while n > 0:
        k, u, n = _heap_pop(hk, hv, n)
        if k > dist[u]:
            continue
        done[nd] = u
        nd += 1
        for j in range(indptr[u], indptr[u + 1]):
            v = indices[j]
            t = k + w[j]
            if t < dist[v] and t <= limit:
                dist[v] = t
                n = _heap_push(hk, hv, n, t, v)
    return done[:nd]


def spread(seed_nodes, seed_secs, limit_sec):
    """seed(노드, 이미 걸린 초)에서 길을 따라 걸어 퍼진 '가장 짧은 초' — 모든 노드 배열 (못 가면 INF)"""
    g = load_graph()
    dist = np.full(len(g["lat"]), INF)
    _dijkstra(g["indptr"], g["indices"], g["sec"], np.asarray(seed_nodes, np.int64),
              np.asarray(seed_secs, np.float64), float(limit_sec), dist)
    return dist


def from_point(lat, lng, limit_sec):
    """한 지점에서 걸어서 모든 노드까지 걸리는 초 (붙이는 거리 포함). 못 가면 INF"""
    node, s = snap([lat], [lng])
    ok = np.isfinite(s[0])
    return spread(node[0][ok], s[0][ok], limit_sec)
