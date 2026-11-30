import { useEffect, useRef, useState } from 'react'

/**
 * 필터 버튼 하나 + 눌렀을 때 펼쳐지는 작은 패널.
 * 필터를 늘릴 때는 CommuteTab에서 <FilterPopover>를 하나 더 두면 된다.
 *   label  : 버튼에 보일 현재 값 (예: "통근 30분")
 *   active : 기본값이 아니면 true → 진하게 표시
 */
export default function FilterPopover({ label, active, children }) {
  const [open, setOpen] = useState(false)
  const ref = useRef(null)

  // 바깥을 누르거나 Esc를 누르면 닫기
  useEffect(() => {
    if (!open) return
    const onDown = e => { if (ref.current && !ref.current.contains(e.target)) setOpen(false) }
    const onKey  = e => { if (e.key === 'Escape') setOpen(false) }
    document.addEventListener('mousedown', onDown)
    document.addEventListener('keydown', onKey)
    return () => {
      document.removeEventListener('mousedown', onDown)
      document.removeEventListener('keydown', onKey)
    }
  }, [open])

  return (
    <div className="filter-pop" ref={ref}>
      <button
        type="button"
        className={`filter-chip ${active ? 'active' : ''}`}
        aria-expanded={open}
        onClick={() => setOpen(o => !o)}
      >
        {label} <span aria-hidden="true">▾</span>
      </button>
      {open && <div className="filter-panel">{children}</div>}
    </div>
  )
}
