"""
관리자 페이지 — 질문지 답 전체(집 조건 + 통근 + 생활)로 동네 Top 10과 근거를 만든다.

흐름 (큰 그림 1차, 순위 기준은 임시 — 관리자 화면에서 확인하며 고친다)
  1) 집 조건 + 통근으로 거르기: 통근 계산기 + 실거래 (화면 통근 검색과 같은 함수)
  2) 묶기: 생활권(H3 육각형 칸, 기본 — app/services/h3_areas.py) 또는 행정동(unit="dong")
     대표 건물 = 그 묶음에서 통근이 가장 짧은 건물. 생활권 이름 = 행정동 + 가까운 역·정류장 + 방향
  3) 생활: 대표 건물 반경 500m 업종별 가게 수(그래프, 상가정보) + 가장 가까운 역·정류장 거리
  4) 점수 = 통근 0.5 + 생활 0.4 + 거래 수 0.1  (각 항목은 후보 동네 안에서의 순위 백분율, 0~1)
     생활 답이 없으면 통근 0.8 + 거래 수 0.2
  5) 상위 10곳의 근거: 대표 경로, 가게 수, 역 거리, 조건에 맞는 최근 거래 3건

가격 평균·중앙값은 쓰지 않는다 (원칙). 가게 수(개수)만 비교에 쓴다 (R14 예외).
"""
from collections import Counter
from datetime import date

from app.core.ontology_rules import POI_PROPS
from app.services import h3_areas, neighborhood_ontology, transit_router
from app.services.admin_checks import AREA_RANGES, _legs_summary
from app.services.commute_search import METHOD_TO_MODES, _bbox, _departures, _properties_within, parse_hhmm, route_for
from app.services.geocode import geocode_address
from app.services.money import price
from app.services.recommend import _poi_counts

WALK_M_PER_MIN = 75   # 걷는 속도 규칙 (분당 75m)

# 생활 답 → 볼 업종 (가게 수가 많을수록 좋음 +1, 적을수록 좋음 -1)
MEAL = {"cook": ["supermarket", "side_dish"], "eatout": ["korean", "convenience"], "half": ["supermarket", "korean"]}
FOOD = {"korean": "korean", "chinese": "chinese", "japanese": "japanese", "western": "western"}
NEARBY = {"cafe": ["cafe"], "convenience": ["convenience"], "gym": ["gym"], "yoga": ["yoga"],
          "clinic": ["clinic", "pharmacy"], "laundry": ["laundry"], "study_cafe": ["study_cafe"]}
KO = {"korean": "한식", "chinese": "중식", "japanese": "일식", "western": "양식", "cafe": "카페", "bar": "술집",
      "convenience": "편의점", "supermarket": "슈퍼마켓", "side_dish": "반찬가게", "laundry": "세탁소",
      "pharmacy": "약국", "gym": "헬스장", "yoga": "요가·필라테스", "clinic": "의원", "study_cafe": "스터디카페"}


def _life_targets(a: dict) -> tuple[list[tuple[str, int]], list[str]]:
    """생활 답 → [(업종, 방향)], 경고"""
    t, warn = {}, []
    for k in MEAL.get(a.get("meal"), []):
        t[k] = 1
    for f in a.get("food") or []:
        if f in FOOD:
            t[FOOD[f]] = 1
        elif f == "bunsik":
            warn.append("분식은 상가정보 업종 표에 따로 없어 이번 계산에서 빠졌어요.")
    for n in a.get("nearby") or []:
        for k in NEARBY.get(n, []):
            t[k] = 1
    if a.get("vibe") == "quiet":
        t["bar"] = -1
    elif a.get("vibe") == "lively":
        t["bar"] = 1
    if a.get("slope") == "avoid":
        warn.append("오르막 정보는 아직 관악구만 있어 이번 계산에서 빠졌어요.")
    if a.get("park") == "need":
        warn.append("공원·러닝 코스 데이터가 없어 이번 계산에서 빠졌어요.")
    return list(t.items()), warn


def _pct_rank(values: list[float]) -> list[float]:
    """작은 값 → 0, 큰 값 → 1 (같은 값은 같은 순위)"""
    if len(values) <= 1:
        return [1.0] * len(values)
    order = sorted(values)
    return [order.index(v) / (len(values) - 1) for v in values]


def _walk_m(keys: list[str]) -> dict[str, dict]:
    rows = neighborhood_ontology._run("""
        UNWIND $keys AS k MATCH (b:Building {building_key: k})
        OPTIONAL MATCH (b)-[n:NEAR]->(:Stop)
        WITH k, b, min(n.distance_m) AS rail
        OPTIONAL MATCH (b)-[m:NEAR_BUS]->(:BusStop)
        RETURN k, rail, min(m.distance_m) AS bus""", keys=keys)
    return {r["k"]: {"rail": r["rail"], "bus": r["bus"]} for r in rows}


async def recommend_admin(a: dict, top: int = 10) -> dict:
    warnings = []
    unit = "dong" if a.get("unit") == "dong" else "h3"     # 추천 단위 (관리자 화면에서 비교용으로 바꿀 수 있음)
    # ── 1) 집 조건 + 통근으로 거르기 ──
    if not (a.get("dest") or "").strip():
        raise ValueError("2단계 '매일 가는 곳'을 먼저 입력해 주세요.")
    contract = a.get("contract") if a.get("contract") in ("월세", "전세") else None
    monthly = a.get("monthly") if contract != "전세" else None
    extra = {}
    if a.get("area") in AREA_RANGES:
        lo, hi = AREA_RANGES[a["area"]]
        extra.update({"min_area": lo, "max_area": hi})
    if a.get("newness"):
        extra["min_build_year"] = date.today().year - int(a["newness"])
    if a.get("floor") is not None:
        extra["min_floor"] = int(a["floor"])

    minutes, mode = int(a.get("minutes") or 60), int(a.get("mode") or 2)
    arrive = a.get("arrive") if a.get("arrive") not in (None, "flex") else "09:00"
    coords = await geocode_address(a["dest"].strip())
    d_lat, d_lng = coords["y"], coords["x"]
    res = _departures(d_lat, d_lng, parse_hhmm(arrive), METHOD_TO_MODES.get(mode, "all"))
    bbox = _bbox(transit_router.reachable_area_geojson(res, minutes))
    total, hits = await _properties_within(res, minutes, contract, a.get("deposit"), monthly, 10**7, extra, bbox=bbox)
    if not hits:
        return {"도착지": coords["address"], "후보_동네": 0, "거래_수": 0, "top": [],
                "경고": ["조건에 맞는 거래가 없어요. 1단계 조건을 넓혀 보세요."], "가중치": {}}

    # ── 2) 묶기: 생활권(H3 육각형 칸, 기본) 또는 행정동 ──
    groups: dict = {}
    for h in hits:
        dong = (h["admin_sigungu"] or h["sigungu"], h["admin_dong"] or h["dong"])
        key = h3_areas.cell_of(h["lat"], h["lng"]) if unit == "h3" else dong
        g = groups.setdefault(key, {"칸": key if unit == "h3" else None, "거래": [], "대표": h, "동": Counter()})
        g["거래"].append(h)
        g["동"][dong] += 1
        if h["commute_min"] < g["대표"]["commute_min"]:
            g["대표"] = h
    dl = list(groups.values())
    for d in dl:
        (d["지역"], d["동네"]), _ = d["동"].most_common(1)[0]   # 칸이 동 경계에 걸치면 거래가 많은 동
        d["key"] = neighborhood_ontology.building_key(d["대표"]["lat"], d["대표"]["lng"])

    # ── 3) 생활 ──
    targets, w = _life_targets(a)
    warnings += w
    keys = [d["key"] for d in dl]
    try:
        pois = _poi_counts(keys)
        walks = _walk_m(keys)
    except Exception as e:      # 그래프(Neo4j)가 꺼져 있으면 생활 점수 없이 계속
        pois, walks = {}, {}
        warnings.append(f"그래프(Neo4j)에 연결하지 못해 생활 점수를 빼고 계산했어요: {type(e).__name__}")
    walk_limit = a.get("walk")
    for d in dl:
        p = pois.get(d["key"], {})
        d["가게"] = {k: p.get(POI_PROPS[k]) for k, _ in targets}
        wk = walks.get(d["key"], {})
        near = [v for v in (wk.get("rail"), wk.get("bus")) if v is not None]
        d["걷기_m"] = min(near) if near else None
        d["역_m"] = wk.get("rail")

    # ── 4) 점수 ──
    commute = _pct_rank([-d["대표"]["commute_min"] for d in dl])      # 짧을수록 1
    avail = _pct_rank([len(d["거래"]) for d in dl])
    if targets and pois:
        per = []
        for k, sign in targets:
            per.append(_pct_rank([sign * (d["가게"].get(k) or 0) for d in dl]))
        life = [sum(col[i] for col in per) / len(per) for i in range(len(dl))]
        wt = {"통근": 0.5, "생활": 0.4, "거래 수": 0.1}
    else:
        life = [0.0] * len(dl)
        wt = {"통근": 0.8, "생활": 0.0, "거래 수": 0.2}
    for i, d in enumerate(dl):
        walk_ok = walk_limit is None or (d["걷기_m"] is not None and d["걷기_m"] <= int(walk_limit) * WALK_M_PER_MIN)
        d["점수"] = {"통근": round(commute[i], 2), "생활": round(life[i], 2), "거래 수": round(avail[i], 2)}
        d["총점"] = round(wt["통근"] * commute[i] + wt["생활"] * life[i] + wt["거래 수"] * avail[i] - (0 if walk_ok else 0.2), 3)
        d["걷기_조건"] = walk_ok
    if walk_limit is not None:
        warnings.append(f"역·정류장까지 도보 {walk_limit}분(직선 {int(walk_limit) * WALK_M_PER_MIN}m)을 넘는 동네는 0.2점 깎았어요.")
    dl.sort(key=lambda d: -d["총점"])

    # ── 5) 상위 동네 근거 ──
    out = []
    for rank, d in enumerate(dl[:top], start=1):
        rep = d["대표"]
        route = route_for(float(rep["lat"]), float(rep["lng"]), d_lat, d_lng, search_method=mode, arrive_by=arrive)
        recent = sorted(d["거래"], key=lambda h: h["deal_date"] or "", reverse=True)[:3]
        area = None
        if d["칸"]:
            c_lat, c_lng = h3_areas.center(d["칸"])
            place = h3_areas.place_name(c_lat, c_lng)
            area = {"칸": d["칸"], "이름": place["이름"], "기준": place, "경계": h3_areas.boundary(d["칸"]),
                    "걸친_동": [f"{k[1]} {v}건" for k, v in d["동"].most_common()]}
        out.append({
            "순위": rank, "지역": d["지역"], "동네": f"{d['동네']} · {area['이름']}" if area else d["동네"],
            "생활권": area, "총점": d["총점"], "점수": d["점수"],
            "대표_좌표": [float(rep["lat"]), float(rep["lng"])],
            "최단_통근_분": rep["commute_min"], "조건_맞는_거래": len(d["거래"]),
            "대표_건물": f"{rep['sigungu']} {rep['dong']} {rep['jibun'] or ''}".strip(),
            "대표_경로": _legs_summary(route),
            "가게_500m": {KO.get(k, k): v for k, v in d["가게"].items()},
            "가장_가까운_역_m": d["역_m"], "가장_가까운_역·정류장_m": d["걷기_m"], "걷기_조건_충족": d["걷기_조건"],
            "최근_거래": [{"가격": price(h["contract_type"], h["deposit_man_won"], h["monthly_rent_man_won"]),
                         "면적": float(h["area_m2"]) if h["area_m2"] is not None else None,
                         "층": h["floor"], "건축": h["build_year"], "계약일": h["deal_date"]} for h in recent],
        })

    return {
        "도착지": coords["address"], "도착지_좌표": [d_lat, d_lng], "기준": f"평일 {arrive} 도착 · {minutes}분 이내",
        "단위": "생활권 (H3 육각형, 한 변 약 460m)" if unit == "h3" else "행정동",
        "후보_동네": len(dl), "거래_수": total,
        "가중치": wt, "생활_업종": [f"{KO.get(k, k)}({'많을수록' if s > 0 else '적을수록'})" for k, s in targets],
        "top": out, "경고": warnings,
        "안내": "순위 기준은 임시예요. 각 점수는 후보 동네 안에서의 순위(0~1)이고, 가격 평균은 쓰지 않아요.",
    }
