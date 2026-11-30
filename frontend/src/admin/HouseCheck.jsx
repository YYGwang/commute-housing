import { useState } from 'react'
import { adminFetch } from './auth'

// 1단계 집 조건 → DB 점검: 질문지 답으로 거래가 몇 건 남는지, 어디서 많이 걸러지는지, 지역별·표본
// 백엔드: GET /admin/check/house (backend/app/api/routes/admin.py)

function toParams(a) {
  const p = new URLSearchParams()
  if (a.contract) p.append('contract', a.contract)
  if (a.deposit != null) p.append('deposit', a.deposit)
  if (a.monthly != null && a.contract !== '전세') p.append('monthly', a.monthly)
  if (a.area) p.append('area', a.area)
  if (a.newness != null) p.append('newness', a.newness)
  if (a.floor != null) p.append('floor', a.floor)
  ;(a.house_type ?? []).forEach(t => p.append('house_type', t))
  return p
}

const won = v => (v == null ? '—' : v >= 10000 ? `${Math.floor(v / 10000)}억${v % 10000 ? ` ${(v % 10000).toLocaleString()}만` : ''}` : `${v.toLocaleString()}만`)

export default function HouseCheck({ answers }) {
  const [res, setRes] = useState(null)
  const [err, setErr] = useState('')
  const [loading, setLoading] = useState(false)

  async function run() {
    setLoading(true); setErr('')
    try {
      const r = await adminFetch(`/api/admin/check/house?${toParams(answers)}`)
      const d = await r.json()
      if (!r.ok) throw new Error(d.detail ?? '점검 오류')
      setRes(d)
    } catch (e) {
      setErr(e.message)
    } finally {
      setLoading(false)
    }
  }

  const max = res?.단계별_걸러짐?.[0]?.남은_건수 || 1
  return (
    <div className="adm-check">
      <button type="button" className="search-btn adm-run" onClick={run} disabled={loading}>
        {loading ? '세는 중...' : res ? '다시 점검' : 'DB 점검 실행'}
      </button>
      {err && <p className="detail-error">{err}</p>}

      {res && (
        <>
          {res.경고.length > 0 && (
            <ul className="adm-warn">{res.경고.map(w => <li key={w}>{w}</li>)}</ul>
          )}

          <h3>조건을 하나씩 붙이면 몇 건 남나</h3>
          <table className="adm-table adm-funnel">
            <tbody>
              {res.단계별_걸러짐.map((f, i) => {
                const prev = i ? res.단계별_걸러짐[i - 1].남은_건수 : null
                const drop = prev ? Math.round((1 - f.남은_건수 / prev) * 100) : null
                return (
                  <tr key={f.단계}>
                    <th>{f.단계}</th>
                    <td className="adm-bar-cell">
                      <span className="adm-bar" style={{ width: `${Math.max(1, (f.남은_건수 / max) * 100)}%` }} />
                    </td>
                    <td className="adm-num">{f.남은_건수.toLocaleString()}건</td>
                    <td className="adm-num adm-drop">{drop != null ? `−${drop}%` : ''}</td>
                  </tr>
                )
              })}
            </tbody>
          </table>
          <p className="adm-source">데이터 전체 기간: {res.데이터_전체_기간} · 가격 평균·중앙값은 내지 않아요 (건수만)</p>

          <h3>지역별 ({res.지역별.length}곳)</h3>
          <div className="adm-scroll">
            <table className="adm-table">
              <thead><tr><th>지역</th><th className="adm-num">건수</th><th>데이터 기간</th></tr></thead>
              <tbody>
                {res.지역별.map(r => (
                  <tr key={r.지역}><td>{r.지역}</td><td className="adm-num">{r.건수.toLocaleString()}</td><td>{r.기간}</td></tr>
                ))}
              </tbody>
            </table>
          </div>

          <h3>표본 10건 (무작위) — 조건에 맞는지 눈으로 확인</h3>
          <div className="adm-scroll">
            <table className="adm-table">
              <thead><tr><th>지역</th><th>계약</th><th className="adm-num">보증금</th><th className="adm-num">월세</th><th className="adm-num">면적</th><th className="adm-num">층</th><th className="adm-num">건축</th><th>계약일</th></tr></thead>
              <tbody>
                {res.표본.map(s => (
                  <tr key={s.id}>
                    <td>{s.sigungu} {s.dong}</td><td>{s.contract_type}</td>
                    <td className="adm-num">{won(s.deposit_man_won)}</td>
                    <td className="adm-num">{s.monthly_rent_man_won ? `${s.monthly_rent_man_won}만` : '—'}</td>
                    <td className="adm-num">{s.area_m2}㎡</td><td className="adm-num">{s.floor}</td>
                    <td className="adm-num">{s.build_year}</td><td>{s.deal_date}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </>
      )}
    </div>
  )
}
