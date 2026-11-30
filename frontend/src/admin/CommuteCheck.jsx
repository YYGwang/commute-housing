import { useState } from 'react'
import { adminFetch } from './auth'

// 2단계 통근 확인: 시간 안에 닿는 범위(구간별·동네별) + 네이버 지도와 비교할 표본 경로
// 백엔드: GET /admin/check/commute (backend/app/api/routes/admin.py)
// 네이버 시간을 입력하면 우리 계산과의 차이를 바로 보여준다 → 오차 기록은 다음 작업(E)에서 DB에 저장

export default function CommuteCheck({ answers, onRecord }) {
  const [res, setRes] = useState(null)
  const [err, setErr] = useState('')
  const [loading, setLoading] = useState(false)
  const [naver, setNaver] = useState({})      // 표본 번호 → 네이버에서 본 소요 시간(분)

  const ready = !!(answers.dest && answers.dest.trim())

  async function run() {
    setLoading(true); setErr(''); setNaver({})
    try {
      const p = new URLSearchParams({
        dest: answers.dest.trim(),
        minutes: answers.minutes ?? 60,
        mode: answers.mode ?? 2,
        arrive: answers.arrive ?? '09:00',
      })
      const r = await adminFetch(`/api/admin/check/commute?${p}`)
      const d = await r.json()
      if (!r.ok) throw new Error(d.detail ?? '점검 오류')
      setRes(d)
    } catch (e) {
      setErr(e.message)
    } finally {
      setLoading(false)
    }
  }

  function setNaverMin(i, v) {
    const next = { ...naver, [i]: v }
    setNaver(next)
    onRecord?.(res.표본_경로.map((s, j) => ({ 출발: s.출발, 우리_분: s.우리_계산_분, 네이버_분: next[j] ? Number(next[j]) : null })))
  }

  const diffs = res ? res.표본_경로.map((s, i) => (naver[i] ? Number(naver[i]) - s.우리_계산_분 : null)).filter(d => d != null) : []

  return (
    <div className="adm-check">
      <button type="button" className="search-btn adm-run" onClick={run} disabled={loading || !ready}>
        {loading ? '계산 중... (처음엔 몇 초 걸려요)' : res ? '다시 점검' : '통근 점검 실행'}
      </button>
      {!ready && <p className="adm-source">위에서 "매일 가는 곳"을 먼저 입력해 주세요.</p>}
      {err && <p className="detail-error">{err}</p>}

      {res && (
        <>
          <p className="adm-summary">
            <b>{res.도착지}</b> · {res.기준} → 동네 <b>{res.동네_수.toLocaleString()}곳</b>, 실거래 <b>{res.거래_수.toLocaleString()}건</b>
          </p>

          <h3>시간 구간별로 얼마나 닿나</h3>
          <table className="adm-table">
            <thead><tr><th>통근 시간</th><th className="adm-num">동네</th><th className="adm-num">실거래</th></tr></thead>
            <tbody>
              {res.구간별.map(b => (
                <tr key={b.구간}><td>{b.구간}</td><td className="adm-num">{b.동네.toLocaleString()}</td><td className="adm-num">{b.거래.toLocaleString()}</td></tr>
              ))}
            </tbody>
          </table>

          <h3>표본 경로 {res.표본_경로.length}개 — 네이버 지도와 비교</h3>
          <p className="adm-source">{res.안내} 링크가 안 맞게 열리면 출발 주소로 직접 검색해 주세요.</p>
          <div className="adm-scroll">
            <table className="adm-table adm-samples">
              <thead>
                <tr><th>출발 (동네)</th><th>우리 계산</th><th>경로</th><th>네이버</th><th className="adm-num">차이</th></tr>
              </thead>
              <tbody>
                {res.표본_경로.map((s, i) => {
                  const d = naver[i] ? Number(naver[i]) - s.우리_계산_분 : null
                  return (
                    <tr key={i}>
                      <td>{s.출발}<br /><span className="adm-source">{s.동네}</span></td>
                      <td className="adm-num"><b>{s.우리_계산_분}분</b><br /><span className="adm-source">{s.출발_시각} 출발</span></td>
                      <td className="adm-route">{s.경로}</td>
                      <td>
                        <a href={s.네이버_링크} target="_blank" rel="noopener noreferrer">네이버 열기</a>
                        <input className="adm-input adm-min" type="number" min={0} placeholder="분"
                          value={naver[i] ?? ''} onChange={e => setNaverMin(i, e.target.value)} aria-label={`표본 ${i + 1} 네이버 소요 시간`} />
                      </td>
                      <td className={`adm-num ${d != null && Math.abs(d) > 5 ? 'adm-drop' : ''}`}>{d == null ? '' : `${d > 0 ? '+' : ''}${d}분`}</td>
                    </tr>
                  )
                })}
              </tbody>
            </table>
          </div>
          {diffs.length > 0 && (
            <p className="adm-summary">
              비교 {diffs.length}건 · 5분 넘게 차이 {diffs.filter(d => Math.abs(d) > 5).length}건 ·
              네이버가 더 오래 걸린 건 {diffs.filter(d => d > 0).length}건
            </p>
          )}

          <h3>동네별 가장 짧은 통근 (가까운 순 {res.동네별.length}곳)</h3>
          <div className="adm-scroll">
            <table className="adm-table">
              <thead><tr><th>지역</th><th>동네</th><th className="adm-num">최단</th><th className="adm-num">실거래</th></tr></thead>
              <tbody>
                {res.동네별.map(d => (
                  <tr key={`${d.지역}-${d.동네}`}><td>{d.지역}</td><td>{d.동네}</td><td className="adm-num">{d.최단_분}분</td><td className="adm-num">{d.거래}</td></tr>
                ))}
              </tbody>
            </table>
          </div>
        </>
      )}
    </div>
  )
}
