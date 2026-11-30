"""
수도권 GTFS 정류장·역 사이의 "걸어서 갈아타기" 연결(footpath)을 만드는 스크립트 (단계 2).

규칙 (docs/ontology.md):
  R9  걷는 시간 = 직선거리 / 분당 WALK_M_PER_MIN(75m)
  R10 환승 도보는 반경 안에서만 만든다. 반경은 결과가 바뀌지 않음을 확인할 값이다.
      → 1km, 2km 두 가지를 만들어 3단계에서 결과를 비교한다.
  사실 우선: GTFS transfers.txt에 실제 환승 시간(min_transfer_time)이 있는 철도 환승은 그 값을 쓴다.

처음·마지막 도보(집↔정류장, 정류장↔도착지)는 범위 없이 계산 단계에서 바로 구하므로 여기서 만들지 않는다.

출력 (data/gtfs/capital_202503/):
  stop_index.csv.gz       정류장 순번(idx) ↔ stop_id, 이름, 좌표
  footpaths_r1000.npz     from_idx, to_idx, walk_sec (양방향, int32)
  footpaths_r2000.npz

실행 (backend 디렉토리에서):
    python3 scripts/gtfs_build_footpaths.py            # 1km, 2km 둘 다
    python3 scripts/gtfs_build_footpaths.py 1000       # 하나만
"""
import os
import sys

import numpy as np
import pandas as pd

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from app.core.ontology_rules import WALK_M_PER_MIN

GTFS_DIR = os.path.join(os.path.dirname(__file__), "../../data/gtfs/capital_202503")
EARTH_R = 6_371_000.0


def haversine_m(lat1, lon1, lat2, lon2):
    p1, p2 = np.radians(lat1), np.radians(lat2)
    dp, dl = p2 - p1, np.radians(lon2 - lon1)
    h = np.sin(dp / 2) ** 2 + np.cos(p1) * np.cos(p2) * np.sin(dl / 2) ** 2
    return 2 * EARTH_R * np.arcsin(np.sqrt(h))


def load_stops() -> pd.DataFrame:
    stops = pd.read_csv(os.path.join(GTFS_DIR, "stops.csv.gz"), dtype={"stop_id": str, "stop_name": str})
    stops = stops.sort_values("stop_id").reset_index(drop=True)
    stops["idx"] = np.arange(len(stops), dtype=np.int32)
    return stops


def build(stops: pd.DataFrame, radius_m: int):
    lat = stops["stop_lat"].to_numpy(float)
    lon = stops["stop_lon"].to_numpy(float)

    # 격자로 나눠서 "옆 칸까지만" 비교한다 (5.8만 개 전부 쌍으로 비교하면 34억 번이라서)
    lat0 = np.radians(lat.mean())
    x = np.radians(lon) * np.cos(lat0) * EARTH_R
    y = np.radians(lat) * EARTH_R
    cx = np.floor(x / radius_m).astype(np.int64)
    cy = np.floor(y / radius_m).astype(np.int64)

    cells = {}
    for i, key in enumerate(zip(cx, cy)):
        cells.setdefault(key, []).append(i)
    cells = {k: np.array(v, dtype=np.int32) for k, v in cells.items()}

    froms, tos, secs = [], [], []
    for (kx, ky), a in cells.items():
        for dx in (-1, 0, 1):
            for dy in (-1, 0, 1):
                b = cells.get((kx + dx, ky + dy))
                if b is None:
                    continue
                ai = np.repeat(a, len(b))
                bi = np.tile(b, len(a))
                keep = ai != bi
                ai, bi = ai[keep], bi[keep]
                d = haversine_m(lat[ai], lon[ai], lat[bi], lon[bi])
                m = d <= radius_m
                froms.append(ai[m])
                tos.append(bi[m])
                secs.append(np.rint(d[m] / WALK_M_PER_MIN * 60).astype(np.int32))

    f = np.concatenate(froms)
    t = np.concatenate(tos)
    s = np.concatenate(secs)

    # 철도 환승은 GTFS의 실제 환승 시간으로 덮어쓴다 (반경 밖이면 새로 추가)
    tr = pd.read_csv(os.path.join(GTFS_DIR, "transfers.csv.gz"), dtype=str)
    id2idx = dict(zip(stops["stop_id"], stops["idx"]))
    real = {(id2idx[a], id2idx[b]): int(sec)
            for a, b, sec in zip(tr["from_stop_id"], tr["to_stop_id"], tr["min_transfer_time"])
            if a in id2idx and b in id2idx}
    pair_key = f.astype(np.int64) * len(stops) + t
    overridden = 0
    if real:
        real_keys = np.array([a * len(stops) + b for a, b in real], dtype=np.int64)
        real_secs = np.array(list(real.values()), dtype=np.int32)
        pos = {k: i for i, k in enumerate(pair_key)}
        extra_f, extra_t, extra_s = [], [], []
        for k, sec in zip(real_keys, real_secs):
            if k in pos:
                s[pos[k]] = sec
                overridden += 1
            else:
                extra_f.append(k // len(stops)); extra_t.append(k % len(stops)); extra_s.append(sec)
        if extra_f:
            f = np.concatenate([f, np.array(extra_f, dtype=np.int32)])
            t = np.concatenate([t, np.array(extra_t, dtype=np.int32)])
            s = np.concatenate([s, np.array(extra_s, dtype=np.int32)])

    order = np.lexsort((t, f))
    return f[order].astype(np.int32), t[order].astype(np.int32), s[order], overridden, len(real)


def main():
    radii = [int(a) for a in sys.argv[1:]] or [1000, 2000]
    stops = load_stops()
    stops[["idx", "stop_id", "stop_name", "stop_lat", "stop_lon"]].to_csv(
        os.path.join(GTFS_DIR, "stop_index.csv.gz"), index=False, compression="gzip")
    print(f"[정류장·역] {len(stops)}개")

    for r in radii:
        f, t, s, overridden, n_real = build(stops, r)
        out = os.path.join(GTFS_DIR, f"footpaths_r{r}.npz")
        np.savez_compressed(out, from_idx=f, to_idx=t, walk_sec=s)
        per_stop = np.bincount(f, minlength=len(stops))
        print(f"\n[반경 {r}m] 도보 연결 {len(f):,}개 (정류장당 평균 {per_stop.mean():.0f}개, 최대 {per_stop.max()})")
        print(f"  철도 실제 환승 시간 적용 {overridden}/{n_real}건, 파일 {os.path.getsize(out)/1e6:.0f}MB")
        print(f"  다른 정류장과 하나도 안 이어진 정류장 {(per_stop == 0).sum()}개")


if __name__ == "__main__":
    main()
