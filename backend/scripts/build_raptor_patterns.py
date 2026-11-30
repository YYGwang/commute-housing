"""
RAPTOR 전처리: 연결(connections.npz) → 정차 패턴(raptor_patterns.npz)

RAPTOR 의 "노선(route)" = 정류장 순서가 완전히 같은 운행들의 묶음 (GTFS 노선과 다름).
  우리 데이터: GTFS 노선 4,262개 → 패턴 약 5,800개 (docs/study/CSA_RAPTOR_기초개념_우리데이터로.md 6장)
R5 도 같은 전처리를 한다 (TripPattern, patternsForStop — docs/study/R5_코드분석.md 2-3).

출력 (data/gtfs/capital_202503/raptor_patterns.npz)
  p_stop_start[P+1], p_stops[...]          패턴별 정류장 순서
  p_trip_start[P+1], p_trips[...]          패턴별 운행(전역 trip 번호), 첫 정류장 출발 시각 순
  p_time_start[P+1], arr[...], dep[...]    패턴별 시각표 [운행 × 정류장] (행 우선), 초
  p_fifo[P], p_rail[P]                     추월 없음 여부, 지하철 여부
  s_pat_start[S+1], s_pat[...], s_pos[...] 정류장 → (지나는 패턴, 그 패턴에서 몇 번째)

실행 (backend 에서):  python scripts/build_raptor_patterns.py
"""
import os
import sys
import time

import numpy as np
import pandas as pd

GTFS_DIR = os.path.join(os.path.dirname(__file__), "../../data/gtfs/capital_202503")


def main():
    t0 = time.time()
    c = np.load(os.path.join(GTFS_DIR, "connections.npz"))
    trip, dep_stop, arr_stop = c["trip"], c["dep_stop"], c["arr_stop"]
    dep_t, arr_t = c["dep_t"].astype(np.int32), c["arr_t"].astype(np.int32)
    n_stops = len(pd.read_csv(os.path.join(GTFS_DIR, "stop_index.csv.gz"), usecols=["idx"]))
    trips_df = pd.read_csv(os.path.join(GTFS_DIR, "trip_index.csv.gz"), dtype=str)
    routes = pd.read_csv(os.path.join(GTFS_DIR, "routes.csv.gz"), dtype=str).set_index("route_id")
    trip_rail = routes.loc[trips_df["route_id"], "route_type_std"].to_numpy() == "1"

    o = np.lexsort((dep_t, trip))
    trip, dep_stop, arr_stop, dep_t, arr_t = trip[o], dep_stop[o], arr_stop[o], dep_t[o], arr_t[o]
    b = np.r_[0, np.flatnonzero(np.diff(trip)) + 1, len(trip)]
    print(f"[1/3] 운행 {len(b) - 1:,}개 정리 ({time.time() - t0:.0f}초)")

    # 운행마다: 정류장 순서, 도착·출발 시각 (첫 정류장 도착 = 출발, 마지막 정류장 출발 = 도착)
    groups: dict = {}
    for a, e in zip(b[:-1], b[1:]):
        tr = int(trip[a])
        stops = np.r_[dep_stop[a:e], arr_stop[e - 1]].astype(np.int32)
        arr = np.r_[dep_t[a], arr_t[a:e]].astype(np.int32)
        dep = np.r_[dep_t[a:e], arr_t[e - 1]].astype(np.int32)
        key = (bool(trip_rail[tr]), stops.tobytes())
        groups.setdefault(key, []).append((int(dep[0]), tr, arr, dep))
    print(f"[2/3] 정차 패턴 {len(groups):,}개 ({time.time() - t0:.0f}초)")

    p_stops, p_trips, arr_all, dep_all = [], [], [], []
    p_stop_start, p_trip_start, p_time_start = [0], [0], [0]
    p_fifo, p_rail = [], []
    for (rail, key), lst in groups.items():
        lst.sort(key=lambda x: x[0])
        stops = np.frombuffer(key, np.int32)
        A = np.stack([x[2] for x in lst])
        D = np.stack([x[3] for x in lst])
        p_stops.append(stops); p_trips.append(np.array([x[1] for x in lst], np.int32))
        arr_all.append(A.ravel()); dep_all.append(D.ravel())
        p_stop_start.append(p_stop_start[-1] + len(stops))
        p_trip_start.append(p_trip_start[-1] + len(lst))
        p_time_start.append(p_time_start[-1] + A.size)
        p_fifo.append(bool(len(lst) == 1 or ((np.diff(A, axis=0) >= 0).all() and (np.diff(D, axis=0) >= 0).all())))
        p_rail.append(rail)

    p_stops = np.concatenate(p_stops)
    P = len(p_rail)
    # 정류장 → (패턴, 위치)
    pat_of = np.repeat(np.arange(P, dtype=np.int32), np.diff(p_stop_start))
    pos_of = np.concatenate([np.arange(n, dtype=np.int32) for n in np.diff(p_stop_start)])
    order = np.lexsort((pos_of, pat_of, p_stops))
    s_pat, s_pos = pat_of[order], pos_of[order]
    s_pat_start = np.zeros(n_stops + 1, np.int64)
    np.add.at(s_pat_start, p_stops[order].astype(np.int64) + 1, 1)
    s_pat_start = np.cumsum(s_pat_start)

    out = os.path.join(GTFS_DIR, "raptor_patterns.npz")
    np.savez_compressed(
        out,
        p_stop_start=np.array(p_stop_start, np.int64), p_stops=p_stops,
        p_trip_start=np.array(p_trip_start, np.int64), p_trips=np.concatenate(p_trips),
        p_time_start=np.array(p_time_start, np.int64),
        arr=np.concatenate(arr_all), dep=np.concatenate(dep_all),
        p_fifo=np.array(p_fifo), p_rail=np.array(p_rail),
        s_pat_start=s_pat_start, s_pat=s_pat, s_pos=s_pos,
    )
    print(f"[3/3] 완료: 패턴 {P:,}개 (추월 있는 패턴 {P - sum(p_fifo)}개), 지하철 {sum(p_rail)}개, "
          f"{os.path.getsize(out) / 1e6:.0f}MB, {time.time() - t0:.0f}초 → {out}")


if __name__ == "__main__":
    sys.exit(main())
