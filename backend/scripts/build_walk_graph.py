"""
OpenStreetMap(.osm.pbf) → 수도권 보행 그래프 (data/walk/walk_graph.npz)

걸을 수 있는 길만 고른다 (R5·OpenTripPlanner 와 비슷한 기준):
  포함: 보도·골목·계단·생활도로·일반 도로 (footway, path, pedestrian, steps, residential, service, primary ...)
  제외: 고속도로(motorway), 자동차전용도로(motorroad=yes), 공사 중·계획 도로, 걷기 금지(foot=no), 사유지(access=private)
일방통행은 걷는 사람에겐 상관없으니 양방향으로 만든다.
떨어진 작은 조각(섬·단지 안 고립된 길)은 버리고 가장 큰 덩어리만 남긴다 → 집이 엉뚱한 조각에 붙는 것 방지.

필요: pip install osmium   (백엔드 가상환경, 스크립트용)
입력: data/osm/capital.osm.pbf 가 있으면 그것(수도권만 자른 것), 없으면 data/osm/ 의 다른 .osm.pbf 를 읽으며 수도권 범위만 남김
실행 (backend 에서):  python scripts/build_walk_graph.py
"""
import glob
import os
import sys
import time
from array import array

import numpy as np

OSM_DIR = os.path.join(os.path.dirname(__file__), "../../data/osm")
OUT_DIR = os.path.join(os.path.dirname(__file__), "../../data/walk")
BBOX = (126.30, 36.85, 127.85, 38.25)   # 수도권 (서, 남, 동, 북) — GTFS 정류장 범위 (먼 섬 제외)

WALKABLE = {
    "footway", "path", "pedestrian", "steps", "living_street", "residential", "service", "unclassified",
    "track", "corridor", "cycleway",
    "tertiary", "tertiary_link", "secondary", "secondary_link", "primary", "primary_link", "trunk", "trunk_link",
    "road",
}
NO_ACCESS = {"no", "private"}
FOOT_OK = {"yes", "designated", "permissive"}


def inside(lon, lat):
    return BBOX[0] <= lon <= BBOX[2] and BBOX[1] <= lat <= BBOX[3]


def read_pbf(path):
    import osmium

    ids, lats, lons = array("q"), array("d"), array("d")
    eu, ev = array("q"), array("q")
    stat = {"ways": 0}

    class H(osmium.SimpleHandler):
        def way(self, w):
            t = w.tags
            hw = t.get("highway")
            if hw not in WALKABLE:
                return
            foot = t.get("foot")
            if foot == "no" or t.get("motorroad") == "yes":
                return
            if t.get("access") in NO_ACCESS and foot not in FOOT_OK:
                return
            pts = [(n.ref, n.location.lat, n.location.lon) for n in w.nodes if n.location.valid()]
            if len(pts) < 2 or not any(inside(lo, la) for _, la, lo in pts):
                return
            stat["ways"] += 1
            for ref, la, lo in pts:
                ids.append(ref); lats.append(la); lons.append(lo)
            for (a, _, _), (b, _, _) in zip(pts, pts[1:]):
                if a != b:
                    eu.append(a); ev.append(b)

    H().apply_file(path, locations=True, idx="flex_mem")
    return (np.frombuffer(ids, np.int64), np.frombuffer(lats), np.frombuffer(lons),
            np.frombuffer(eu, np.int64), np.frombuffer(ev, np.int64), stat["ways"])


def haversine_m(lat1, lon1, lat2, lon2):
    p1, p2 = np.radians(lat1), np.radians(lat2)
    dp, dl = p2 - p1, np.radians(lon2 - lon1)
    h = np.sin(dp / 2) ** 2 + np.cos(p1) * np.cos(p2) * np.sin(dl / 2) ** 2
    return 2 * 6_371_000.0 * np.arcsin(np.sqrt(h))


def main():
    from scipy.sparse import coo_matrix
    from scipy.sparse.csgraph import connected_components

    capital = os.path.join(OSM_DIR, "capital.osm.pbf")
    files = [capital] if os.path.exists(capital) else sorted(glob.glob(os.path.join(OSM_DIR, "*.osm.pbf")))
    if not files:
        sys.exit(f".osm.pbf 가 없어요: {OSM_DIR}")
    t0 = time.time()
    print(f"[1/4] 읽는 중: {os.path.basename(files[0])} (몇 분 걸려요)")
    ids, lats, lons, eu, ev, n_ways = read_pbf(files[0])
    print(f"      길 {n_ways:,}개, {time.time() - t0:.0f}초")

    print("[2/4] 노드 번호 정리")
    uniq, first = np.unique(ids, return_index=True)
    lat, lon = lats[first], lons[first]
    u, v = np.searchsorted(uniq, eu), np.searchsorted(uniq, ev)
    n = len(uniq)

    print("[3/4] 가장 큰 덩어리만 남기기")
    adj = coo_matrix((np.ones(len(u), np.int8), (u, v)), shape=(n, n))
    n_comp, label = connected_components(adj, directed=False)
    big = np.bincount(label).argmax()
    keep = label == big
    new_id = np.full(n, -1, np.int64)
    new_id[keep] = np.arange(keep.sum())
    m = keep[u] & keep[v]
    u, v = new_id[u[m]], new_id[v[m]]
    lat, lon = lat[keep], lon[keep]
    print(f"      덩어리 {n_comp:,}개 중 가장 큰 것: 노드 {keep.sum():,}/{n:,}")

    print("[4/4] 길이 계산 + 양방향 CSR 저장")
    a = np.concatenate([u, v]); b = np.concatenate([v, u])
    length = haversine_m(lat[a], lon[a], lat[b], lon[b]).astype(np.float32)
    order = np.lexsort((b, a))
    a, b, length = a[order], b[order], length[order]
    dup = np.r_[False, (a[1:] == a[:-1]) & (b[1:] == b[:-1])]       # 같은 두 점 사이 중복 선 제거
    a, b, length = a[~dup], b[~dup], length[~dup]
    indptr = np.zeros(len(lat) + 1, np.int64)
    np.add.at(indptr, a + 1, 1)
    indptr = np.cumsum(indptr)

    os.makedirs(OUT_DIR, exist_ok=True)
    out = os.path.join(OUT_DIR, "walk_graph.npz")
    np.savez_compressed(out, lat=lat, lon=lon, indptr=indptr, indices=b.astype(np.int32), length_m=length)
    print(f"완료: 노드 {len(lat):,}, 선 {len(b) // 2:,}(양방향 {len(b):,}), 총 길이 {length.sum() / 2 / 1000:,.0f}km, "
          f"{os.path.getsize(out) / 1e6:.0f}MB, {time.time() - t0:.0f}초")


if __name__ == "__main__":
    main()
