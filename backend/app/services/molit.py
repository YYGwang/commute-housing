"""
국토교통부 단독다가구 전월세 실거래가 API 서비스
Endpoint: https://apis.data.go.kr/1613000/RTMSDataSvcSHRent/getRTMSDataSvcSHRent

실제 XML 응답 필드명 (영어 camelCase):
  buildYear, contractTerm, contractType, dealDay, dealMonth, dealYear,
  deposit, houseType, monthlyRent, preDeposit, preMonthlyRent,
  sggCd, totalFloorAr, umdNm, useRRRight
"""

import asyncio
import httpx
import xml.etree.ElementTree as ET
from app.core.config import settings

# 연결 관련 예외 (타임아웃, 연결 실패) 발생 시 재시도 대상
RETRYABLE_EXCEPTIONS = (httpx.ConnectTimeout, httpx.ReadTimeout, httpx.ConnectError, httpx.RemoteProtocolError)

MOLIT_BASE_URL = "https://apis.data.go.kr/1613000/RTMSDataSvcSHRent/getRTMSDataSvcSHRent"

# sggCd(5자리) → 구 이름  (지오코딩용 주소 조합에 사용)
SGG_CD_TO_NAME: dict[str, str] = {
    "11110": "서울 종로구",
    "11140": "서울 중구",
    "11170": "서울 용산구",
    "11200": "서울 성동구",
    "11215": "서울 광진구",
    "11230": "서울 동대문구",
    "11260": "서울 중랑구",
    "11290": "서울 성북구",
    "11305": "서울 강북구",
    "11320": "서울 도봉구",
    "11350": "서울 노원구",
    "11380": "서울 은평구",
    "11410": "서울 서대문구",
    "11440": "서울 마포구",
    "11470": "서울 양천구",
    "11500": "서울 강서구",
    "11530": "서울 구로구",
    "11545": "서울 금천구",
    "11560": "서울 영등포구",
    "11590": "서울 동작구",
    "11620": "서울 관악구",
    "11650": "서울 서초구",
    "11680": "서울 강남구",
    "11710": "서울 송파구",
    "11740": "서울 강동구",
}


def _text(element, tag: str, default: str = "") -> str:
    el = element.find(tag)
    return el.text.strip() if el is not None and el.text else default


def _int(raw: str) -> int:
    cleaned = raw.replace(",", "").strip()
    return int(cleaned) if cleaned.lstrip("-").isdigit() else 0


async def fetch_sh_rent(
    lawd_cd: str,
    deal_ymd: str,
    page_no: int = 1,
    num_of_rows: int = 100,
    max_retries: int = 3,
) -> list[dict]:
    """
    단독다가구 전월세 실거래가 조회

    :param lawd_cd: 법정동코드 앞 5자리 (예: 서울 강남구 = 11680)
    :param deal_ymd: 계약년월 YYYYMM (예: 202404)
    :param max_retries: 연결 실패 시 재시도 횟수
    :return: 파싱된 매물 리스트
    """
    params = {
        "serviceKey": settings.MOLIT_API_KEY,
        "LAWD_CD": lawd_cd,
        "DEAL_YMD": deal_ymd,
        "pageNo": page_no,
        "numOfRows": num_of_rows,
    }

    headers = {"accept": "*/*"}

    response = None
    for attempt in range(1, max_retries + 1):
        try:
            async with httpx.AsyncClient(timeout=30.0) as client:
                response = await client.get(MOLIT_BASE_URL, params=params, headers=headers)
                response.raise_for_status()
            break
        except RETRYABLE_EXCEPTIONS as e:
            if attempt < max_retries:
                wait_sec = attempt * 3  # 3초, 6초, 9초...
                print(f"  [재시도 {attempt}/{max_retries}] {type(e).__name__} 발생 → {wait_sec}초 후 재시도 (lawd_cd={lawd_cd}, deal_ymd={deal_ymd})")
                await asyncio.sleep(wait_sec)
            else:
                raise

    root = ET.fromstring(response.text)

    # 결과 코드 확인 (성공: "00" 또는 "000")
    result_code = root.findtext("header/resultCode") or root.findtext(".//resultCode", "")
    if result_code and result_code not in ("00", "000"):
        result_msg = root.findtext("header/resultMsg") or root.findtext(".//resultMsg", "Unknown")
        raise ValueError(f"국토부 API 오류 [{result_code}]: {result_msg}")

    items = root.findall(".//item")
    results = []

    for item in items:
        sgg_cd = _text(item, "sggCd")               # 시군구코드 (예: 11680)
        umd_nm = _text(item, "umdNm")               # 읍면동명 (예: 삼성동)
        sigungu_name = SGG_CD_TO_NAME.get(sgg_cd, sgg_cd)

        # 지오코딩용 주소: "서울 강남구 삼성동"
        full_address = f"{sigungu_name} {umd_nm}".strip()

        deposit = _int(_text(item, "deposit"))           # 보증금 (만원)
        monthly_rent = _int(_text(item, "monthlyRent"))  # 월세 (만원)

        # 계약 유형: 월세 > 0 이면 월세, 아니면 전세
        contract_type = "월세" if monthly_rent > 0 else "전세"

        year = _text(item, "dealYear")
        month = _text(item, "dealMonth")
        day = _text(item, "dealDay")
        deal_date = f"{year}-{month.zfill(2)}-{day.zfill(2)}" if year else None

        area_raw = _text(item, "totalFloorAr")
        try:
            area = float(area_raw)
        except (ValueError, TypeError):
            area = None

        results.append({
            "sigungu": sigungu_name,
            "dong": umd_nm,
            "jibun": "",
            "full_address": full_address,
            "floor": "",          # API 응답에 층 정보 없음
            "area_m2": area,
            "deposit_man_won": deposit,
            "monthly_rent_man_won": monthly_rent,
            "contract_type": contract_type,
            "deal_date": deal_date,
            "build_year": _text(item, "buildYear"),
            "house_type": _text(item, "houseType"),   # 단독 / 다가구
        })

    return results


async def fetch_sh_rent_all_pages(
    lawd_cd: str,
    deal_ymd: str,
    num_of_rows: int = 100,
) -> list[dict]:
    """전체 페이지를 순회하여 모든 매물 반환"""
    all_items = []
    page = 1

    while True:
        items = await fetch_sh_rent(lawd_cd, deal_ymd, page_no=page, num_of_rows=num_of_rows)
        if not items:
            break
        all_items.extend(items)
        if len(items) < num_of_rows:
            break
        page += 1

    return all_items
