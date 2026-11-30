import { useEffect, useState } from 'react'
import { adminFetch } from './auth'

// 확인 기록 저장·불러오기 (E) — 백엔드: /admin/sessions (backend/app/services/admin_store.py)
// 테이블: admin_session(질문지 답) + admin_review(단계별 판단)

const STEP_KO = { house: '집 조건', commute: '통근', life: '생활', top10: 'Top 10' }

export function useSessionStore(answers, reviews, onLoad) {
  const [id, setId] = useState(null)
  const [msg, setMsg] = useState('')
  const [busy, setBusy] = useState(false)

  async function save(asNew = false) {
    setBusy(true); setMsg('')
    try {
      const r = await adminFetch('/api/admin/sessions', {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ answers, reviews, id: asNew ? null : id }),
      })
      const d = await r.json()
      if (!r.ok) throw new Error(d.detail ?? '저장 오류')
      setId(d.id); setMsg(`${d.id}번 기록으로 저장했어요`)
    } catch (e) {
      setMsg(e.message)
    } finally {
      setBusy(false)
    }
  }

  async function load(sid) {
    setMsg('')
    const r = await adminFetch(`/api/admin/sessions/${sid}`)
    const d = await r.json()
    if (!r.ok) { setMsg(d.detail ?? '불러오기 오류'); return }
    setId(d.id); onLoad(d.answers, d.reviews); setMsg(`${d.id}번 기록을 불러왔어요`)
  }

  return { id, msg, busy, save, load }
}

export function SessionList({ store }) {
  const [rows, setRows] = useState(null)
  const [err, setErr] = useState('')

  useEffect(() => {
    adminFetch('/api/admin/sessions').then(r => r.json())
      .then(d => (Array.isArray(d) ? setRows(d) : setErr(d.detail ?? '목록 오류')))
      .catch(e => setErr(e.message))
  }, [store.id])   // 저장하면 목록 새로 고침

  return (
    <section className="adm-card">
      <h2>지난 점검 기록</h2>
      {err && <p className="detail-error">{err}</p>}
      {rows && rows.length === 0 && <p className="adm-empty">아직 저장한 기록이 없어요.</p>}
      {rows && rows.length > 0 && (
        <table className="adm-table">
          <tbody>
            {rows.map(s => (
              <tr key={s.id} className={s.id === store.id ? 'adm-row-on' : ''}>
                <th>{s.id}번 · {s.created_at.replace('T', ' ')}</th>
                <td>
                  {s.dest ?? '—'}
                  {Object.entries(s.status).map(([k, v]) => (
                    <span key={k} className={`adm-data ${v === 'ok' ? 'ok' : v === 'fix' ? 'none' : 'partial'}`}>
                      {STEP_KO[k] ?? k} {v === 'ok' ? '확인' : v === 'fix' ? '수정' : '기록'}
                    </span>
                  ))}
                </td>
                <td><button type="button" className="adm-opt" onClick={() => store.load(s.id)}>불러오기</button></td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </section>
  )
}
