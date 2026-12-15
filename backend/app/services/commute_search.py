"""
도착지 기준 통근 검색 (큰 그림 1단계: 계산기를 서비스에 연결).

예전: 주소 → ODsay 등시선(현재는 원 모양 mock) → 그 안의 매물
지금: 도착지 주소 + 도착 시각 → 우리 계산기(transit_router)로 수도권 정류장 전체 계산
      → 매물마다 실제 통근 시간을 구해 N분 안의 매물만 반환 + 지도용 도달 영역

통근 시간(commute_min) = 집에서 출발 ~ 도착지 도착까지 실제 이동 소요시간 (걷기·기다림·환승·탑승 포함).
계산 기준 시각은 도착 09:00 고정(화면에서 받지 않음). 출발 시각 필터는 나중에 프로필 검색으로.
"""
import time
import uuid
from typing import Optional

import numpy as np

from app.db.database import get_pool
from app.services.geocode import geocode_address
from app.services import transit_router

# 화면의 이동 수단 선택값 → 계산기 modes (2: 지하철+버스, 3: 버스만, 4: 지하철만)
METHOD_TO_MODES = {2: "all", 3: "bus", 4: "rail"}


def parse_hhmm(text: str) -> int:
    h, m = text.split(":")
    return int(h) * 3600 + int(m) * 60


# 최근 계산 결과 몇 개를 보관 → 지도에서 매물 경로를 볼 때 같은 계산(약 3초)을 다시 하지 않음
_CACHE: dict = {}
_CACHE_MAX = 8      # 도착지 1곳당 전체·지하철만·버스만 3개까지 쓰므로


def _departures(dest_lat: float, dest_lon: float, deadline: int, modes: str) -> dict:
    key = (round(dest_lat, 6), round(dest_lon, 6), deadline, modes)
    if key not in _CACHE:
        if len(_CACHE) >= _CACHE_MAX:
            _CACHE.pop(next(iter(_CACHE)))      # 가장 오래된 것 제거
        _CACHE[key] = transit_router.latest_departures(dest_lat, dest_lon, deadline, modes=modes)
    return _CACHE[key]


def route_for(home_lat: float, home_lon: float, dest_lat: float, dest_lon: float,
              search_method: int = 2, arrive_by: str = "09:00") -> dict:
    """매물(집) → 도착지 경로. 통근 검색과 같은 계산 결과를 쓰므로 목록의 통근 시간과 일치한다."""
    res = _departures(dest_lat, dest_lon, parse_hhmm(arrive_by), METHOD_TO_MODES.get(search_method, "all"))
    return transit_router.route_from(res, home_lat, home_lon)


def _summary(name: str, r: dict) -> dict:
    rides = [l for l in r["경로"] if l["수단"] in ("지하철", "버스")]
    walk = sum(l["분"] for l in r["경로"] if l["수단"].startswith("도보"))
    return {"이름": name, "소요_분": r["소요_분"], "탑승_횟수": len(rides), "도보_분": walk,
            "노선": [l.get("노선") for l in rides], "수단": sorted({l["수단"] for l in rides}), "경로": r}


# 보여줄 가치가 없는 선택지 거르기: 가장 빠른 것보다 너무 오래 걸리거나, 너무 많이 걷는 경로
OPTION_MAX_EXTRA_MIN = 25
OPTION_MAX_WALK_MIN = 30


def route_options(home_lat: float, home_lon: float, dest_lat: float, dest_lon: float,
                  search_method: int = 2, arrive_by: str = "09:00") -> dict:
    """
    매물 → 도착지 '가는 방법' 여러 개 (모든 방법을 보여주며 선택권을 주기 — 서비스 목표).

    1) 탑승 횟수별 (시간 × 환승 횟수의 파레토 집합):
       RAPTOR 라운드 k = 차를 k번까지 타는 가장 빠른 경로. 더 적게 타는데 시간도 같거나 짧은 경로가 있으면 뺀다.
       → McRAPTOR 를 '시간·환승' 두 기준으로 돌린 결과와 같다 (Delling 외 2012, 4장).
    2) 지하철만 / 버스만: 탈것을 제한한 RAPTOR 를 따로 돌려, 위에 없던 경로면 추가.
    (덜 걷기 같은 세 번째 기준은 McRAPTOR 라벨 묶음이 필요 — 다음 단계)
    """
    deadline = parse_hhmm(arrive_by)
    modes = METHOD_TO_MODES.get(search_method, "all")
    res = _departures(dest_lat, dest_lon, deadline, modes)
    opts, seen, best = [], set(), 10 ** 9
    n_rounds = len(res.get("rounds", [None, None])) - 1
    for k in range(1, max(n_rounds, 1) + 1):
        r = transit_router.route_from(res, home_lat, home_lon, rides=k if n_rounds else None)
        sig = tuple(l.get("노선") for l in r["경로"] if "노선" in l)
        if r["소요_분"] < best and sig not in seen:
            best = r["소요_분"]
            seen.add(sig)
            opts.append(_summary("", r))
    for o in opts:
        o["이름"] = "걸어서" if o["탑승_횟수"] == 0 else ("한 번에" if o["탑승_횟수"] == 1 else f"환승 {o['탑승_횟수'] - 1}번")
    if opts:
        opts[-1]["이름"] = f"가장 빠름 · {opts[-1]['이름']}"
        opts.insert(0, opts.pop())        # 가장 빠른 것을 맨 앞에

    if modes == "all":
        for m, name, kind in (("rail", "지하철만", "지하철"), ("bus", "버스만", "버스")):
            if any(o["수단"] == [kind] for o in opts):      # 이미 그 탈것만 타는 선택지가 있으면 생략
                continue
            r = transit_router.route_from(_departures(dest_lat, dest_lon, deadline, m), home_lat, home_lon)
            sig = tuple(l.get("노선") for l in r["경로"] if "노선" in l)
            if sig and sig not in seen:
                seen.add(sig)
                opts.append(_summary(name, r))
    if opts:
        fastest = opts[0]["소요_분"]
        opts = [opts[0]] + [o for o in opts[1:] if o["소요_분"] <= fastest + OPTION_MAX_EXTRA_MIN
                            and o["도보_분"] <= OPTION_MAX_WALK_MIN]
    return {"기준": f"평일 {arrive_by} 도착", "방법": opts}


async def search_reachable(
    address: str,
    search_time: int,
    search_method: int = 2,
    arrive_by: str = "09:00",
    contract_type: Optional[str] = None,
    max_deposit: Optional[int] = None,
    max_monthly_rent: Optional[int] = None,
    limit: int = 50,
    extra: Optional[dict] = None,
) -> dict:
    """extra: 추가 필터 (모두 선택) — house_type('다세대'|'연립'), min_area/max_area(㎡), min_build_year,
    min_floor(층), deal_months(데이터의 가장 최근 계약일 기준 최근 N개월)"""
    # 단계별 걸린 시간(ms) — 응답의 timing 으로 돌려준다 (느린 단계를 숫자로 찾으려고)
    timing, t = {}, time.perf_counter()

    def lap(name):
        nonlocal t
        now = time.perf_counter()
        timing[name] = round((now - t) * 1000)
        t = now

    coords = await geocode_address(address)
    dest_lat, dest_lon = coords["y"], coords["x"]
    deadline = parse_hhmm(arrive_by)
    lap("주소")

    res = _departures(dest_lat, dest_lon, deadline, METHOD_TO_MODES.get(search_method, "all"))
    lap("통근_계산")
    geojson = transit_router.reachable_area_geojson(res, search_time)
    lap("영역_지도")

    # 전체를 받아서(limit 없이) ① 동네 요약 ② 동별 목록 보관 ③ 가까운 limit 건만 응답
    # ★ 2026-12 속도: 가벼운 칸만 받고(_light_within), 화면에 보낼 limit 건만 나중에 전체 칸(_full_rows). 측정은 _light_within 설명
    total, hits = await _light_within(res, search_time, contract_type, max_deposit, max_monthly_rent, extra or {},
                                      _bbox(geojson), timing)
    t = time.perf_counter()
    properties = await _full_rows(hits[:limit])
    areas, by_dong = _area_summary(hits)
    search_id = _remember_search(by_dong)
    lap("동네_요약")

    return {
        "query": {
            "address": address,
            "resolved_address": coords["address"],
            "search_time": search_time,
            "search_method": search_method,
            "arrive_by": arrive_by,
            "contract_type": contract_type,
            "max_deposit_man_won": max_deposit,
            "max_monthly_rent_man_won": max_monthly_rent,
            "extra": extra or {},
        },
        # 화면 코드가 이 이름을 쓰고 있어서 그대로 둔다. 의미는 "도착지(회사) 좌표"
        "departure": {"x": dest_lon, "y": dest_lat},
        "geojson": geojson,
        "properties": {"total": total, "returned": len(properties), "items": properties},   # total = 조건에 맞는 전체, items는 limit까지
        "search_id": search_id,    # 동별 목록을 더 받을 때 쓰는 번호 (GET /search/reachable-area/dong)
        "areas": areas,            # 조건에 맞는 '전체' 거래의 시군구 → 행정동 요약 (목록의 동네 목록)
        "timing": timing,          # 단계별 ms (주소 · 통근_계산 · 영역_지도 · DB_조회(+DB_행_수) · 매물_통근 · 동네_요약)
    }


# ── 동네 요약 + 동별 목록 보관 ─────────────────────────────────────────────
# ★ 왜: 응답에는 통근 짧은 순 limit(200)건만 실어서, 목록이 그 200건이 속한 동 1~2개만 보였다
#   ("몰라서 놓치던 동네를 보여 준다"는 목적과 반대). 통근 계산은 이미 전체에 대해 하므로,
#   전체를 동별로 '요약'해 보내고, 동을 펼칠 때 그 동 거래만 따로 받게 한다.
_SEARCHES: dict = {}       # search_id → {동 코드: (거래 id 배열, 통근 분 배열)}  — 통근 짧은 순
_SEARCHES_MAX = 8          # 최근 검색 8개만 (id·분만 numpy 로 보관해 한 검색에 수 MB)


def _area_summary(hits: list[dict]) -> tuple[list[dict], dict]:
    """전체 거래 → 시군구별 [행정동 요약] + 동별 (id, 통근 분) 목록.
    동 요약: 건수·건물 수·최단 통근·지도 범위. 건수와 시간은 가격 통계가 아니라 원칙(평균·중앙값 금지)과 맞다.
    순서: 최단 통근이 짧은 동부터 (건수 순이면 큰 동네만 위로 와서 '다양한 동네'라는 목적과 어긋남)"""
    dongs, by_dong = {}, {}
    for r in hits:                                  # hits 는 이미 통근 짧은 순 → 동별 목록도 그 순서가 유지됨
        code = r.get("admin_dong_code") or "-"
        lat, lng = float(r["lat"]), float(r["lng"])
        g = dongs.get(code)
        if g is None:
            g = dongs[code] = {"동_코드": code, "동": r.get("admin_dong") or r.get("dong") or "동 정보 없음",
                               "시군구": r.get("admin_sigungu") or r.get("sigungu") or "시군구 정보 없음",
                               "건수": 0, "_bld": set(), "최단_통근_분": r["commute_min"],
                               "범위": [[lat, lng], [lat, lng]]}
            by_dong[code] = ([], [])
        g["건수"] += 1
        g["_bld"].add((lat, lng))
        lo, hi = g["범위"]
        lo[0], lo[1], hi[0], hi[1] = min(lo[0], lat), min(lo[1], lng), max(hi[0], lat), max(hi[1], lng)
        by_dong[code][0].append(r["id"])
        by_dong[code][1].append(r["commute_min"])

    sgg = {}
    for g in dongs.values():
        g["건물_수"] = len(g.pop("_bld"))
        s = sgg.setdefault(g["시군구"], {"시군구": g["시군구"], "건수": 0, "최단_통근_분": g["최단_통근_분"], "동": []})
        s["건수"] += g["건수"]
        s["최단_통근_분"] = min(s["최단_통근_분"], g["최단_통근_분"])
        s["동"].append(g)
    for s in sgg.values():
        s["동"].sort(key=lambda g: (g["최단_통근_분"], -g["건수"]))
        s["동_수"] = len(s["동"])
    areas = sorted(sgg.values(), key=lambda s: (s["최단_통근_분"], -s["건수"]))
    packed = {c: (np.asarray(ids, dtype=np.int64), np.asarray(mins, dtype=np.int16)) for c, (ids, mins) in by_dong.items()}
    return areas, packed


def _remember_search(by_dong: dict) -> str:
    sid = uuid.uuid4().hex[:12]
    if len(_SEARCHES) >= _SEARCHES_MAX:
        _SEARCHES.pop(next(iter(_SEARCHES)))        # 가장 오래된 검색부터 버림
    _SEARCHES[sid] = by_dong
    return sid


async def dong_items(search_id: str, dong_code: str, offset: int = 0, limit: int = 50) -> Optional[dict]:
    """보관한 검색에서 한 동의 거래를 통근 짧은 순으로 offset 부터 limit 건. 검색이 없으면 None (→ 410)"""
    by_dong = _SEARCHES.get(search_id)
    if by_dong is None:
        return None
    ids, mins = by_dong.get(dong_code, (np.array([], dtype=np.int64), np.array([], dtype=np.int16)))
    part_ids = [int(x) for x in ids[offset:offset + limit]]
    minute = {int(i): int(m) for i, m in zip(ids[offset:offset + limit], mins[offset:offset + limit])}
    items = []
    if part_ids:
        pool = await get_pool()
        async with pool.acquire() as conn:
            rows = await conn.fetch(f"""
                SELECT {ITEM_COLUMNS} FROM properties WHERE id = ANY($1::int[])""", part_ids)
        by_id = {r["id"]: dict(r) for r in rows}
        for i in part_ids:                              # DB는 순서를 안 지키므로 통근 순서대로 다시 맞춤
            if i in by_id:
                items.append({**by_id[i], "commute_min": minute[i]})
    nxt = offset + limit
    return {"동_코드": dong_code, "전체": int(len(ids)), "items": items, "다음_offset": nxt if nxt < len(ids) else None}


# 통근 계산·동네 요약에 필요한 칸만 (전체 거래를 받을 때 전송량을 줄이려고)
# 통근 계산·동네 요약에 필요한 칸만 (전체 거래를 받을 때 전송량을 줄이려고)
LIGHT_COLUMNS = """id, lat, lng, deal_date::text AS deal_date,
               admin_dong, admin_dong_code, admin_sigungu, dong, sigungu"""


async def _light_within(res, search_time, contract_type, max_deposit, max_monthly_rent, extra, bbox, timing) -> tuple[int, list[dict]]:
    """통근 검색용: 필터에 맞는 거래를 가벼운 칸(9칸)만 받아 통근 시간 안의 거래만. 화면에 보낼 거래는 나중에 _full_rows.
    ★ 2026-12 속도 측정 (판교 30분, 사각 범위 안 약 20만 행):
      - 17칸 전부: 앱에서 9초 / 9칸만: 4~5초 (DB 실행 자체는 0.6초, 나머지는 전송·변환)
      - 건물 단위로 묶어 받기(GROUP BY + array_agg)도 시험 → DB 정렬이 디스크로 넘치고(1.6초) 배열 변환이 느려 9초로 더 느림 → 안 씀
      - '도달 칸 안만 DB에서 거르기'는 2초지만 넓은 검색에서 최대 0.03%가 빠져 안 씀"""
    t0 = time.perf_counter()
    where, params = _where(contract_type, max_deposit, max_monthly_rent, extra, bbox)
    pool = await get_pool()
    async with pool.acquire() as conn:
        rows = [dict(r) for r in await conn.fetch(f"SELECT {LIGHT_COLUMNS} FROM properties WHERE {where}", *params)]
    t1 = time.perf_counter()
    timing["DB_조회"] = round((t1 - t0) * 1000)
    timing["DB_행_수"] = len(rows)
    if not rows:
        return 0, []

    coords = sorted({(float(r["lat"]), float(r["lng"])) for r in rows})   # 같은 좌표(같은 건물)는 한 번만 계산
    minutes = transit_router.commute_minutes(res, np.array([c[0] for c in coords]), np.array([c[1] for c in coords]), search_time)
    by_coord = {c: m for c, m in zip(coords, minutes) if not np.isnan(m)}
    hits = []
    for r in rows:
        m = by_coord.get((float(r["lat"]), float(r["lng"])))
        if m is not None:
            r["commute_min"] = int(np.ceil(m))
            hits.append(r)
    hits.sort(key=lambda r: r["deal_date"] or "", reverse=True)    # 통근 짧은 순, 같으면 최근 거래 순
    hits.sort(key=lambda r: r["commute_min"])
    timing["매물_통근"] = round((time.perf_counter() - t1) * 1000)
    return len(hits), hits


async def _full_rows(hits: list[dict]) -> list[dict]:
    """좁은 칸으로 받은 거래 → 화면에 보낼 전체 칸 (순서·통근 분 유지)"""
    if not hits:
        return []
    ids = [h["id"] for h in hits]
    pool = await get_pool()
    async with pool.acquire() as conn:
        rows = await conn.fetch(f"SELECT {ITEM_COLUMNS} FROM properties WHERE id = ANY($1::int[])", ids)
    by_id = {r["id"]: dict(r) for r in rows}
    return [{**by_id[h["id"]], "commute_min": h["commute_min"]} for h in hits if h["id"] in by_id]


# 목록·지도에 보내는 거래 칸 (통근 검색과 동별 목록이 같은 모양을 쓰도록 한 곳에서)
ITEM_COLUMNS = """id, sigungu, dong, jibun, full_address, floor, area_m2,
               deposit_man_won, monthly_rent_man_won, contract_type,
               deal_date::text AS deal_date, build_year, lat, lng,
               admin_dong, admin_dong_code, admin_sigungu"""

BBOX_PAD_DEG = 0.01   # 영역 칸(500m) 가장자리 매물이 빠지지 않게 약 1km 여유


def _bbox(geojson: dict):
    """통근 가능 영역의 사각 범위 (경도·위도 최소/최대). 영역이 없으면 None"""
    xs, ys = [], []

    def walk(c):
        if c and isinstance(c[0], (int, float)):
            xs.append(c[0]); ys.append(c[1])
        else:
            for v in c or []:
                walk(v)

    g = geojson or {}
    if "coordinates" in g:                       # reachable_area_geojson은 MultiPolygon 하나를 돌려준다
        walk(g["coordinates"])
    for f in g.get("features", []):              # FeatureCollection이 와도 동작하게
        walk((f.get("geometry") or {}).get("coordinates"))
    if not xs:
        return None
    return (float(min(xs)) - BBOX_PAD_DEG, float(min(ys)) - BBOX_PAD_DEG,
            float(max(xs)) + BBOX_PAD_DEG, float(max(ys)) + BBOX_PAD_DEG)


def _where(contract_type, max_deposit, max_monthly_rent, extra, bbox) -> tuple[str, list]:
    """검색 필터 → (WHERE 절, 파라미터). 거래 단위 조회와 건물 단위 조회가 같은 필터를 쓰도록 한 곳에서"""
    extra = extra or {}
    conditions = ["lat IS NOT NULL", "lng IS NOT NULL"]
    params: list = []

    def add(cond, value):
        params.append(value)
        conditions.append(cond.format(len(params)))

    # 먼저 통근 가능 영역의 사각 범위 안만 꺼낸다 (geom GIST 인덱스 사용) — 데이터가 늘어도 검색이 느려지지 않게
    if bbox:
        params.extend(bbox)
        n = len(params)
        conditions.append(f"geom && ST_MakeEnvelope(${n-3}, ${n-2}, ${n-1}, ${n}, 4326)")

    if contract_type:
        add("contract_type = ${}", contract_type)
    if max_deposit is not None:
        add("deposit_man_won <= ${}", max_deposit)
    if max_monthly_rent is not None:
        add("monthly_rent_man_won <= ${}", max_monthly_rent)
    # 추가 필터 — 실거래 신고 데이터에 있는 항목만 (방 개수·관리비 등은 데이터에 없음)
    if extra.get("house_type") in ("다세대", "연립"):
        add("house_type = ANY(${}::text[])", [extra["house_type"], "연립다세대"])
    if extra.get("min_area") is not None:
        add("area_m2 >= ${}", float(extra["min_area"]))
    if extra.get("max_area") is not None:
        add("area_m2 < ${}", float(extra["max_area"]))
    if extra.get("min_build_year") is not None:
        add("build_year::int >= ${}", int(extra["min_build_year"]))      # build_year는 전 건 4자리 숫자
    if extra.get("min_floor") is not None:
        add("floor::int >= ${}", int(extra["min_floor"]))                # 반지하는 -1, -2
    if extra.get("deal_months"):
        add("deal_date >= (SELECT max(deal_date) FROM properties) - make_interval(months => ${})", int(extra["deal_months"]))
    return " AND ".join(conditions), params


async def _properties_within(res, search_time, contract_type, max_deposit, max_monthly_rent, limit, extra=None, bbox=None):
    """거래 단위로 전체 칸을 받아 통근 시간 안의 거래만 (관리자 추천이 씀 — 최근 거래 3건 등 모든 칸이 필요)"""
    where, params = _where(contract_type, max_deposit, max_monthly_rent, extra, bbox)
    query = f"SELECT {ITEM_COLUMNS} FROM properties WHERE {where}"
    pool = await get_pool()
    async with pool.acquire() as conn:
        rows = [dict(r) for r in await conn.fetch(query, *params)]
    if not rows:
        return 0, []

    # 같은 좌표(같은 건물)는 한 번만 계산
    coords = sorted({(float(r["lat"]), float(r["lng"])) for r in rows})
    lats = np.array([c[0] for c in coords])
    lons = np.array([c[1] for c in coords])
    minutes = transit_router.commute_minutes(res, lats, lons, search_time)
    by_coord = {c: m for c, m in zip(coords, minutes) if not np.isnan(m)}

    hits = []
    for r in rows:
        m = by_coord.get((float(r["lat"]), float(r["lng"])))
        if m is not None:
            r["commute_min"] = int(np.ceil(m))
            hits.append(r)
    # 통근 시간이 짧은 순, 같으면 최근 거래 순
    hits.sort(key=lambda r: r["deal_date"] or "", reverse=True)
    hits.sort(key=lambda r: r["commute_min"])   # 안정 정렬이라 같은 통근 시간 안에서는 최근 거래 순이 유지됨
    return len(hits), hits[:limit]
