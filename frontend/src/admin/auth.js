// 관리자 로그인 토큰 보관 + 관리자 API 요청 (백엔드: /auth/login, app/core/auth.py)
// ※ 토큰을 localStorage 에 둠 — 새로고침해도 유지되지만 XSS 에 약함. 공개 배포 땐 httpOnly 쿠키로 바꾸는 걸 검토.

const KEY = 'jgs_admin_auth'
let onLogout = () => {}

export const getAuth = () => {
  try { return JSON.parse(localStorage.getItem(KEY)) } catch { return null }
}
export const setLogoutHandler = fn => { onLogout = fn }

export function logout() {
  localStorage.removeItem(KEY)
  onLogout()
}

export async function login(email, password) {
  const r = await fetch('/api/auth/login', {
    method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ email, password }),
  })
  const d = await r.json()
  if (!r.ok) throw new Error(d.detail ?? '로그인 오류')
  const auth = { token: d.access_token, email: d.email, role: d.role }
  localStorage.setItem(KEY, JSON.stringify(auth))
  return auth
}

/** fetch 와 같지만 토큰을 붙이고, 401(로그인 만료 등)이면 로그인 화면으로 돌려보낸다 */
export async function adminFetch(url, opts = {}) {
  const auth = getAuth()
  const r = await fetch(url, { ...opts, headers: { ...(opts.headers ?? {}), ...(auth ? { Authorization: `Bearer ${auth.token}` } : {}) } })
  if (r.status === 401) logout()
  return r
}
