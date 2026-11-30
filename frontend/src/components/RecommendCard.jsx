import { dealLabel } from '../utils/format'

/**
 * AI 중개인 추천 결과 카드 (채팅 말풍선 아래).
 * 백엔드 recommend()가 준 사실만 그대로 보여준다 — 동네마다 "왜 이 동네?" 근거(통근 경로, 주변 가게 수, 실거래).
 *   data: { 조건, 동네: [{ 동네, 가장_짧은_통근_분, 대표_경로, 건물: [...] }], 안내 }
 *   onPick(매물_id): 실거래를 누르면 지도에서 그 매물을 연다
 */
export default function RecommendCard({ data, onPick }) {
  const dongs = data?.동네 ?? []
  if (!dongs.length) return null

  return (
    <div className="rec">
      <div className="rec-head">추천 동네 {dongs.length}곳 <span>· 통근 짧은 순 (임시)</span></div>

      {dongs.map((d, i) => {
        const first = d.건물?.[0]
        const poiKey = first && Object.keys(first).find(k => k.endsWith('_안_가게_수'))
        const pois = poiKey ? first[poiKey] : null
        return (
          <div key={i} className="rec-dong">
            <div className="rec-dong-top">
              <span className="rec-rank">{i + 1}</span>
              <span className="rec-name">{d.동네}</span>
              <span className="rec-min">통근 <b>{d.가장_짧은_통근_분}분</b>부터</span>
            </div>

            <div className="rec-why">
              <div className="rec-why-title">왜 이 동네?</div>
              {d.대표_경로?.경로 && <div>경로: {d.대표_경로.경로}</div>}
              {pois && (
                <div>
                  주변 {poiKey.replace('_안_가게_수', '').replace('m', 'm 안')}:{' '}
                  {Object.entries(pois).map(([k, v]) => `${k} ${v ?? 0}곳`).join(' · ')}
                </div>
              )}
            </div>

            <ul className="rec-buildings">
              {(d.건물 ?? []).map((b, j) => {
                const tx = b.조건에_맞는_최근_실거래?.[0]
                return (
                  <li key={j}>
                    <button
                      type="button" className="rec-building"
                      onClick={() => tx?.매물_id && onPick?.(tx.매물_id)}
                      disabled={!tx?.매물_id}
                    >
                      <span className="rec-price">{tx?.가격 ?? '실거래 없음'}</span>
                      <span className="rec-meta">
                        {b.통근_분}분{b.건축연도 ? ` · ${b.건축연도}년` : ''}{tx ? ` · ${dealLabel(tx.계약일)}` : ''}
                      </span>
                    </button>
                  </li>
                )
              })}
            </ul>
          </div>
        )
      })}

      {data.안내 && <p className="rec-note">{data.안내}</p>}
    </div>
  )
}
