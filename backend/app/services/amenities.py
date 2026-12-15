"""
주변 상권(편의점/음식점/카페/대형마트/지하철역) 조회 — 카카오 로컬 카테고리 검색 API.

agent/nodes.py의 amenity_node(챗봇용)와 api/routes/amenities.py(지도 팝업용)가
이 모듈의 로직을 공유한다.
"""
import asyncio
from urllib.parse import quote

import httpx

from app.core.config import settings

KAKAO_CATEGORY_URL = "https://dapi.kakao.com/v2/local/search/category.json"

# 카카오 로컬 카테고리 그룹 코드
AMENITY_CATEGORIES = {
    "CS2": "편의점",
    "FD6": "음식점",
    "CE7": "카페",
    "MT1": "대형마트",
    "SW8": "지하철역",
}

# 카카오 로컬 API 카테고리 검색은 페이지당 최대 15건까지 반환한다.
KAKAO_PAGE_SIZE = 15
KAKAO_MAX_PAGES = 3      # 카카오는 거리순 결과를 최대 45곳까지만 넘겨준다

# 음식점 세부분류: category_name의 "음식점 > XXX" 구간 키워드로 대분류에 매핑.
CUISINE_BUCKETS = [
    ("한식", ["한식", "국밥", "육류,고기", "해물,생선", "냉면", "국수", "죽"]),
    ("중식", ["중식"]),
    ("일식", ["일식", "돈까스,우동", "초밥,롤"]),
    ("양식", ["양식", "이탈리안", "스테이크,립", "패밀리레스토랑"]),
    ("분식", ["분식"]),
    ("패스트푸드/치킨", ["패스트푸드", "치킨", "피자"]),
    ("주점/술집", ["주점", "술집", "호프", "요리주점"]),
    ("카페/디저트", ["카페", "제과,베이커리", "디저트"]),
]


def _classify_cuisine(category_name: str) -> str:
    """category_name(예: '음식점 > 한식 > 육류,고기 > 갈비')에서 세부 카테고리 세그먼트를 뽑아 대분류로 매핑."""
    segments = [seg.strip() for seg in (category_name or "").split(">")]
    tail = " ".join(segments[1:])  # "음식점" 다음 세그먼트들 전부 대상으로 키워드 매칭
    for bucket, keywords in CUISINE_BUCKETS:
        if any(kw in tail for kw in keywords):
            return bucket
    return "기타"


async def _kakao_page(client, category_code: str, x: float, y: float, radius_m: int, page: int) -> dict:
    headers = {"Authorization": f"KakaoAK {settings.KAKAO_REST_API_KEY}"}
    params = {
        "category_group_code": category_code,
        "x": x, "y": y, "radius": radius_m,
        "sort": "distance", "size": KAKAO_PAGE_SIZE, "page": page,
    }
    response = await client.get(KAKAO_CATEGORY_URL, headers=headers, params=params)
    response.raise_for_status()
    return response.json()


def _naver_search_link(name: str, address: str | None) -> str:
    """네이버 지도 검색 링크. 평점·리뷰는 사용자가 네이버에서 직접 본다 (우리는 저장·표시하지 않음).
    같은 이름 지점이 여러 곳일 수 있어 '시군구 + 동'까지 붙인다 (도로명·번지는 빼야 검색이 잘 됨).
    ※ 네이버가 공식 보장하는 주소 형식은 아니라, 바뀌면 이 함수만 고치면 된다."""
    # 동·읍·면 이름과 그 앞 단어(구·시)를 붙인다. 경기도는 '시 + 구'가 있어 자리 번호로 자르면 동이 빠짐
    #   "서울 관악구 신림동 123" → "관악구 신림동" / "경기 성남시 분당구 금곡동 1" → "분당구 금곡동"
    words = (address or "").split()
    i = next((k for k in range(1, len(words)) if words[k].endswith(("동", "읍", "면", "가", "리"))), None)
    area = " ".join(words[max(i - 1, 1):i + 1]) if i else " ".join(words[1:3])
    return "https://map.naver.com/p/search/" + quote(f"{area} {name}".strip())


def _place(d: dict) -> dict:
    """화면에 보여줄 가게 정보 (카카오 응답 그대로 — 저장하지 않고 실시간으로만 보여준다: 카카오 약관)"""
    return {
        "이름": d["place_name"],
        "거리_m": int(float(d["distance"])),
        "category_name": d.get("category_name", ""),
        "lat": float(d["y"]), "lng": float(d["x"]),
        "전화": d.get("phone") or None,
        "주소": d.get("road_address_name") or d.get("address_name") or None,
        "링크": _naver_search_link(d["place_name"], d.get("address_name")),   # 네이버 지도 검색 (지번 주소가 동 이름을 담음)
    }


async def kakao_category_search(category_code: str, x: float, y: float, radius_m: int) -> tuple[int, list]:
    """카카오 로컬 카테고리 검색 — 거리순, 카카오가 주는 한계(최대 3페이지 × 15 = 45곳)까지 가져온다."""
    async with httpx.AsyncClient(timeout=10.0) as client:
        first = await _kakao_page(client, category_code, x, y, radius_m, 1)
        meta = first.get("meta", {})
        total = meta.get("total_count", len(first.get("documents", [])))
        docs = list(first.get("documents", []))
        # 남은 페이지는 동시에 (카카오는 pageable_count 범위, 최대 45곳까지만 넘겨준다)
        pages = min(KAKAO_MAX_PAGES, -(-meta.get("pageable_count", len(docs)) // KAKAO_PAGE_SIZE))
        if not meta.get("is_end", True) and pages > 1:
            rest = await asyncio.gather(*[_kakao_page(client, category_code, x, y, radius_m, p)
                                          for p in range(2, pages + 1)])
            for r in rest:
                docs += r.get("documents", [])
    return total, [_place(d) for d in docs]


def _group_by_cuisine(places: list) -> dict:
    grouped: dict[str, list] = {}
    for place in places:
        grouped.setdefault(_classify_cuisine(place.get("category_name", "")), []).append(place)
    # 개수 많은 순으로 정렬
    return dict(sorted(grouped.items(), key=lambda kv: -len(kv[1])))


async def get_nearby_amenities(lat: float, lng: float, radius_m: int = 500) -> dict:
    """위경도 기준 반경 내 편의점/음식점/카페/대형마트/지하철역을 실시간으로 조회한다.
    개수 = 카카오가 알려준 전체 수, 장소 = 그중 가까운 순 최대 45곳 (카카오 한계)."""
    radius_m = min(max(int(radius_m), 100), 2000)

    async def one(code, kor_label):
        try:
            total, places = await kakao_category_search(code, lng, lat, radius_m)
            entry = {"개수": total, "장소": places}
            if kor_label == "음식점":
                entry["세부분류"] = _group_by_cuisine(places)
            return kor_label, entry
        except Exception as e:
            return kor_label, {"error": str(e)}

    results = dict(await asyncio.gather(*[one(c, k) for c, k in AMENITY_CATEGORIES.items()]))
    return {"반경_m": radius_m, "상권_정보": results}
