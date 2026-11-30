import { useEffect, useMemo, useState } from 'react'
import { getAuth, logout, setLogoutHandler } from './auth'   // 로그인 (JWT)
import Login from './Login'
import { STEPS, QUESTIONS, DATA_LABEL } from './questions'
import HouseCheck from './HouseCheck'   // 1단계 집 조건 → DB 점검
import CommuteCheck from './CommuteCheck'  // 2단계 통근 → 범위 + 네이버 비교
import RecommendCheck from './RecommendCheck' // 추천 Top 10 + 근거
import { useSessionStore, SessionList } from './SessionStore' // 기록 저장·불러오기 (E)

// 관리자 페이지 (/admin) — 최종 결과가 나오기 전의 분석 단계를 하나씩 펼쳐 놓고 직접 확인(컨펌)하는 곳.
// 계획: docs/계획_단계별확인_워크플로우.md / 질문지: docs/질문지_초안.md
// 질문지 답하기 → 단계별 분석·확인(맞음/수정 필요 + 메모) → Top 10 → 기록 저장(DB)
// 로그인 필수. 역할: admin = 전부 / viewer = 보기 전용 (기록 저장 버튼 숨김, 서버도 403으로 막음)

const isMulti = q => q.type === 'multi'
const label = (q, v) => {
  if (q.type === 'text') return v || '—'
  const list = isMulti(q) ? (v ?? []) : [v]
  const names = q.options.filter(([val]) => list.some(x => x === val)).map(([, l]) => l)
  return names.length ? names.join(', ') : '—'
}

function Question({ q, value, onChange }) {
  return (
    <div className="adm-q">
      <div className="adm-q-head">
        <span className="adm-q-text">{q.text}</span>
        <span className={`adm-data ${q.data}`} title={q.source}>{DATA_LABEL[q.data]}</span>
      </div>
      {q.type === 'text' ? (
        <input className="adm-input" placeholder={q.placeholder} value={value ?? ''}
          onChange={e => onChange(e.target.value)} aria-label={q.text} />
      ) : (
        <div className="adm-options" role={isMulti(q) ? 'group' : 'radiogroup'} aria-label={q.text}>
          {q.options.map(([val, l]) => {
            const on = isMulti(q) ? (value ?? []).includes(val) : value === val
            return (
              <button type="button" key={l} className={`adm-opt ${on ? 'on' : ''}`}
                role={isMulti(q) ? 'checkbox' : 'radio'} aria-checked={on}
                onClick={() => onChange(isMulti(q)
                  ? (on ? (value ?? []).filter(x => x !== val) : [...(value ?? []), val])
                  : val)}>
                {l}
              </button>
            )
          })}
        </div>
      )}
      <div className="adm-source">분석에 쓰는 데이터: {q.source}</div>
    </div>
  )
}

/** 단계마다 확인 결과: 맞음 / 수정 필요 + 메모 → 나중에 DB에 저장(E)해서 보정·평가셋으로 쓴다 */
function Review({ value, onChange }) {
  const v = value ?? {}
  return (
    <div className="adm-review">
      <span className="adm-review-label">이 단계 결과는?</span>
      <button type="button" className={`adm-opt ${v.status === 'ok' ? 'on' : ''}`} onClick={() => onChange({ ...v, status: 'ok' })}>맞음</button>
      <button type="button" className={`adm-opt warn ${v.status === 'fix' ? 'on' : ''}`} onClick={() => onChange({ ...v, status: 'fix' })}>수정 필요</button>
      <textarea className="adm-input" rows={2} placeholder="메모 (예: 7시대 버스는 시각표보다 5분 늦음)"
        value={v.note ?? ''} onChange={e => onChange({ ...v, note: e.target.value })} aria-label="확인 메모" />
    </div>
  )
}

export default function AdminApp() {
  const [auth, setAuth] = useState(getAuth)
  useEffect(() => setLogoutHandler(() => setAuth(null)), [])
  return auth ? <AdminWorkspace auth={auth} /> : <Login onLogin={setAuth} />
}

function AdminWorkspace({ auth }) {
  const canWrite = auth.role === 'admin'
  const [answers, setAnswers] = useState({})
  const [stepIdx, setStepIdx] = useState(0)         // 0..2 질문 단계, 3 = 답변 요약
  const [reviews, setReviews] = useState({})
  const step = STEPS[stepIdx]
  const visible = useMemo(() => QUESTIONS.filter(q => !q.showIf || q.showIf(answers)), [answers])
  const set = (id, v) => setAnswers(a => ({ ...a, [id]: v }))
  const answeredIn = id => visible.filter(q => q.step === id && answers[q.id] !== undefined && answers[q.id] !== '').length
  const countIn = id => visible.filter(q => q.step === id).length
  const store = useSessionStore(answers, reviews, (a, r) => { setAnswers(a); setReviews(r) })

  return (
    <div className="adm">
      <header className="adm-top">
        <div className="logo">집구석<span>탐색</span></div>
        <span className="adm-badge">관리자</span>
        <span className="adm-top-note">분석 단계를 하나씩 확인하는 화면 · 로컬 개발용</span>
        <span className="adm-save">
          {store.msg && <small>{store.msg}</small>}
          {canWrite && store.id && <button type="button" className="btn-secondary" disabled={store.busy} onClick={() => store.save(true)}>새 기록으로</button>}
          {canWrite && (
            <button type="button" className="search-btn" disabled={store.busy} onClick={() => store.save()}>
              {store.busy ? '저장 중...' : store.id ? `${store.id}번 기록 저장` : '기록 저장'}
            </button>
          )}
          <small>{auth.email} · {canWrite ? '관리자' : '보기 전용'}</small>
          <button type="button" className="btn-secondary" onClick={logout}>로그아웃</button>
        </span>
      </header>

      <div className="adm-body">
        <nav className="adm-nav" aria-label="단계">
          {STEPS.map((s, i) => (
            <button type="button" key={s.id} className={`adm-step ${i === stepIdx ? 'on' : ''}`} onClick={() => setStepIdx(i)}>
              <span className="adm-step-no">{i + 1}</span>
              <span className="adm-step-text">
                <b>{s.title}</b>
                <small>답변 {answeredIn(s.id)}/{countIn(s.id)}{reviews[s.id]?.status ? ` · ${reviews[s.id].status === 'ok' ? '확인됨' : '수정 필요'}` : ''}</small>
              </span>
            </button>
          ))}
          <button type="button" className={`adm-step ${stepIdx === 3 ? 'on' : ''}`} onClick={() => setStepIdx(3)}>
            <span className="adm-step-no">★</span>
            <span className="adm-step-text"><b>추천 Top 10</b><small>답 전체로 순위 + 근거</small></span>
          </button>
          <button type="button" className={`adm-step ${stepIdx === 4 ? 'on' : ''}`} onClick={() => setStepIdx(4)}>
            <span className="adm-step-no">✓</span>
            <span className="adm-step-text"><b>답변·확인 요약</b><small>지금까지 기록</small></span>
          </button>
        </nav>

        <main className="adm-main">
          {stepIdx === 3 ? (
            <>
              <h1>추천 Top 10</h1>
              <p className="adm-desc">1~3단계 답을 모두 써서 동네 순위를 매기고, 순위마다 근거를 보여줘요. 순위 기준은 임시라 직접 보고 판단해 주세요.</p>
              <section className="adm-card">
                <RecommendCheck answers={answers}
                  onRecord={rows => setReviews(r => ({ ...r, top10: { ...r.top10, 판단: rows } }))} />
                <Review value={reviews.top10} onChange={v => setReviews(r => ({ ...r, top10: v }))} />
              </section>
            </>
          ) : step ? (
            <>
              <h1>{stepIdx + 1}. {step.title}</h1>
              <p className="adm-desc">{step.desc}</p>

              <section className="adm-card">
                <h2>질문</h2>
                {visible.filter(q => q.step === step.id).map(q => (
                  <Question key={q.id} q={q} value={answers[q.id]} onChange={v => set(q.id, v)} />
                ))}
              </section>

              <section className="adm-card">
                <h2>분석 결과</h2>
                {step.id === 'house' && <HouseCheck answers={answers} />}
                {step.id === 'commute' && (
                  <CommuteCheck answers={answers}
                    onRecord={rows => setReviews(r => ({ ...r, commute: { ...r.commute, 표본_비교: rows } }))} />
                )}
                {step.id === 'life' && <p className="adm-empty">
                  생활 답은 동네마다 반경 500m 가게 수(상가정보)·역 거리로 바뀌어 순위에 들어가요.
                  결과는 다음 화면 <b>추천 Top 10</b>에서 동네별 근거로 확인해 주세요.
                </p>}
                <Review value={reviews[step.id]} onChange={v => setReviews(r => ({ ...r, [step.id]: v }))} />
              </section>

              <div className="adm-nav-btns">
                <button type="button" className="btn-secondary" disabled={stepIdx === 0} onClick={() => setStepIdx(i => i - 1)}>이전 단계</button>
                <button type="button" className="search-btn adm-next" onClick={() => setStepIdx(i => i + 1)}>
                  {stepIdx < STEPS.length - 1 ? '다음 단계' : '추천 Top 10 보기'}
                </button>
              </div>
            </>
          ) : (
            <>
              <h1>답변·확인 요약</h1>
              <p className="adm-desc">{canWrite ? '' : '(보기 전용 계정은 저장할 수 없어요) '}위 오른쪽 <b>기록 저장</b>을 누르면 DB(admin_session·admin_review)에 남아요. 저장 안 하면 새로고침할 때 사라져요.</p>
              <SessionList store={store} />
              {STEPS.map(s => (
                <section className="adm-card" key={s.id}>
                  <h2>{s.title} {reviews[s.id]?.status && <span className={`adm-data ${reviews[s.id].status === 'ok' ? 'ok' : 'none'}`}>{reviews[s.id].status === 'ok' ? '확인됨' : '수정 필요'}</span>}</h2>
                  <table className="adm-table">
                    <tbody>
                      {visible.filter(q => q.step === s.id).map(q => (
                        <tr key={q.id}><th>{q.text}</th><td>{label(q, answers[q.id])}</td></tr>
                      ))}
                    </tbody>
                  </table>
                  {reviews[s.id]?.note && <p className="adm-source">메모: {reviews[s.id].note}</p>}
                </section>
              ))}
              <details className="adm-card">
                <summary>기록 원본 (JSON)</summary>
                <pre className="adm-pre">{JSON.stringify({ answers, reviews }, null, 2)}</pre>
              </details>
            </>
          )}
        </main>
      </div>
    </div>
  )
}
