"""
매물 임베딩 + 설명 텍스트 생성 스크립트
- Kakao Local API로 각 매물 주변 POI(편의시설) 조회
- [임베딩 텍스트] 지역/계약/면적 등 기본 정보만 → OpenAI 임베딩 → embedding 컬럼
- [표시 텍스트]  기본 정보 + POI 거리 → description 컬럼 (UI 표시용)
- 기본: description IS NULL인 매물만 처리
- --reembed: 모든 매물 재처리 (POI 제외로 임베딩 전략 변경 시 사용)
"""

import asyncio
import sys
import os
import argparse
import httpx
import json
import ssl

# 프로젝트 루트를 path에 추가
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from dotenv import load_dotenv
load_dotenv(os.path.join(os.path.dirname(__file__), "../../.env"))

import asyncpg
from openai import AsyncOpenAI

# ── 설정 ────────────────────────────────────────────────
DATABASE_URL = os.getenv("DATABASE_URL", "")
KAKAO_KEY    = os.getenv("KAKAO_REST_API_KEY", "")
OPENAI_KEY   = os.getenv("OPENAI_API_KEY", "")

KAKAO_CATEGORY_URL = "https://dapi.kakao.com/v2/local/search/category.json"

# 조회할 POI 카테고리 (Kakao Local API 코드)
POI_CATEGORIES = [
    ("SW8",  "지하철역"),
    ("BK9",  "은행"),
    ("MT1",  "대형마트"),
    ("CS2",  "편의점"),
    ("PK6",  "주차장"),
    ("OL7",  "주유소"),
    ("CE7",  "카페"),
    ("FD6",  "음식점"),
    ("HP8",  "병원"),
    ("PM9",  "약국"),
    ("SC4",  "학교"),
    ("PO3",  "공공기관"),
]

RADIUS = 500  # 반경 500m


# ── Kakao POI 조회 ────────────────────────────────────────
async def get_nearest_poi(client: httpx.AsyncClient, lat: float, lng: float, category_code: str) -> dict | None:
    """카테고리 코드로 가장 가까운 장소 1개 반환"""
    headers = {"Authorization": f"KakaoAK {KAKAO_KEY}"}
    params  = {
        "category_group_code": category_code,
        "x": lng,
        "y": lat,
        "radius": RADIUS,
        "sort": "distance",
        "size": 1,
    }
    try:
        r = await client.get(KAKAO_CATEGORY_URL, headers=headers, params=params, timeout=5.0)
        docs = r.json().get("documents", [])
        if docs:
            return {"name": docs[0]["place_name"], "distance": int(docs[0]["distance"])}
    except Exception:
        pass
    return None


async def build_poi_text(lat: float, lng: float) -> str:
    """POI 정보를 '지하철역 350m, 카페 120m' 형태 문자열로 반환"""
    parts = []
    async with httpx.AsyncClient() as client:
        tasks = [get_nearest_poi(client, lat, lng, code) for code, _ in POI_CATEGORIES]
        results = await asyncio.gather(*tasks)

    for (_, label), poi in zip(POI_CATEGORIES, results):
        if poi:
            parts.append(f"{label} {poi['distance']}m")

    return ", ".join(parts) if parts else "주변 시설 정보 없음"


# ── 텍스트 생성 ──────────────────────────────────────────
def _base_parts(row: dict) -> list[str]:
    """매물 기본 정보 파트 (공통)"""
    rent_type = row.get("contract_type") or ("전세" if not row.get("monthly_rent_man_won") else "월세")
    deposit   = f"보증금 {row['deposit_man_won']:,}만원" if row.get("deposit_man_won") else ""
    rent      = f"월세 {row['monthly_rent_man_won']:,}만원" if row.get("monthly_rent_man_won") else ""
    price_str = " ".join(filter(None, [deposit, rent]))
    area      = f"{row['area_m2']}㎡"        if row.get("area_m2")    else ""
    year      = f"{row['build_year']}년 건축" if row.get("build_year") else ""
    location  = f"{row.get('sigungu', '')} {row.get('dong', '')}".strip()
    return [p for p in [location, rent_type, price_str, area, year] if p]


def build_embed_text(row: dict) -> str:
    """
    임베딩용 텍스트 — POI 제외.
    '조용한 동네', '신축 전세' 같은 주관적 쿼리 매칭에 집중.
    POI(카페 거리 등) 는 PostGIS/Kakao API로 별도 필터링.
    예: "서울 강남구 청담동 / 전세 / 보증금 3억7천 / 67㎡ / 1995년 건축"
    """
    return " / ".join(_base_parts(row))


def build_display_text(row: dict, poi_text: str) -> str:
    """
    표시용 텍스트 (description 컬럼) — POI 포함.
    프론트엔드 분석 카드에서 '왜 추천됐나요?' 섹션에 사용.
    예: "서울 강남구 청담동 / 전세 / 보증금 3억7천 / 67㎡ / 주변: 스타벅스 59m, GS25 101m"
    """
    base = " / ".join(_base_parts(row))
    return f"{base} / 주변: {poi_text}"


# ── DB 연결 ──────────────────────────────────────────────
async def get_conn() -> asyncpg.Connection:
    ssl_ctx = ssl.create_default_context()
    ssl_ctx.check_hostname = False
    ssl_ctx.verify_mode    = ssl.CERT_NONE
    return await asyncpg.connect(DATABASE_URL, ssl=ssl_ctx, statement_cache_size=0)


# ── 메인 ─────────────────────────────────────────────────
async def main(reembed: bool = False):
    if not OPENAI_KEY:
        print("❌  OPENAI_API_KEY가 없습니다.")
        return

    openai = AsyncOpenAI(api_key=OPENAI_KEY)
    conn   = await get_conn()

    # reembed=True: 전체 재처리, False: description 없는 것만
    if reembed:
        where = "TRUE"
        print("⚠️  --reembed 모드: 전체 매물 임베딩 재생성 (POI 제외 전략)")
    else:
        where = "description IS NULL"
        print("description 없는 매물만 처리")

    rows = await conn.fetch(
        f"SELECT id, sigungu, dong, deposit_man_won, monthly_rent_man_won, "
        f"contract_type, area_m2, build_year, lat, lng "
        f"FROM properties WHERE {where} ORDER BY id"
    )
    total = len(rows)
    print(f"처리 대상: {total}건")

    if total == 0:
        print("처리할 매물이 없습니다.")
        await conn.close()
        return

    success = 0
    for i, row in enumerate(rows, 1):
        row = dict(row)
        try:
            # 1) 주변 POI 조회 (표시용 description에만 사용)
            poi_text = await build_poi_text(row["lat"], row["lng"])

            # 2) 임베딩용 텍스트 (POI 제외 — 주관적 자연어 쿼리 매칭용)
            embed_text = build_embed_text(row)

            # 3) 표시용 텍스트 (POI 포함 — UI 분석 카드용)
            display_text = build_display_text(row, poi_text)

            # 4) OpenAI 임베딩 생성
            resp       = await openai.embeddings.create(model="text-embedding-3-small", input=embed_text)
            vector     = resp.data[0].embedding
            vector_str = "[" + ",".join(str(v) for v in vector) + "]"

            await conn.execute(
                "UPDATE properties SET embedding = $1::vector, description = $2 WHERE id = $3",
                vector_str, display_text, row["id"]
            )
            print(f"[{i}/{total}] {row['dong']} ✓ | embed: {embed_text[:60]}...")

            await asyncio.sleep(0.05)  # OpenAI rate limit 방지
            success += 1

        except Exception as e:
            print(f"[{i}/{total}] {row.get('dong', '?')} ✗  | {e}")

    await conn.close()
    print(f"\n완료: {success}/{total}건 처리")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--reembed", action="store_true",
                        help="모든 매물 임베딩 재생성 (전략 변경 시 사용)")
    args = parser.parse_args()
    asyncio.run(main(reembed=args.reembed))
