"""
우리 통근 엔진(역방향 CSA, backend/app/services/transit_router.py) vs Conveyal R5(r5py) 비교

같은 GTFS(수도권 2025.03), 같은 도착지(기본: 강남역 2호선)로 출발점 N곳의 소요시간을 나란히 계산해
차이가 큰 곳을 찾는다. → 우리 환승·걷기 규칙의 문제를 찾는 용도 (분석 문서: docs/study/R5_코드분석.md)

비교 방식 (두 엔진의 질문이 달라서 맞춰 줌)
  - 우리: "09:00까지 도착" 기준, 집을 늦게 나서는 경로의 소요시간 (처음 기다림 없음)
  - R5 : "07:30~08:30 사이 1분마다 출발" 각각의 소요시간 → 하위 1%(=거의 안 기다린 경우), 중앙값(50%)
  → 우리 값은 R5 p1 과 비슷해야 정상. R5 p50 - p1 은 "놓치면 얼마나 손해인지"(배차 영향)

실행 (r5py 전용 가상환경, commute-housing/tools/r5 에서):
    source .venv.nosync/bin/activate
    pip install numba            # 우리 엔진을 빠르게 돌리려고 (한 번만)
    python compare_r5.py                 # 기본 300곳
    python compare_r5.py --n 100         # 빨리 시험
    WALK_MODE=network python compare_r5.py --n 100   # 우리 엔진을 "실제 길 걷기"로 (walk_graph 필요)
결과: tools/r5/compare_result_{straight|network}.csv + 화면 요약
처음 실행 땐 R5가 도로 지도를 읽어 네트워크를 만드느라 10분 이상 걸릴 수 있다 (두 번째부터 캐시).
"""
import argparse
import datetime as dt
import glob
import os
import sys
import time

import numpy as np
import pandas as pd

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "../.."))
sys.path.insert(0, os.path.join(ROOT, "backend"))

from app.services import transit_router  # noqa: E402  (우리 엔진)

GTFS_ZIP = os.path.join(ROOT, "data/r5/capital_202503_gtfs.zip")
OSM_DIR = os.path.join(ROOT, "data/osm")
WALK_KMH = 4.5   # 우리 규칙 분당 75m = 시속 4.5km (두 엔진 걷는 속도를 맞춤)


def sample_origins(dest_lat, dest_lng, n, max_km, seed):
    """도착지 반경 max_km 안의 정류장 중 n곳을 고르고, 정류장에서 0~400m 떨어진 곳을 출발점(집)으로"""
    net = transit_router.load_network()
    d = transit_router.haversine_m(dest_lat, dest_lng, net["lat"], net["lon"])
    cand = np.flatnonzero((d > 1500) & (d < max_km * 1000))
    rng = np.random.default_rng(seed)
    pick = rng.choice(cand, size=min(n, len(cand)), replace=False)
    ang, r = rng.uniform(0, 2 * np.pi, len(pick)), rng.uniform(0, 400, len(pick))
    lat = net["lat"][pick] + r * np.cos(ang) / 111_320
    lng = net["lon"][pick] + r * np.sin(ang) / (111_320 * np.cos(np.radians(net["lat"][pick])))
    return pd.DataFrame({"id": [f"o{i}" for i in range(len(pick))], "lat": lat, "lng": lng,
                         "near_stop": net["stops"].stop_name.iloc[pick].to_numpy()})


def ours(origins, dest_lat, dest_lng, arrive_sec, max_min):
    t0 = time.time()
    res = transit_router.latest_departures(dest_lat, dest_lng, arrive_sec)
    m = transit_router.commute_minutes(res, origins["lat"], origins["lng"], max_min)
    print(f"  우리 엔진 ({res['engine']}, 걷기 {res['walk']}, 탑승 여유 {res.get('slack', 0)}초): "
          f"{time.time() - t0:.1f}초 (도착지 1번 계산으로 {len(origins)}곳 전부)")
    return m


def r5(origins, dest_lat, dest_lng, date, max_min):
    import geopandas as gpd
    import r5py
    from shapely.geometry import Point

    pbf = sorted(glob.glob(os.path.join(OSM_DIR, "*.osm.pbf")))
    if not pbf:
        sys.exit(f"도로 지도(.osm.pbf)가 없어요: {OSM_DIR}")
    if not os.path.exists(GTFS_ZIP):
        sys.exit(f"GTFS zip 이 없어요. backend 에서 python scripts/build_r5_gtfs_zip.py 먼저: {GTFS_ZIP}")
    t0 = time.time()
    network = r5py.TransportNetwork(pbf[0], [GTFS_ZIP])
    print(f"  R5 네트워크 준비: {time.time() - t0:.0f}초")

    o = gpd.GeoDataFrame(origins[["id"]], geometry=[Point(x, y) for x, y in zip(origins["lng"], origins["lat"])], crs="EPSG:4326")
    d = gpd.GeoDataFrame({"id": ["dest"]}, geometry=[Point(dest_lng, dest_lat)], crs="EPSG:4326")
    t0 = time.time()
    ttm = r5py.TravelTimeMatrix(
        network, origins=o, destinations=d,
        transport_modes=[r5py.TransportMode.TRANSIT, r5py.TransportMode.WALK],
        departure=dt.datetime.combine(date, dt.time(7, 30)),
        departure_time_window=dt.timedelta(hours=1),
        percentiles=[1, 50],
        max_time=dt.timedelta(minutes=max_min),
        speed_walking=WALK_KMH,
    )
    print(f"  R5 계산: {time.time() - t0:.0f}초 (출발점마다 따로 계산)")
    cols = [c for c in ttm.columns if c.startswith("travel_time")]
    out = ttm.set_index("from_id")[cols]
    out.columns = ["r5_p1", "r5_p50"] if len(cols) == 2 else cols
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dest", default="37.498103,127.028079", help="도착지 위도,경도 (기본 강남역 2호선)")
    ap.add_argument("--arrive", default="09:00")
    ap.add_argument("--date", default="2025-03-12", help="GTFS 기준 평일 (수요일)")
    ap.add_argument("--n", type=int, default=300)
    ap.add_argument("--max_km", type=float, default=20)
    ap.add_argument("--max_min", type=int, default=90)
    ap.add_argument("--seed", type=int, default=42)
    a = ap.parse_args()

    dest_lat, dest_lng = map(float, a.dest.split(","))
    hh, mm = map(int, a.arrive.split(":"))
    origins = sample_origins(dest_lat, dest_lng, a.n, a.max_km, a.seed)
    print(f"출발점 {len(origins)}곳 → 도착지 ({dest_lat}, {dest_lng}) {a.arrive} 도착 기준")

    origins["ours"] = ours(origins, dest_lat, dest_lng, hh * 3600 + mm * 60, a.max_min)
    r = r5(origins, dest_lat, dest_lng, dt.date.fromisoformat(a.date), a.max_min)
    df = origins.set_index("id").join(r)
    df["diff_p1"] = df["ours"] - df["r5_p1"]          # + 면 우리가 더 오래 걸린다고 봄
    df["wait_spread"] = df["r5_p50"] - df["r5_p1"]    # 놓쳤을 때 손해 (배차 영향)

    out = os.path.join(os.path.dirname(__file__), f"compare_result_{transit_router.ENGINE}_{transit_router.WALK_MODE}.csv")
    df.round(1).to_csv(out, encoding="utf-8-sig")
    both = df.dropna(subset=["ours", "r5_p1"])
    print("\n=== 요약 ===")
    print(f"둘 다 {a.max_min}분 안: {len(both)}곳 / 우리만: {int(df['ours'].notna().sum() - len(both))}곳 / "
          f"R5만: {int(df['r5_p1'].notna().sum() - len(both))}곳")
    if len(both):
        q = both["diff_p1"].abs()
        print(f"우리 - R5(p1) 차이: 평균 {both['diff_p1'].mean():+.1f}분, 절댓값 중앙값 {q.median():.1f}분, "
              f"5분 넘게 차이 {int((q > 5).sum())}곳")
        print(f"R5 p50 - p1 (놓치면 손해) 중앙값: {both['wait_spread'].median():.1f}분")
        print("\n차이 큰 10곳:")
        print(both.reindex(q.sort_values(ascending=False).index)[["near_stop", "ours", "r5_p1", "r5_p50", "diff_p1"]].head(10).round(1).to_string())
    print(f"\n전체 결과: {out}")


if __name__ == "__main__":
    main()
