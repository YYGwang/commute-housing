"""
정류장 ↔ 정류장 "걸어서 갈아타기"를 실제 길 거리로 다시 만든다 (직선 → 보행 그래프).

  기존: data/gtfs/capital_202503/footpaths_r1000.npz  (직선 1km 안, 직선 거리 ÷ 75m/분)
  새것: data/gtfs/capital_202503/footpaths_walk_r1000.npz  (실제 길로 1km 안, 길 거리 ÷ 75m/분)
  철도끼리 환승은 그대로 GTFS 실제 환승 시간(min_transfer_time) 우선.
  형식은 기존과 같다 (from_idx, to_idx, walk_sec) → transit_router 가 WALK_MODE=network 일 때 이 파일을 쓴다.

먼저: python scripts/build_walk_graph.py
실행 (backend 에서):  python scripts/build_walk_footpaths.py [반경m, 기본 1000]
"""
import os
import sys
import time

import numpy as np
import pandas as pd

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from app.services import walk_network as wn  # noqa: E402

GTFS_DIR = os.path.join(os.path.dirname(__file__), "../../data/gtfs/capital_202503")


def main():
    radius = int(sys.argv[1]) if len(sys.argv) > 1 else 1000
    limit = radius * wn.SEC_PER_M
    stops = pd.read_csv(os.path.join(GTFS_DIR, "stop_index.csv.gz"), dtype={"stop_id": str})
    g = wn.load_graph()
    node, snap_sec = wn.snap(stops["stop_lat"].to_numpy(), stops["stop_lon"].to_numpy())   # [n, k] (가까운 노드 k개)
    first = snap_sec[:, 0] / wn.SEC_PER_M
    print(f"정류장 {len(stops):,}개 → 길에 붙임 (노드 {wn.SNAP_K}개까지): 가장 가까운 노드 거리 중앙값 {np.median(first):.0f}m, "
          f"100m 넘는 곳 {(first > 100).sum()}개")

    # 노드 → 그 노드에 붙은 (정류장, 붙이는 초)
    ok = np.isfinite(snap_sec)
    e_node, e_stop, e_sec = node[ok], np.nonzero(ok)[0], snap_sec[ok]
    order = np.argsort(e_node, kind="stable")
    e_node, e_stop, e_sec = e_node[order], e_stop[order], e_sec[order]

    dist = np.full(len(g["lat"]), wn.INF)
    F, T, S = [], [], []
    t0 = time.time()
    for i in range(len(stops)):
        src = np.isfinite(snap_sec[i]) & (snap_sec[i] <= limit)
        if not src.any():
            continue
        done = wn._dijkstra(g["indptr"], g["indices"], g["sec"], node[i][src], snap_sec[i][src], limit, dist)
        # 닿은 노드에 붙은 정류장 찾기 → 정류장마다 가장 짧은 값
        lo = np.searchsorted(e_node, done, "left")
        hi = np.searchsorted(e_node, done, "right")
        best = {}
        for a, b in zip(lo[hi > lo], hi[hi > lo]):
            for p in range(a, b):
                j = e_stop[p]
                if j != i:
                    t = dist[e_node[p]] + e_sec[p]
                    if t <= limit and t < best.get(j, wn.INF):
                        best[j] = t
        for j, t in best.items():
            F.append(i); T.append(j); S.append(int(round(t)))
        dist[done] = wn.INF                      # 다음 정류장을 위해 닿은 곳만 되돌림 (빠름)
        if i % 5000 == 0:
            print(f"  {i:,}/{len(stops):,}  ({time.time() - t0:.0f}초)")

    f, t, s = np.array(F, np.int32), np.array(T, np.int32), np.array(S, np.int32)

    # 철도 실제 환승 시간 우선 (기존 footpaths 와 같은 규칙)
    tr = pd.read_csv(os.path.join(GTFS_DIR, "transfers.csv.gz"), dtype=str)
    id2idx = dict(zip(stops["stop_id"], stops["idx"]))
    n = len(stops)
    key = f.astype(np.int64) * n + t
    pos = {k: p for p, k in enumerate(key)}
    ef, et, es, over = [], [], [], 0
    for a, b, sec in zip(tr["from_stop_id"], tr["to_stop_id"], tr["min_transfer_time"]):
        if a in id2idx and b in id2idx:
            k = id2idx[a] * n + id2idx[b]
            if k in pos:
                s[pos[k]] = int(sec); over += 1
            else:
                ef.append(id2idx[a]); et.append(id2idx[b]); es.append(int(sec))
    f = np.concatenate([f, np.array(ef, np.int32)]); t = np.concatenate([t, np.array(et, np.int32)])
    s = np.concatenate([s, np.array(es, np.int32)])
    o = np.lexsort((t, f))
    out = os.path.join(GTFS_DIR, f"footpaths_walk_r{radius}.npz")
    np.savez_compressed(out, from_idx=f[o], to_idx=t[o], walk_sec=s[o])

    old = np.load(os.path.join(GTFS_DIR, f"footpaths_r{radius}.npz"))
    print(f"\n완료: 도보 연결 {len(f):,}개 (직선 기준 {len(old['from_idx']):,}개), 철도 환승 {over + len(ef)}건, "
          f"{time.time() - t0:.0f}초 → {out}")


if __name__ == "__main__":
    main()
