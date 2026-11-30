"""
수도권 GTFS 시각표를 CSA(Connection Scan Algorithm)용 "연결(connection)" 배열로 바꾸는 스크립트 (단계 3 준비).

연결 1개 = 같은 운행 회차에서 연속한 두 정류장 사이의 한 구간:
    (출발 정류장, 출발 시각, 도착 정류장, 도착 시각, 회차)
시각표 1,079만 줄 → 회차마다 (정류장 수 - 1)개의 연결.

출력 (data/gtfs/capital_202503/connections.npz):
  dep_stop, arr_stop  : stop_index.csv.gz의 idx
  dep_t, arr_t        : 자정 기준 초 (24시 넘는 심야 회차는 86400 이상)
  trip                : 회차 순번 (trip_index.csv.gz의 idx)
  도착 시각 내림차순으로 정렬 (도착 기준 역방향 CSA가 늦은 것부터 훑기 때문)

실행 (backend 디렉토리에서, gtfs_build_footpaths.py 다음에):
    python3 scripts/gtfs_build_connections.py
"""
import os

import numpy as np
import pandas as pd

GTFS_DIR = os.path.join(os.path.dirname(__file__), "../../data/gtfs/capital_202503")


def to_sec(s: pd.Series) -> np.ndarray:
    hms = s.str.split(":", expand=True).astype(np.int32)
    return (hms[0] * 3600 + hms[1] * 60 + hms[2]).to_numpy(np.int32)


def main():
    stops = pd.read_csv(os.path.join(GTFS_DIR, "stop_index.csv.gz"), dtype={"stop_id": str})
    stop_idx = dict(zip(stops["stop_id"], stops["idx"]))

    trips = pd.read_csv(os.path.join(GTFS_DIR, "trips.csv.gz"), dtype=str)
    trips = trips.reset_index(drop=True)
    trips["idx"] = np.arange(len(trips), dtype=np.int32)
    trips[["idx", "trip_id", "route_id"]].to_csv(
        os.path.join(GTFS_DIR, "trip_index.csv.gz"), index=False, compression="gzip")
    trip_idx = dict(zip(trips["trip_id"], trips["idx"]))

    parts = {k: [] for k in ("dep_stop", "arr_stop", "dep_t", "arr_t", "trip")}
    carry = None  # 청크 경계에서 잘린 회차의 마지막 줄
    cols = ["trip_id", "arrival_time", "departure_time", "stop_id", "stop_sequence"]
    reader = pd.read_csv(os.path.join(GTFS_DIR, "stop_times.csv.gz"), usecols=cols,
                         dtype={"trip_id": str, "stop_id": str, "arrival_time": str,
                                "departure_time": str, "stop_sequence": np.int32},
                         chunksize=2_000_000)
    for chunk in reader:
        if carry is not None:
            chunk = pd.concat([carry, chunk], ignore_index=True)
        # 마지막 회차는 다음 청크로 넘김 (회차가 청크 경계에서 잘릴 수 있으므로)
        last_trip = chunk["trip_id"].iloc[-1]
        carry = chunk[chunk["trip_id"] == last_trip]
        chunk = chunk[chunk["trip_id"] != last_trip]
        emit(chunk, stop_idx, trip_idx, parts)
    if carry is not None and len(carry):
        emit(carry, stop_idx, trip_idx, parts)

    arr = {k: np.concatenate(v) for k, v in parts.items()}
    order = np.argsort(-arr["arr_t"], kind="stable")
    arr = {k: v[order] for k, v in arr.items()}
    out = os.path.join(GTFS_DIR, "connections.npz")
    np.savez_compressed(out, **arr)

    dur = arr["arr_t"] - arr["dep_t"]
    print(f"[연결] {len(order):,}개, 파일 {os.path.getsize(out)/1e6:.0f}MB")
    print(f"  시각 범위 {arr['dep_t'].min()//3600:02d}시 ~ {arr['arr_t'].max()//3600:02d}시")
    print(f"  도착이 출발보다 빠른 이상 구간 {(dur < 0).sum()}개, 0초 구간 {(dur == 0).sum()}개")


def emit(df: pd.DataFrame, stop_idx: dict, trip_idx: dict, parts: dict):
    df = df.sort_values(["trip_id", "stop_sequence"], kind="stable")
    same_trip = df["trip_id"].to_numpy()[1:] == df["trip_id"].to_numpy()[:-1]
    dep_t = to_sec(df["departure_time"])
    arr_t = to_sec(df["arrival_time"])
    s = df["stop_id"].map(stop_idx).to_numpy()
    t = df["trip_id"].map(trip_idx).to_numpy()
    parts["dep_stop"].append(s[:-1][same_trip].astype(np.int32))
    parts["arr_stop"].append(s[1:][same_trip].astype(np.int32))
    parts["dep_t"].append(dep_t[:-1][same_trip])
    parts["arr_t"].append(arr_t[1:][same_trip])
    parts["trip"].append(t[:-1][same_trip].astype(np.int32))


if __name__ == "__main__":
    main()
