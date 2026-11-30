import { useState } from 'react'
import { login } from './auth'

// 관리자 로그인 화면 — 계정은 backend/scripts/create_admin_user.py 로 만든다 (가입 화면 없음)
export default function Login({ onLogin }) {
  const [email, setEmail] = useState('')
  const [pw, setPw] = useState('')
  const [err, setErr] = useState('')
  const [busy, setBusy] = useState(false)

  async function submit(e) {
    e.preventDefault()
    setBusy(true); setErr('')
    try {
      onLogin(await login(email, pw))
    } catch (e2) {
      setErr(e2.message)
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className="adm adm-login-wrap">
      <form className="adm-card adm-login" onSubmit={submit}>
        <div className="logo">집구석<span>탐색</span> <span className="adm-badge">관리자</span></div>
        <label>이메일
          <input className="adm-input" type="email" autoComplete="username" value={email} onChange={e => setEmail(e.target.value)} required />
        </label>
        <label>비밀번호
          <input className="adm-input" type="password" autoComplete="current-password" value={pw} onChange={e => setPw(e.target.value)} required />
        </label>
        {err && <p className="detail-error">{err}</p>}
        <button type="submit" className="search-btn" disabled={busy}>{busy ? '확인 중...' : '로그인'}</button>
      </form>
    </div>
  )
}
