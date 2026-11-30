"""
관리자 페이지(/admin) 단계별 점검 — 1단계 '집 조건'.

질문지 답(계약·보증금·월세·면적·신축·층·집 종류)으로 DB를 직접 세어서 보여준다.
  - 단계별 걸러짐(funnel): 전체 → 계약 → 보증금 → 월세 → 면적 → 신축 → 층, 조건 하나 붙일 때마다 몇 건 남는지
  - 지역별 건수, 지역별 데이터 기간 (관악구 3년 / 나머지 6개월 같은 차이를 보이게)
  - 표본 거래 10건 (눈으로 확인용)
  - 경고 (데이터에 없는 조건을 골랐을 때 등)
가격 평균·중앙값은 내지 않는다 (프로젝트 원칙). 건수만.
"""
import math
from datetime import date

import numpy as np

from app.db.database import get_pool
from app.services.geocode import geocode_address
from app.services import transit_router
from app.services.commute_search import (METHOD_TO_MODES, _bbox, _departures, _properties_within,
                                         parse_hhmm, route_for)

AREA_RANGES = {"~20": (None, 20), "20-33": (20, 33), "33-50": (33, 50), "50~": (50, None)}


def _conditions(contract, deposit, monthly, area, newness, floor):
    """(이름, SQL 조건) 목록 — 순서대로 하나씩 붙이며 몇 건 남는지 센다. 값은 모두 숫자로 검증된 것만 넣는다."""
    conds = []
    if contract in ("월세", "전세"):
        conds.append(("계약: " + contract, f"contract_type = '{contract}'"))
    if deposit is not None:
        conds.append((f"보증금 ≤ {deposit:,}만", f"deposit_man_won <= {int(deposit)}"))
    if monthly is not None and contract != "전세":
        conds.append((f"월세 ≤ {monthly}만", f"monthly_rent_man_won <= {int(monthly)}"))
    if area in AREA_RANGES:
        lo, hi = AREA_RANGES[area]
        parts = ([f"area_m2 >= {lo}"] if lo is not None else []) + ([f"area_m2 < {hi}"] if hi is not None else [])
        conds.append((f"면적 {area}㎡", " AND ".join(parts)))
    if newness is not None:
        y = date.today().year - int(newness)
        conds.append((f"{y}년 이후 건축", f"build_year::int >= {y}"))
    if floor is not None:
        conds.append(("반지하 제외" if int(floor) == 1 else f"{int(floor)}층 이상", f"floor::int >= {int(floor)}"))
    return conds


async def check_house(contract=None, deposit=None, monthly=None, area=None, newness=None, floor=None,
                      house_types: list[str] | None = None) -> dict:
    conds = _conditions(contract, deposit, monthly, area, newness, floor)
    where_all = " AND ".join(c for _, c in conds) or "TRUE"

    # 조건을 하나씩 누적하며 센다 (COUNT FILTER 한 번의 조회로)
    cum, parts = [], ["count(*) AS c0"]
    for i, (_, c) in enumerate(conds, start=1):
        cum.append(f"({c})")
        parts.append(f"count(*) FILTER (WHERE {' AND '.join(cum)}) AS c{i}")

    pool = await get_pool()
    async with pool.acquire() as conn:
        row = await conn.fetchrow(f"SELECT {', '.join(parts)} FROM properties")
        funnel = [{"단계": "전체 실거래", "남은_건수": row["c0"]}] + [
            {"단계": name, "남은_건수": row[f"c{i}"]} for i, (name, _) in enumerate(conds, start=1)]

        by_region = await conn.fetch(f"""
            SELECT sigungu, count(*) AS n, min(deal_date) AS first, max(deal_date) AS last
            FROM properties WHERE {where_all}
            GROUP BY sigungu ORDER BY n DESC""")

        samples = await conn.fetch(f"""
            SELECT id, sigungu, dong, contract_type, deposit_man_won, monthly_rent_man_won,
                   area_m2, floor, build_year, deal_date
            FROM properties WHERE {where_all}
            ORDER BY random() LIMIT 10""")

        span = await conn.fetchrow("SELECT min(deal_date) AS first, max(deal_date) AS last FROM properties")

    warnings = []
    if house_types and not any(t == "빌라" for t in house_types):
        warnings.append("오피스텔·아파트는 아직 데이터가 없어요. 지금 결과는 빌라(다세대·연립)만이에요.")
    elif house_types and len(house_types) > 1:
        warnings.append("오피스텔·아파트는 아직 데이터가 없어 빌라만 셌어요.")
    if area in AREA_RANGES:
        warnings.append("넓이는 방 개수가 아니라 전용면적으로 걸렀어요.")
    final = funnel[-1]["남은_건수"]
    if final == 0:
        warnings.append("조건에 맞는 거래가 0건이에요. 어느 단계에서 0이 되는지 위 표를 보세요.")
    regions = [dict(r) for r in by_region]
    if any(r["first"] and r["first"].year < 2026 for r in regions):
        warnings.append("지역마다 데이터 기간이 달라요 (관악구는 3년치, 나머지는 2026.03~08). 건수 비교 시 주의.")

    return {
        "조건": [name for name, _ in conds],
        "단계별_걸러짐": funnel,
        "최종_건수": final,
        "지역별": [{"지역": r["sigungu"], "건수": r["n"],
                   "기간": f"{r['first']:%Y.%m} ~ {r['last']:%Y.%m}" if r["first"] else "—"} for r in regions],
        "표본": [{**dict(s), "deal_date": str(s["deal_date"]), "area_m2": float(s["area_m2"]) if s["area_m2"] is not None else None}
                for s in samples],
        "데이터_전체_기간": f"{span['first']:%Y.%m.%d} ~ {span['last']:%Y.%m.%d}",
        "경고": warnings,
    }


# ── 2단계 통근 ─────────────────────────────────────────────

def _mercator(lat: float, lng: float) -> tuple[float, float]:
    """위경도 → 웹 메르카토르(EPSG:3857). 네이버 지도 길찾기 주소에 쓰는 좌표 형식"""
    x = lng * 20037508.34 / 180
    y = math.log(math.tan((90 + lat) * math.pi / 360)) / (math.pi / 180) * 20037508.34 / 180
    return round(x, 1), round(y, 1)


def _naver_link(s_lat, s_lng, s_name, e_lat, e_lng, e_name) -> str:
    """네이버 지도 대중교통 길찾기 링크 (확인용 — 형식이 바뀌면 안 열릴 수 있음, 그때는 주소로 직접 검색)"""
    sx, sy = _mercator(s_lat, s_lng)
    ex, ey = _mercator(e_lat, e_lng)
    return f"https://map.naver.com/p/directions/{sx},{sy},{s_name},,/{ex},{ey},{e_name},,/-/transit"


def _legs_summary(route: dict) -> str:
    """'도보 3분 → 5511 12분(대기 2분) → 서울2호선 9분' — 이어지는 도보는 합치고, 1분 미만 탑승은 그대로 0분으로 보여 확인 대상이 되게 한다"""
    out, walk = [], 0
    for l in route.get("경로", []) + [{"수단": "끝"}]:
        if l["수단"].startswith("도보"):
            walk += l.get("분", 0)
            continue
        if walk >= 1:
            out.append(f"도보 {walk}분")
        walk = 0
        if l["수단"] == "끝":
            break
        out.append(f"{l.get('노선', l['수단'])} {l['분']}분" + (f"(대기 {l['기다림_분']}분)" if l.get("기다림_분") else ""))
    return " → ".join(out)


async def check_commute(dest: str, minutes: int = 60, mode: int = 2, arrive: str = "09:00", n_samples: int = 8) -> dict:
    """
    도착지·시간·이동 수단으로:
      - 통근 시간 구간별 거래·동네 수 (얼마나 멀리까지 닿는지)
      - 동네(행정동)별 가장 짧은 통근 시간과 거래 수
      - 확인용 표본 경로 n개 (가까운 곳부터 먼 곳까지 고르게) + 네이버 길찾기 링크
    """
    if arrive == "flex":
        arrive = "09:00"
    coords = await geocode_address(dest)
    d_lat, d_lng = coords["y"], coords["x"]
    res = _departures(d_lat, d_lng, parse_hhmm(arrive), METHOD_TO_MODES.get(mode, "all"))
    geojson = transit_router.reachable_area_geojson(res, minutes)
    total, hits = await _properties_within(res, minutes, None, None, None, 10**7, {}, bbox=_bbox(geojson))

    # 구간별
    bands = [(0, 15), (15, 30), (30, 45), (45, 60), (60, 75), (75, 90)]
    by_band = []
    for lo, hi in bands:
        if lo >= minutes:
            break
        sel = [h for h in hits if lo < h["commute_min"] <= min(hi, minutes)]
        by_band.append({"구간": f"{lo}~{min(hi, minutes)}분", "거래": len(sel),
                        "동네": len({h["admin_dong_code"] or h["dong"] for h in sel})})

    # 동네별
    dongs: dict = {}
    for h in hits:
        key = (h["admin_sigungu"] or h["sigungu"], h["admin_dong"] or h["dong"])
        d = dongs.setdefault(key, {"지역": key[0], "동네": key[1], "최단_분": h["commute_min"], "거래": 0})
        d["최단_분"] = min(d["최단_분"], h["commute_min"])
        d["거래"] += 1
    dong_list = sorted(dongs.values(), key=lambda d: (d["최단_분"], -d["거래"]))

    # 표본: 건물(좌표) 단위로 통근 시간 순 정렬 후 고르게 n개
    buildings: dict = {}
    for h in hits:
        k = (float(h["lat"]), float(h["lng"]))
        if k not in buildings:
            buildings[k] = h
    ordered = sorted(buildings.values(), key=lambda h: h["commute_min"])
    picks = [ordered[int(i)] for i in np.linspace(0, len(ordered) - 1, min(n_samples, len(ordered)))] if ordered else []
    samples = []
    for h in picks:
        lat, lng = float(h["lat"]), float(h["lng"])
        route = route_for(lat, lng, d_lat, d_lng, search_method=mode, arrive_by=arrive)
        name = f"{h['sigungu']} {h['dong']} {h['jibun'] or ''}".strip()
        samples.append({
            "출발": name, "동네": h["admin_dong"] or h["dong"],
            "우리_계산_분": route.get("소요_분"), "출발_시각": route.get("출발"), "도착_시각": route.get("도착"),
            "경로": _legs_summary(route),
            "네이버_링크": _naver_link(lat, lng, name, d_lat, d_lng, coords["address"]),
        })

    return {
        "도착지": coords["address"], "기준": f"평일 {arrive} 도착 · {minutes}분 이내",
        "거래_수": total, "동네_수": len(dong_list),
        "구간별": by_band, "동네별": dong_list[:60], "표본_경로": samples,
        "안내": "표본은 가까운 곳부터 먼 곳까지 고르게 골랐어요. 네이버 지도에서 같은 출발·도착·시각으로 검색해 시간을 비교해 주세요.",
    }
