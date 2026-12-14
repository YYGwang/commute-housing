import { useCallback, useState } from 'react'
import { adminFetch } from './auth'
import AreaMap from './AreaMap'

// 추천 Top 10: 질문지 답 전체(집 조건 + 통근 + 생활)로 동네 순위 + 근거
// 백엔드: POST /admin/recommend (backend/app/services/admin_recommend.py) — 순위 = 적합도(생활 조건에 맞는 정도). 통근 시간은 필터·정보로만

const pct = v => `${Math.round(v * 100)}`

export default function RecommendCheck({ answers, onRecord }) {
  const [res, setRes] = useState(null)
  const [err, setErr] = useState('')
  const [loading, setLoading] = useState(false)
  const [open, setOpen] = useState(0)          // 펼친 순위 (근거 보기)
  const [verdict, setVerdict] = useState({})   // 순위 → 'ok' | 'no'
  const [unit, setUnit] = useState('h3')       // 추천 단위: 생활권(H3 육각형) | 행정동 — 둘을 비교해 보려고
  const openRank = useCallback(r => setOpen(r), [])

  async function run() {
    setLoading(true); setErr(''); setVerdict({})
    try {
      const r = await adminFetch('/api/admin/recommend', {
        method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ ...answers, unit }),
      })
      const d = await r.json()
      if (!r.ok) throw new Error(d.detail ?? '추천 계산 오류')
      setRes(d); setOpen(1)
    } catch (e) {
      setErr(e.message)
    } finally {
      setLoading(false)
    }
  }

  function judge(rank, v) {
    const next = { ...verdict, [rank]: v }
    setVerdict(next)
    onRecord?.(res.top.map(t => ({ 순위: t.순위, 동네: `${t.지역} ${t.동네}`, 판단: next[t.순위] ?? null })))
  }

  return (
    <div className="adm-check">
      <div className="adm-options" role="radiogroup" aria-label="추천 단위">
        {[['h3', '생활권 (육각형 약 460m)'], ['dong', '행정동']].map(([v, l]) => (
          <button type="button" key={v} role="radio" aria-checked={unit === v}
            className={`adm-opt ${unit === v ? 'on' : ''}`} onClick={() => setUnit(v)}>{l}</button>
        ))}
      </div>
      <button type="button" className="search-btn adm-run" onClick={run} disabled={loading}>
        {loading ? '계산 중...' : res ? '다시 계산' : 'Top 10 계산'}
      </button>
      {err && <p className="detail-error">{err}</p>}

      {res && (
        <>
          <p className="adm-summary">
            <b>{res.도착지}</b> · {res.기준} → 단위 {res.단위} · 후보 <b>{res.후보_동네}곳</b> (조건 맞는 실거래 {res.거래_수.toLocaleString()}건)
          </p>
          <p className="adm-source">
            적합도 = {Object.entries(res.반영_비율).map(([k, v]) => `${k} ${v}`).join(' + ')}
            {res.생활_업종.length > 0 && ` · 생활에서 본 업종: ${res.생활_업종.join(', ')}`}
          </p>
          <p className="adm-source">{res.안내}</p>
          {res.경고.length > 0 && <ul className="adm-warn">{res.경고.map(w => <li key={w}>{w}</li>)}</ul>}
          {res.top.some(t => t.생활권) && <AreaMap res={res} open={open} onOpen={openRank} />}

          <ol className="adm-rank">
            {res.top.map(t => (
              <li key={t.순위} className={`adm-rank-item ${open === t.순위 ? 'open' : ''}`}>
                <button type="button" className="adm-rank-head" aria-expanded={open === t.순위}
                  onClick={() => setOpen(o => (o === t.순위 ? 0 : t.순위))}>
                  <span className="adm-step-no">{t.순위}</span>
                  <span className="adm-rank-name"><b>{t.동네}</b> <small>{t.지역}</small></span>
                  <span className="adm-rank-meta">통근 {t.최단_통근_분}분 · 거래 {t.조건_맞는_거래}건</span>
                  <span className="adm-rank-score">{t.적합도.toFixed(2)}</span>
                </button>

                {open === t.순위 && (
                  <div className="adm-rank-body">
                    <div className="adm-scores">
                      {Object.entries(t.항목별).map(([k, v]) => (
                        <div key={k} className="adm-score">
                          <span>{k}</span>
                          <span className="adm-bar-cell"><span className="adm-bar" style={{ width: `${Math.max(2, v * 100)}%` }} /></span>
                          <span className="adm-num">{pct(v)}</span>
                        </div>
                      ))}
                    </div>

                    <h3>왜 이 동네?</h3>
                    <table className="adm-table">
                      <tbody>
                        {t.생활권 && (
                          <tr><th>생활권 이름</th><td>{t.생활권.이름} (칸 가운데에서 {t.생활권.기준.기준}까지 직선 {t.생활권.기준.거리_m}m)
                            {t.생활권.걸친_동.length > 1 && ` · 걸친 동: ${t.생활권.걸친_동.join(', ')}`}</td></tr>
                        )}
                        <tr><th>대표 건물 (통근 최단)</th><td>{t.대표_건물}</td></tr>
                        <tr><th>회사까지 경로</th><td className="adm-route">{t.대표_경로} (총 {t.최단_통근_분}분)</td></tr>
                        <tr><th>가장 가까운 역·정류장</th><td>{t['가장_가까운_역·정류장_m'] != null ? `직선 ${t['가장_가까운_역·정류장_m']}m` : '—'}{t.걷기_조건_충족 ? '' : ' (도보 조건 넘음)'}{t.가장_가까운_역_m != null ? ` · 지하철역 ${t.가장_가까운_역_m}m` : ' · 1km 안 지하철역 없음'}</td></tr>
                        {t.가까운_상권 && (
                          // 가장 가까운 주요 상권 (소상공인 주요상권, 1km 안일 때만) — 영역 안 가게 수와 구성
                          <tr><th>가까운 주요 상권</th><td>
                            <b>{t.가까운_상권.이름}</b> {t.가까운_상권.거리_m === 0 ? '(상권 안)' : `직선 약 ${t.가까운_상권.거리_m}m`}
                            {` · 가게 ${t.가까운_상권.가게_수}곳 (술집 ${t.가까운_상권.구성.술집} · 음식점 ${t.가까운_상권.구성.음식점} · 카페 ${t.가까운_상권.구성.카페})`}
                          </td></tr>
                        )}
                        {t.주변_가게?.length > 0 && (
                          // 주변 가게: 해석 없이 사실만 — 반경 500m 안 개수 + 가장 가까운 곳 직선거리 (고른 업종 먼저, 그다음 기본 업종)
                          <tr><th>주변 가게 (반경 500m)</th><td className="adm-route">
                            {t.주변_가게.map(s => (
                              <div key={s.업종}>
                                <b>{s.업종} {s.개수_500m ?? '—'}곳</b>
                                {s.가장_가까운_m != null && ` · 가장 가까운 곳 직선 약 ${s.가장_가까운_m}m`}
                              </div>
                            ))}
                          </td></tr>
                        )}
                      </tbody>
                    </table>

                    <h3>조건에 맞는 최근 실거래</h3>
                    <table className="adm-table">
                      <tbody>
                        {t.최근_거래.map((h, i) => (
                          <tr key={i}><th>{h.가격}</th><td>{h.면적}㎡ · {h.층}층 · {h.건축}년 · {h.계약일}</td></tr>
                        ))}
                      </tbody>
                    </table>

                    <div className="adm-review">
                      <span className="adm-review-label">이 순위가 납득되나요?</span>
                      <button type="button" className={`adm-opt ${verdict[t.순위] === 'ok' ? 'on' : ''}`} onClick={() => judge(t.순위, 'ok')}>납득됨</button>
                      <button type="button" className={`adm-opt warn ${verdict[t.순위] === 'no' ? 'on' : ''}`} onClick={() => judge(t.순위, 'no')}>이상함</button>
                    </div>
                  </div>
                )}
              </li>
            ))}
          </ol>
        </>
      )}
    </div>
  )
}
