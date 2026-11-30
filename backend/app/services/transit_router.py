"""
도착지 기준 대중교통 통근 계산기 (단계 3).

"도착지에 몇 시까지 도착하려면, 각 정류장에서 늦어도 몇 시에 출발해야 하나"를
수도권 모든 정류장에 대해 한 번에 구한다. 시각표 기반 다익스트라의 한 종류인
역방향 CSA(Connection Scan Algorithm)를 쓴다.

  - 시각표: KTDB GTFS 2025년 3월 평일 1일 (data/gtfs/capital_202503/connections.npz)
  - 기다리는 시간: 시각표로 자동 반영 (규칙 없음)
  - 걷는 시간: R9 직선거리 ÷ 분당 75m (철도 환승은 GTFS 실제 환승 시간)
    WALK_MODE=network 이면 실제 길(OSM 보행 그래프) 거리 ÷ 분당 75m (app/services/walk_network.py, R5 참고)
  - 처음·마지막 도보: 거리 제한 없음 (R10). network 모드는 실제 길로 WALK_LIMIT_SEC 안
  - 중간 환승 도보: footpaths_r{반경}.npz (R10, 기본 1km) / network 모드는 footpaths_walk_r{반경}.npz
  - 평균 같은 통계를 만들지 않는다. 회차마다 실제 시각을 그대로 쓴다.

numba가 있으면 컴파일해서 빠르게, 없으면 같은 코드를 파이썬으로 돌린다.
"""
import os
from functools import lru_cache

import numpy as np
import pandas as pd

from app.core.ontology_rules import TRANSFER_WALK_RADIUS_M, WALK_M_PER_MIN

try:
    from numba import njit
except ImportError:  # numba가 없으면 그냥 파이썬으로 실행
    def njit(*args, **kwargs):
        if args and callable(args[0]):
            return args[0]
        return lambda f: f

GTFS_DIR = os.path.join(os.path.dirname(__file__), "../../../data/gtfs/capital_202503")
EARTH_R = 6_371_000.0
NEG = -(10 ** 9)

# 포인터 종류: 그 정류장의 "늦어도 출발 시각"이 어떻게 정해졌는지
EGRESS, BOARD, WALK = 2, 1, 3

# 걷기 방식: "network" 실제 길 (기본, 그래프 파일이 없으면 자동으로 직선) / "straight" 직선(예전 방식)
# R5 비교(docs/study/R5_코드분석.md 3차): 우리 − R5 p1 평균 +0.3분, 5분 넘는 차이 20곳 → 10곳
WALK_MODE = os.getenv("WALK_MODE", "network")
WALK_LIMIT_SEC = 60 * 60          # network 모드에서 처음·마지막 도보를 찾는 범위 (실제 길 60분 = 4.5km)


# 계산 엔진: "raptor" 역방향 RAPTOR (기본, 전처리 파일이 없으면 자동으로 CSA) / "csa" 역방향 CSA (예전 방식, 비교용)
# CSA 대비 검증 (2026-11-26, 강남역 9시, 출발점 100곳): 99곳이 1분 이내 같음, 1곳은 RAPTOR가 3.7분 더 좋은 경로를 찾음
ENGINE = os.getenv("ENGINE", "raptor")


def use_raptor() -> bool:
    if ENGINE != "raptor":
        return False
    from app.services import raptor
    return raptor.available()


def use_network_walk() -> bool:
    if WALK_MODE != "network":
        return False
    from app.services import walk_network
    return walk_network.available()


@lru_cache(maxsize=1)
def _stop_snap():
    """정류장 → (가까운 길 노드들 [n, k], 거기까지 직선 초 [n, k])"""
    from app.services import walk_network
    net = load_network()
    return walk_network.snap(net["lat"], net["lon"])


def _walk_from_point(lat: float, lon: float, limit_sec: int = WALK_LIMIT_SEC):
    """한 지점 → 모든 정류장까지 실제 길로 걷는 초 (못 가면 inf), 그리고 노드별 초 배열"""
    from app.services import walk_network
    dist = walk_network.from_point(lat, lon, limit_sec)
    sn, ss = _stop_snap()
    return walk_network.best_at(dist, sn, ss), dist


def haversine_m(lat1, lon1, lat2, lon2):
    p1, p2 = np.radians(lat1), np.radians(lat2)
    dp, dl = p2 - p1, np.radians(lon2 - lon1)
    h = np.sin(dp / 2) ** 2 + np.cos(p1) * np.cos(p2) * np.sin(dl / 2) ** 2
    return 2 * EARTH_R * np.arcsin(np.sqrt(h))


def walk_sec(dist_m):
    return np.rint(dist_m / WALK_M_PER_MIN * 60).astype(np.int64)


@lru_cache(maxsize=2)
def load_network(radius_m: int = TRANSFER_WALK_RADIUS_M):
    stops = pd.read_csv(os.path.join(GTFS_DIR, "stop_index.csv.gz"), dtype={"stop_id": str})
    c = np.load(os.path.join(GTFS_DIR, "connections.npz"))
    fp_walk = os.path.join(GTFS_DIR, f"footpaths_walk_r{radius_m}.npz")
    fp = np.load(fp_walk if use_network_walk() and os.path.exists(fp_walk)
                 else os.path.join(GTFS_DIR, f"footpaths_r{radius_m}.npz"))

    # 도보 연결을 정류장별로 찾기 쉽게 CSR 형태로 (from 기준 정렬되어 있음)
    n = len(stops)
    fp_start = np.zeros(n + 1, dtype=np.int64)
    np.add.at(fp_start, fp["from_idx"].astype(np.int64) + 1, 1)
    fp_start = np.cumsum(fp_start)

    trips = pd.read_csv(os.path.join(GTFS_DIR, "trip_index.csv.gz"), dtype=str)
    routes = pd.read_csv(os.path.join(GTFS_DIR, "routes.csv.gz"), dtype=str).set_index("route_id")
    trip_route = trips["route_id"].to_numpy()
    trip_is_rail = (routes.loc[trip_route, "route_type_std"].to_numpy() == "1")

    return {
        "trip_is_rail": trip_is_rail,
        "stops": stops,
        "lat": stops["stop_lat"].to_numpy(float),
        "lon": stops["stop_lon"].to_numpy(float),
        "dep_stop": c["dep_stop"], "arr_stop": c["arr_stop"],
        "dep_t": c["dep_t"].astype(np.int64), "arr_t": c["arr_t"].astype(np.int64),
        "trip": c["trip"],
        "fp_start": fp_start, "fp_to": fp["to_idx"], "fp_sec": fp["walk_sec"].astype(np.int64),
        "n_trips": len(trips), "trip_route": trip_route, "routes": routes,
    }


@njit(cache=True)
def _scan(dep_stop, arr_stop, dep_t, arr_t, trip, fp_start, fp_to, fp_sec,
          L, A, egress, kind, ptr, trip_ok, trip_exit, trip_arr, k_start, k_end, allowed):
    """역방향 CSA. 연결은 도착 시각 내림차순, [k_start, k_end)가 도착 시각 범위 안의 연결.
    allowed[회차] = 이번 계산에서 탈 수 있는 회차인지 (지하철만/버스만 비교용).
    A[정류장] = L[정류장]에 출발하는 그 경로로 실제 도착지에 도착하는 시각."""
    for k in range(k_start, k_end):
        tr = trip[k]
        if not allowed[tr]:
            continue
        u = dep_stop[k]
        v = arr_stop[k]
        if not trip_ok[tr]:
            if arr_t[k] <= L[v]:          # v에서 내려도 제시간에 도착 가능
                trip_ok[tr] = True
                trip_exit[tr] = k
                if kind[v] == 2:              # 내려서 바로 도착지로 걸어감 (기다림 없음)
                    trip_arr[tr] = arr_t[k] + egress[v]
                else:                         # 내린 뒤 v의 다음 경로를 이어 탐 (기다림은 그 경로에 포함)
                    trip_arr[tr] = A[v]
            else:
                continue
        d = dep_t[k]
        if d > L[u]:                      # u에서 이 차를 타는 게 지금까지보다 늦게 출발해도 됨
            L[u] = d
            A[u] = trip_arr[tr]
            kind[u] = 1
            ptr[u] = k
            for j in range(fp_start[u], fp_start[u + 1]):   # u로 걸어올 수 있는 정류장들
                w = fp_to[j]
                t = d - fp_sec[j]
                if t > L[w]:
                    L[w] = t
                    A[w] = trip_arr[tr]
                    kind[w] = 3
                    ptr[w] = u


def latest_departures(dest_lat: float, dest_lon: float, deadline_sec: int,
                      budget_sec: int = 3 * 3600, radius_m: int = TRANSFER_WALK_RADIUS_M,
                      modes: str = "all"):
    """
    도착지·도착 시각 → 모든 정류장의 '늦어도 출발 시각'(L)과 경로 포인터.
    modes: "all" 지하철+버스 / "rail" 지하철만 / "bus" 버스만
    """
    net = load_network(radius_m)
    if modes == "rail":
        allowed = net["trip_is_rail"]
    elif modes == "bus":
        allowed = ~net["trip_is_rail"]
    else:
        allowed = np.ones(net["n_trips"], dtype=np.bool_)
    n = len(net["lat"])
    network = use_network_walk()
    if network:   # 정류장 → 도착지를 실제 길로 (범위 밖이면 걸어서는 못 가는 것으로)
        w, _ = _walk_from_point(dest_lat, dest_lon)
        egress = np.where(np.isfinite(w), np.rint(w), 10 ** 7).astype(np.int64)
    else:
        egress = walk_sec(haversine_m(net["lat"], net["lon"], dest_lat, dest_lon))
    common = {"dest": (dest_lat, dest_lon), "deadline": deadline_sec, "net": net,
              "walk": "network" if network else "straight", "egress": egress}
    if use_raptor():              # 역방향 RAPTOR (app/services/raptor.py) — 라운드(탑승 횟수)별 결과 포함
        from app.services import raptor
        res = raptor.latest_departures(net, egress, deadline_sec, modes)
        res.update(common)
        return res
    L = (deadline_sec - egress).astype(np.int64)   # 정류장에서 도착지까지 걸어가는 경우 (제한 없음)
    A = np.full(n, deadline_sec, dtype=np.int64)    # 걸어서 바로 가면 L에 출발해 마감 시각에 도착
    kind = np.full(n, EGRESS, dtype=np.int64)
    ptr = np.full(n, -1, dtype=np.int64)
    trip_ok = np.zeros(net["n_trips"], dtype=np.bool_)
    trip_exit = np.full(net["n_trips"], -1, dtype=np.int64)
    trip_arr = np.zeros(net["n_trips"], dtype=np.int64)
    # 도착 시각이 [deadline - budget, deadline]인 연결만 훑는다 (배열은 도착 시각 내림차순)
    neg_arr = -net["arr_t"]
    k_start = int(np.searchsorted(neg_arr, -deadline_sec, side="left"))
    k_end = int(np.searchsorted(neg_arr, -(deadline_sec - budget_sec), side="right"))
    _scan(net["dep_stop"], net["arr_stop"], net["dep_t"], net["arr_t"], net["trip"],
          net["fp_start"], net["fp_to"], net["fp_sec"],
          L, A, egress, kind, ptr, trip_ok, trip_exit, trip_arr, k_start, k_end, allowed)
    return {"L": L, "A": A, "D": A - L, "kind": kind, "ptr": ptr, "trip_exit": trip_exit,
            "engine": "csa", **common}


def _network_minutes(res: dict, lats, lons, max_minutes: int) -> np.ndarray:
    """network 모드: 정류장들(D[s])과 도착지(0)에서 동시에 길을 따라 거꾸로 퍼뜨려 모든 길 노드의 소요시간을 구하고,
    집은 가장 가까운 노드 값 + 붙이는 거리. 다익스트라 1번이면 집이 몇 만 채여도 같다 (R5 PerTargetPropagater 생각)."""
    from app.services import walk_network
    budget = max_minutes * 60
    key = ("_node_time", budget)
    if key not in res:                     # 같은 검색에서 지도 칸·매물 계산이 공유
        sn, ss = _stop_snap()
        useful = np.nonzero(res["D"] <= budget)[0]
        dn, ds = walk_network.snap([res["dest"][0]], [res["dest"][1]])
        seeds = np.concatenate([sn[useful].ravel(), dn.ravel()])
        vals = np.concatenate([(res["D"][useful][:, None] + ss[useful]).ravel(), ds.ravel()])
        ok = np.isfinite(vals)
        res[key] = walk_network.spread(seeds[ok], vals[ok], budget)
    node, s = walk_network.snap(lats, lons)
    minutes = walk_network.best_at(res[key], node, s) / 60.0
    minutes[~(minutes <= max_minutes)] = np.nan
    return minutes


def commute_minutes(res: dict, lats, lons, max_minutes: int, chunk: int = 500) -> np.ndarray:
    """
    여러 지점(집 좌표)에서 도착지까지 실제 이동 소요시간(분). max_minutes를 넘으면 NaN.
    소요시간 = 집에서 출발 ~ 도착지 도착 (걷기·기다림·환승·탑승 포함, 도착 후 남는 시간은 제외)
      정류장 s를 거치면: 집→s 도보 + D[s]   (D[s] = s에서 늦어도 출발하는 경로의 도착 - 출발)
      정류장 중 가장 짧은 값, 또는 도착지까지 바로 걷기  ← 처음 도보 제한 없음 (R10)
    """
    if res.get("walk") == "network":
        return _network_minutes(res, lats, lons, max_minutes)
    net = res["net"]
    lats, lons = np.asarray(lats, float), np.asarray(lons, float)
    budget = max_minutes * 60
    # 정류장에서 출발해도 이미 시간 초과인 정류장은 볼 필요 없음
    useful = np.nonzero(res["D"] <= budget)[0]
    s_lat, s_lon, s_D = net["lat"][useful], net["lon"][useful], res["D"][useful]

    best = walk_sec(haversine_m(lats, lons, *res["dest"])).astype(np.float64)   # 바로 걷기
    if len(useful):
        # 수도권 범위에서는 평면 근사 거리로 충분히 정확하다 (구면 거리와 차이 0.1% 미만). 계산을 빠르게 하려고 float32
        lat0 = np.radians(s_lat.mean())
        ky, kx = 110_574.0, 111_320.0 * np.cos(lat0)
        sy = (s_lat * ky).astype(np.float32)
        sx = (s_lon * kx).astype(np.float32)
        sD = s_D.astype(np.float32)
        sec_per_m = np.float32(60.0 / WALK_M_PER_MIN)
        py_all = (lats * ky).astype(np.float32)
        px_all = (lons * kx).astype(np.float32)
        for i in range(0, len(lats), chunk):
            py, px = py_all[i:i + chunk, None], px_all[i:i + chunk, None]
            dist = np.sqrt((py - sy[None, :]) ** 2 + (px - sx[None, :]) ** 2)
            tot = sD[None, :] + dist * sec_per_m
            best[i:i + chunk] = np.minimum(best[i:i + chunk], tot.min(axis=1))
    minutes = best / 60.0
    minutes[minutes > max_minutes] = np.nan
    return minutes


def reachable_area_geojson(res: dict, max_minutes: int, cell_m: int = 500) -> dict:
    """
    지도에 그릴 도달 가능 영역. 격자(기본 500m) 칸의 가운데 지점이 max_minutes 안이면 그 칸을 포함한다.
    매끄러운 경계선으로 다듬지 않은 실제 계산 결과 그대로다.
    """
    net = res["net"]
    budget = max_minutes * 60
    useful = res["D"] <= budget
    if not useful.any():
        return {"type": "MultiPolygon", "coordinates": []}
    # 남은 시간만큼 걸어갈 수 있는 범위까지 포함해 격자 범위를 잡는다
    reach_m = (budget - res["D"][useful]) / 60.0 * WALK_M_PER_MIN
    lat_c = np.radians(net["lat"][useful].mean())
    dlat = cell_m / 111_320.0
    dlon = cell_m / (111_320.0 * np.cos(lat_c))
    pad_lat = reach_m.max() / 111_320.0
    pad_lon = reach_m.max() / (111_320.0 * np.cos(lat_c))
    lat0, lat1 = net["lat"][useful].min() - pad_lat, net["lat"][useful].max() + pad_lat
    lon0, lon1 = net["lon"][useful].min() - pad_lon, net["lon"][useful].max() + pad_lon
    glat = np.arange(lat0, lat1, dlat) + dlat / 2
    glon = np.arange(lon0, lon1, dlon) + dlon / 2
    LA, LO = np.meshgrid(glat, glon, indexing="ij")
    mins = commute_minutes(res, LA.ravel(), LO.ravel(), max_minutes)
    ok = ~np.isnan(mins)
    polys = []
    for la, lo in zip(LA.ravel()[ok], LO.ravel()[ok]):
        a, b = la - dlat / 2, la + dlat / 2
        c, d = lo - dlon / 2, lo + dlon / 2
        polys.append([[[c, a], [d, a], [d, b], [c, b], [c, a]]])
    return {"type": "MultiPolygon", "coordinates": polys}


def hhmm(sec: int) -> str:
    sec = int(sec)
    return f"{sec // 3600:02d}:{sec % 3600 // 60:02d}"


def dur(sec: int) -> str:
    sec = int(sec)
    m, s = divmod(sec, 60)
    return f"{m}분 {s}초" if m else f"{s}초"


def hhmmss(sec: int) -> str:
    sec = int(sec)
    return f"{sec // 3600:02d}:{sec % 3600 // 60:02d}:{sec % 60:02d}"


def _footpath_sec(net, a: int, b: int) -> int:
    lo, hi = net["fp_start"][a], net["fp_start"][a + 1]
    hit = np.nonzero(net["fp_to"][lo:hi] == b)[0]
    return int(net["fp_sec"][lo + hit[0]])


def _pt(lat, lon) -> list:
    return [round(float(lat), 6), round(float(lon), 6)]


def _trip_path(net: dict, tr: int, dep: int, arr: int) -> list:
    """같은 차량(trip)이 탑승~하차 사이에 지나간 정류장 좌표 [[위도, 경도], ...] — 지도에 선으로 그리는 용도.
    GTFS에 도로 모양(shapes)이 없어서 정류장을 순서대로 잇는다."""
    idx = np.nonzero((net["trip"] == tr) & (net["dep_t"] >= dep) & (net["arr_t"] <= arr))[0]
    if not len(idx):
        return []
    idx = idx[np.argsort(net["dep_t"][idx], kind="stable")]
    stops = list(net["dep_stop"][idx]) + [net["arr_stop"][idx[-1]]]
    return [_pt(net["lat"][x], net["lon"][x]) for x in stops]


def route_from(res: dict, origin_lat: float, origin_lon: float, max_legs: int = 30, rides: int | None = None) -> dict:
    """
    출발지(좌표)에서 도착지까지 경로 + 구간별 시간.
    commute_minutes와 같은 기준으로 고른다: 소요시간(집→정류장 도보 + D[정류장])이 가장 짧은 정류장.
    구간마다 걸리는 시간, 정류장에 도착한 시각, 기다린 시간을 같이 보여준다.
    """
    net = res["net"]
    names = net["stops"].stop_name
    L, kind, ptr, trip_exit = res["L"], res["kind"], res.get("ptr"), res.get("trip_exit")
    network = res.get("walk") == "network"
    if network:   # 집 → 정류장, 집 → 도착지 모두 실제 길로
        from app.services import walk_network
        access_f, dist = _walk_from_point(origin_lat, origin_lon)
        access = np.where(np.isfinite(access_f), np.rint(access_f), 10 ** 7).astype(np.int64)
        dn, ds = walk_network.snap([res["dest"][0]], [res["dest"][1]])
        dw = walk_network.best_at(dist, dn, ds)[0]
        direct_walk = int(round(dw)) if np.isfinite(dw) else 10 ** 7
    else:
        access = walk_sec(haversine_m(net["lat"], net["lon"], origin_lat, origin_lon))
        direct_walk = int(walk_sec(haversine_m(origin_lat, origin_lon, *res["dest"])))
    D = res["D"]
    if rides is not None and res.get("engine") == "raptor":   # 차를 rides 번까지만 타는 경로 (RAPTOR 라운드 결과)
        R = res["rounds"][min(rides, len(res["rounds"]) - 1)]
        L, D = R["L"], R["A"] - R["L"]
    total = D + access
    s = int(np.argmin(total))

    if direct_walk <= total[s]:
        depart = res["deadline"] - direct_walk
        return {"출발": hhmm(depart), "도착": hhmm(res["deadline"]), "소요_분": -(-direct_walk // 60),
                "경로": [{"수단": "도보", "내용": "도착지까지 걸어가기", "걸린_시간": dur(direct_walk),
                          "분": round(direct_walk / 60),
                          "좌표": [_pt(origin_lat, origin_lon), _pt(*res["dest"])]}]}

    depart = int(L[s] - access[s])
    now = depart + int(access[s])          # 첫 정류장에 도착한 시각
    legs = [{"수단": "도보", "내용": f"{names[s]}까지 걷기", "걸린_시간": dur(access[s]),
             "분": round(int(access[s]) / 60), "도착": hhmmss(now),
             "좌표": [_pt(origin_lat, origin_lon), _pt(net["lat"][s], net["lon"][s])]}]
    if res.get("engine") == "raptor":
        from app.services import raptor
        more, now = raptor.legs(res, s, now, names, net, _pt, _trip_path, hhmmss, dur, k0=rides)
        legs += more
        return {"출발": hhmm(depart), "도착": hhmm(now), "소요_분": -(-(now - depart) // 60), "경로": legs}
    for _ in range(max_legs):
        if kind[s] == EGRESS:
            w = int(res["egress"][s]) if network else int(walk_sec(haversine_m(net["lat"][s], net["lon"][s], *res["dest"])))
            now += w
            legs.append({"수단": "도보", "내용": "도착지까지 걷기", "걸린_시간": dur(w),
                         "분": round(w / 60), "도착": hhmmss(now),
                         "좌표": [_pt(net["lat"][s], net["lon"][s]), _pt(*res["dest"])]})
            break
        if kind[s] == WALK:
            nxt = int(ptr[s])
            w = _footpath_sec(net, s, nxt)
            now += w
            legs.append({"수단": "도보(환승)", "내용": f"{names[s]} → {names[nxt]}",
                         "걸린_시간": dur(w), "분": round(w / 60), "도착": hhmmss(now),
                         "좌표": [_pt(net["lat"][s], net["lon"][s]), _pt(net["lat"][nxt], net["lon"][nxt])]})
            s = nxt
            continue
        k = int(ptr[s])
        tr = int(net["trip"][k])
        exit_k = int(trip_exit[tr])
        route = net["routes"].loc[net["trip_route"][tr]]
        v = int(net["arr_stop"][exit_k])
        dep, arr = int(net["dep_t"][k]), int(net["arr_t"][exit_k])
        legs.append({
            "수단": "지하철" if route["route_type_std"] == "1" else "버스",
            "노선": route["route_short_name"],
            "기다림": dur(dep - now),
            "기다림_분": round((dep - now) / 60),
            "탑승": f"{names[s]} {hhmmss(dep)}",
            "하차": f"{names[v]} {hhmmss(arr)}",
            "탑승_시간": dur(arr - dep),
            "분": round((arr - dep) / 60),
            "좌표": _trip_path(net, tr, dep, arr),
        })
        now = arr
        s = v
    return {"출발": hhmm(depart), "도착": hhmm(now), "소요_분": -(-(now - depart) // 60), "경로": legs}   # 목록과 같이 올림
