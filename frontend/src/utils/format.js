// 화면 공통 표기 (목록 카드와 지도 팝업이 같은 문구를 쓰도록)

// 실거래 날짜: "실제 거래 (2026.07)" — 지금 나온 매물처럼 보이지 않게 (DESIGN.md 8장)
export function dealLabel(d) {
  if (!d) return null
  const [y, m] = String(d).split('-')
  return m ? `실제 거래 (${y}.${m})` : `실제 거래 (${y})`
}
