"""
역방향 RAPTOR — "도착지에 몇 시까지 도착하려면, 각 정류장에서 늦어도 몇 시에 출발해야 하나"를
탑승 횟수(라운드)별로 한 번에 구한다. 기존 역방향 CSA(transit_router._scan)를 대체한다.

논문: Delling, Pajor, Werneck "Round-Based Public Transit Routing" (2012) — 3장 기본 RAPTOR
참고 구현: Conveyal R5 profile/FastRaptorWorker.java, RaptorState.java (docs/study/R5_코드분석.md 2장)
  R5 는 정방향(출발점 → 모든 곳), 우리는 역방향(모든 곳 → 도착지): 패턴을 뒤에서 앞으로 훑고,
  "가장 이른 도착" 대신 "가장 늦은 출발"을 최대화한다.

라운드 k = 차를 k번 타는 경로까지. 라운드마다 결과를 따로 남겨서 "환승 없이(1번) / 1번 환승(2번)..."을 바로 답한다.
한 라운드 = ① 패턴 훑기(타고 내리기) → ② 걸어서 갈아타기 1번 (R5 와 같이, 탄 뒤 걷기만 → 걷기 연쇄 없음)

탑승 여유(BOARD_SLACK_SEC): 차가 떠나기 이 시간 전까지 정류장에 와 있어야 한다 (R5 MINIMUM_BOARD_WAIT_SEC = 60).
  L(늦어도 출발 시각) 자체를 "차 출발 − 여유"로 둬서 첫 탑승·환승 모두에 똑같이 적용된다.

전처리: scripts/build_raptor_patterns.py → data/gtfs/capital_202503/raptor_patterns.npz
"""
import os
from functools import lru_cache

import numpy as np

try:
    from numba import njit
except ImportError:  # numba가 없으면 파이썬으로 (느림)
    def njit(*args, **kwargs):
        if args and callable(args[0]):
            return args[0]
        return lambda f: f

GTFS_DIR = os.path.join(os.path.dirname(__file__), "../../../data/gtfs/capital_202503")
NEG = -(10 ** 9)
EGRESS, BOARD, WALK = 2, 1, 3        # transit_router 와 같은 번호
MAX_RIDES = 6                        # 최대 탑승 횟수 (= 환승 5번)
BOARD_SLACK_SEC = int(os.getenv("BOARD_SLACK_SEC", "0"))


def available() -> bool:
    return os.path.exists(os.path.join(GTFS_DIR, "raptor_patterns.npz"))


@lru_cache(maxsize=1)
def load_patterns() -> dict:
    z = np.load(os.path.join(GTFS_DIR, "raptor_patterns.npz"))
    return {k: z[k] for k in z.files}


@njit(cache=True)
def _latest_row(arr, t0, n_rows, m, i, limit, fifo):
    """패턴 시각표에서 정류장 i 에 limit 이하로 도착하는 가장 늦은 운행(행). 없으면 -1"""
    if fifo:
        lo, hi = 0, n_rows          # 도착 시각이 행 순서대로 커짐 → 이분 탐색
        while lo < hi:
            mid = (lo + hi) // 2
            if arr[t0 + mid * m + i] <= limit:
                lo = mid + 1
            else:
                hi = mid
        return lo - 1
    best, best_t = -1, NEG
    for r in range(n_rows):
        a = arr[t0 + r * m + i]
        if a <= limit and a > best_t:
            best, best_t = r, a
    return best


@njit(cache=True)
def _round(p_stop_start, p_stops, p_trip_start, p_time_start, arr, dep, p_fifo, pat_ok,
           s_pat_start, s_pat, marked_prev, L_prev, A_prev, kind_prev,
           L, A, kind, b_pat, b_row, b_i, b_j, sk, k, egress, slack, updated):
    """한 라운드의 패턴 훑기. L/A/kind/b_* 는 이전 라운드 값을 복사해 둔 배열 (R5 minMergePrevious)"""
    n_pat = len(p_stop_start) - 1
    todo = np.zeros(n_pat, np.bool_)
    for s in range(len(marked_prev)):
        if marked_prev[s]:
            for q in range(s_pat_start[s], s_pat_start[s + 1]):
                p = s_pat[q]
                if pat_ok[p]:
                    todo[p] = True
    for p in range(n_pat):
        if not todo[p]:
            continue
        s0, m = p_stop_start[p], p_stop_start[p + 1] - p_stop_start[p]
        t0, n_rows = p_time_start[p], p_trip_start[p + 1] - p_trip_start[p]
        cur, cur_a, cur_j = -1, 0, -1
        for i in range(m - 1, -1, -1):              # 뒤에서 앞으로 (역방향)
            s = p_stops[s0 + i]
            # ① 지금 타고 있는 차를 여기서 탄다면 → 이 정류장의 '늦어도 출발'
            if cur >= 0:
                t = dep[t0 + cur * m + i] - slack
                if t > L[s]:
                    L[s] = t
                    A[s] = cur_a
                    kind[s] = BOARD
                    b_pat[s], b_row[s], b_i[s], b_j[s] = p, cur, i, cur_j
                    sk[s] = k
                    updated[s] = True
            # ② 여기서 내려서 이어갈 수 있다면 → 더 늦게 오는 차로 바꿔 탈 수 있는지
            if marked_prev[s] and L_prev[s] > NEG:
                r = _latest_row(arr, t0, n_rows, m, i, L_prev[s], p_fifo[p])
                if r >= 0 and (cur < 0 or arr[t0 + r * m + i] > arr[t0 + cur * m + i]):
                    cur, cur_j = r, i
                    cur_a = arr[t0 + r * m + i] + egress[s] if kind_prev[s] == EGRESS else A_prev[s]


@njit(cache=True)
def _transfers(fp_start, fp_to, fp_sec, updated, L, A, kind, w_to, sk, k, marked):
    """이번 라운드에 '타서' 좋아진 정류장 u 로 걸어올 수 있는 정류장 w 갱신 (걷기 1번)"""
    for u in range(len(updated)):
        if not updated[u]:
            continue
        marked[u] = True
        for j in range(fp_start[u], fp_start[u + 1]):
            w = fp_to[j]
            t = L[u] - fp_sec[j]
            if t > L[w]:
                L[w] = t
                A[w] = A[u]
                kind[w] = WALK
                w_to[w] = u
                sk[w] = k
                marked[w] = True


def latest_departures(net: dict, egress: np.ndarray, deadline_sec: int, modes: str = "all",
                      max_rides: int = MAX_RIDES, slack: int = BOARD_SLACK_SEC) -> dict:
    """역방향 RAPTOR. 반환은 transit_router.latest_departures 와 같은 키 + 라운드별 배열."""
    P = load_patterns()
    n = len(net["lat"])
    pat_ok = np.ones(len(P["p_rail"]), np.bool_)
    if modes == "rail":
        pat_ok = P["p_rail"].copy()
    elif modes == "bus":
        pat_ok = ~P["p_rail"]
    egress = egress.astype(np.int64)

    L = (deadline_sec - egress).astype(np.int64)
    L[egress >= 10 ** 7] = NEG
    A = np.full(n, deadline_sec, np.int64)
    kind = np.full(n, EGRESS, np.int64)
    b_pat, b_row, b_i, b_j, w_to = (np.full(n, -1, np.int64) for _ in range(5))
    sk = np.zeros(n, np.int64)          # 이 정류장 값이 정해진 라운드 (경로 복원용: 이전 라운드 값을 물려받은 경우 대비)
    marked = L > NEG
    rounds = [dict(L=L.copy(), A=A.copy(), kind=kind.copy(), b_pat=b_pat.copy(), b_row=b_row.copy(),
                   b_i=b_i.copy(), b_j=b_j.copy(), w_to=w_to.copy(), sk=sk.copy())]
    for k in range(1, max_rides + 1):
        prev = rounds[-1]
        updated = np.zeros(n, np.bool_)
        _round(P["p_stop_start"], P["p_stops"], P["p_trip_start"], P["p_time_start"], P["arr"], P["dep"],
               P["p_fifo"], pat_ok, P["s_pat_start"], P["s_pat"], marked, prev["L"], prev["A"], prev["kind"],
               L, A, kind, b_pat, b_row, b_i, b_j, sk, k, egress, slack, updated)
        marked = np.zeros(n, np.bool_)
        _transfers(net["fp_start"], net["fp_to"], net["fp_sec"], updated, L, A, kind, w_to, sk, k, marked)
        rounds.append(dict(L=L.copy(), A=A.copy(), kind=kind.copy(), b_pat=b_pat.copy(), b_row=b_row.copy(),
                           b_i=b_i.copy(), b_j=b_j.copy(), w_to=w_to.copy(), sk=sk.copy()))
        if not marked.any():
            break
    last = rounds[-1]
    return {"L": last["L"], "A": last["A"], "D": last["A"] - last["L"], "kind": last["kind"],
            "rounds": rounds, "engine": "raptor", "slack": slack}


def legs(res: dict, s: int, now: int, names, net: dict, pt, trip_path_fn, hhmmss, dur, k0=None):
    """정류장 s 에서 도착지까지 구간 목록. route_from 이 쓴다. k0 = 최대 탑승 횟수(라운드), 없으면 마지막 라운드."""
    P = load_patterns()
    rounds = res["rounds"]
    k = len(rounds) - 1 if k0 is None else min(k0, len(rounds) - 1)
    out = []
    for _ in range(4 * len(rounds) + 4):
        k = int(rounds[k]["sk"][s])           # 값이 실제로 정해진 라운드로 (물려받은 값이면 더 앞 라운드)
        R = rounds[k]
        kd = int(R["kind"][s])
        if kd == EGRESS:
            w = int(res["egress"][s])
            now += w
            out.append({"수단": "도보", "내용": "도착지까지 걷기", "걸린_시간": dur(w), "분": round(w / 60),
                        "도착": hhmmss(now), "좌표": [pt(net["lat"][s], net["lon"][s]), pt(*res["dest"])]})
            break
        if kd == WALK:
            nxt = int(R["w_to"][s])
            w = int(R["L"][nxt] - R["L"][s])          # L[s] = L[nxt] − 걷는 시간
            now += w
            out.append({"수단": "도보(환승)", "내용": f"{names[s]} → {names[nxt]}", "걸린_시간": dur(w),
                        "분": round(w / 60), "도착": hhmmss(now),
                        "좌표": [pt(net["lat"][s], net["lon"][s]), pt(net["lat"][nxt], net["lon"][nxt])]})
            s = nxt
            continue
        p, row, i, j = int(R["b_pat"][s]), int(R["b_row"][s]), int(R["b_i"][s]), int(R["b_j"][s])
        s0, m = int(P["p_stop_start"][p]), int(P["p_stop_start"][p + 1] - P["p_stop_start"][p])
        t0 = int(P["p_time_start"][p])
        tr = int(P["p_trips"][P["p_trip_start"][p] + row])
        d, a = int(P["dep"][t0 + row * m + i]), int(P["arr"][t0 + row * m + j])
        v = int(P["p_stops"][s0 + j])
        route = net["routes"].loc[net["trip_route"][tr]]
        out.append({"수단": "지하철" if route["route_type_std"] == "1" else "버스", "노선": route["route_short_name"],
                    "기다림": dur(d - now), "기다림_분": round((d - now) / 60),
                    "탑승": f"{names[s]} {hhmmss(d)}", "하차": f"{names[v]} {hhmmss(a)}",
                    "탑승_시간": dur(a - d), "분": round((a - d) / 60),
                    "좌표": [pt(net["lat"][x], net["lon"][x]) for x in P["p_stops"][s0 + i:s0 + j + 1]]})
        now, s, k = a, v, k - 1
    return out, now
