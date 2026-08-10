const BASE = '/api'

/** 통근 기반 매물 검색 */
export async function commuteSearch({ address, searchTime, searchMethod, contractType, maxDeposit, maxMonthly }) {
  const p = new URLSearchParams({
    address,
    search_time: searchTime,
    search_method: searchMethod,
    property_limit: 200,
  })
  if (contractType) p.append('contract_type', contractType)
  if (maxDeposit)   p.append('max_deposit', maxDeposit)
  if (maxMonthly)   p.append('max_monthly_rent', maxMonthly)

  const res  = await fetch(`${BASE}/search/reachable-area?${p}`)
  const data = await res.json()
  if (!res.ok) throw new Error(data.detail ?? '서버 오류')
  return data
}

/** 자연어 시맨틱 매물 검색 */
export async function semanticSearch({ q, limit = 30, minSimilarity = 0.25 }) {
  const p = new URLSearchParams({ q, limit, min_similarity: minSimilarity })

  const res  = await fetch(`${BASE}/search/semantic?${p}`)
  const data = await res.json()
  if (!res.ok) throw new Error(data.detail ?? '서버 오류')
  return data
}

/** 대중교통 경로 조회 */
export async function fetchRoute({ sx, sy, ex, ey }) {
  const p = new URLSearchParams({ sx, sy, ex, ey })

  const res  = await fetch(`${BASE}/search/route?${p}`)
  const data = await res.json()
  if (!res.ok) throw new Error(data.detail ?? '경로 오류')
  return data
}
