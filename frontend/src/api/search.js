const BASE = '/api'

/** 통근 기반 매물 검색 */
export async function commuteSearch({ address, searchTime, searchMethod, contractType, maxDeposit, maxMonthly, extra = {} }) {
  const p = new URLSearchParams({
    address,
    search_time: searchTime,
    search_method: searchMethod,
    property_limit: 200,
  })
  if (contractType) p.append('contract_type', contractType)
  if (maxDeposit)   p.append('max_deposit', maxDeposit)
  if (maxMonthly)   p.append('max_monthly_rent', maxMonthly)
  // 추가 필터: { house_type, min_area, max_area, min_build_year, min_floor, deal_months } — 값이 있는 것만 보냄
  Object.entries(extra).forEach(([k, v]) => { if (v != null && v !== '') p.append(k, v) })

  const res  = await fetch(`${BASE}/search/reachable-area?${p}`)
  const data = await res.json()
  if (!res.ok) throw new Error(data.detail ?? '서버 오류')
  return data
}

/** 통근 검색 결과 중 한 동의 거래 (통근 짧은 순). 서버가 다시 켜져 검색이 만료되면 410 */
export async function fetchDongItems({ searchId, dongCode, offset = 0, limit = 50 }) {
  const p = new URLSearchParams({ search_id: searchId, dong_code: dongCode, offset, limit })
  const res  = await fetch(`${BASE}/search/reachable-area/dong?${p}`)
  const data = await res.json()
  if (!res.ok) throw Object.assign(new Error(data.detail ?? '목록 오류'), { status: res.status })   // 410 = 검색 만료
  return data
}

/** 가는 방법 여러 개: 가장 빠름 / 환승 적은 순 / 지하철만 / 버스만 (backend commute_search.route_options) */
export async function fetchRouteOptions({ sx, sy, ex, ey, searchMethod = 2 }) {
  const p = new URLSearchParams({ sx, sy, ex, ey, search_method: searchMethod })

  const res  = await fetch(`${BASE}/search/route_options?${p}`)
  const data = await res.json()
  if (!res.ok) throw new Error(data.detail ?? '경로 오류')
  return data
}

/** AI 상담 챗봇 (GPT-4o 함수 호출 기반)
 *  selectedPropertyId: 사용자가 지도/리스트에서 현재 선택 중인 매물 id — "이 매물" 같은
 *  지시 표현을 챗봇이 해석할 수 있도록 매 요청마다 최신 값을 같이 보낸다. */
export async function sendChatMessage(message, history, selectedPropertyId = null) {
  const res = await fetch(`${BASE}/chat`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ message, history, selected_property_id: selectedPropertyId }),
  })
  const data = await res.json()
  if (!res.ok) throw new Error(data.detail ?? '챗봇 오류')
  return data
}

/** 주변 상권 조회 (편의점/음식점/카페/대형마트/지하철역, 실시간 카카오 API) */
export async function fetchAmenities(lat, lng, radiusM = 500) {
  const p = new URLSearchParams({ lat, lng, radius_m: radiusM })
  const res  = await fetch(`${BASE}/amenities?${p}`)
  const data = await res.json()
  if (!res.ok) throw new Error(data.detail ?? '상권 조회 오류')
  return data
}


/** AI 적정가 판별 + 리포트 (관악구 매물만 지원) */
export async function fetchPropertyValuation(propertyId, { withAiReport = true } = {}) {
  const p = new URLSearchParams({ with_ai_report: withAiReport })
  const res  = await fetch(`${BASE}/valuation/property/${propertyId}?${p}`)
  const data = await res.json()
  if (!res.ok) throw new Error(data.detail ?? 'AI 리포트 오류')
  return data
}
