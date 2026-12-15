import { useEffect, useMemo, useState } from 'react'
import { fetchDongItems, fetchPropertyValuation } from '../api/search'
import { dealLabel } from '../utils/format'

const MAX_VALUATION_FETCH_PER_GROUP = 15 // 그룹 펼칠 때 AI 적정가 배지 조회 상한 (과도한 요청 방지)

function formatPrice(p) {
  if (p.contract_type === '월세') {
    return `보증 ${p.deposit_man_won?.toLocaleString()} / 월 ${p.monthly_rent_man_won?.toLocaleString()}만`
  }
  return `전세 ${p.deposit_man_won?.toLocaleString()}만`
}

const toPoints = items => items.map(p => [p.lat, p.lng]).filter(([lat, lng]) => lat && lng)

function badgeFromDiffPct(diffPct) {
  if (diffPct <= -8)  return { cls: 'good', label: `시세 대비 ${Math.abs(diffPct)}% 저렴` }
  if (diffPct >= 8)   return { cls: 'warn', label: `시세 대비 ${Math.abs(diffPct)}% 비쌈` }
  return { cls: 'fair', label: '시세와 비슷한 수준' }
}

/** 동(dong) 기준 그룹핑, 건수 많은 순 정렬 */
function groupByDong(properties) {
  const map = new Map()
  properties.forEach(p => {
    const key = p.dong || '동 정보 없음'
    if (!map.has(key)) map.set(key, [])
    map.get(key).push(p)
  })
  return [...map.entries()]
    .map(([dong, items]) => ({ dong, items }))
    .sort((a, b) => b.items.length - a.items.length)
}

/** 구(sigungu) → 동(dong) 2단계 그룹핑, 건수 많은 순 정렬 */
function groupBySigunguThenDong(properties) {
  const map = new Map()
  properties.forEach(p => {
    const key = p.sigungu || '구 정보 없음'
    if (!map.has(key)) map.set(key, [])
    map.get(key).push(p)
  })
  return [...map.entries()]
    .map(([sigungu, items]) => ({ sigungu, items, dongGroups: groupByDong(items) }))
    .sort((a, b) => b.items.length - a.items.length)
}

function PropertyCard({ p, mode, onFocus, badge, commuteMin }) {
  return (
    <div className="card" role="button" tabIndex={0} onClick={() => onFocus(p.id)}
         onKeyDown={e => e.key === 'Enter' && onFocus(p.id)}>
      <div className="card-body">
        <div className="card-top">
          <div>
            <span className={`prop-tag tag-${p.contract_type}`}>{p.contract_type}</span>
            {mode === 'semantic' && p.similarity != null && (
              <span className="sim-badge">{Math.round(p.similarity * 100)}%</span>
            )}
            <div className="price">{formatPrice(p)}</div>
            <div className="addr">
              {p.dong}
              {p.area_m2 ? ` · ${p.area_m2}㎡` : ''}
              {p.build_year ? ` · ${p.build_year}년` : ''}
            </div>
            {dealLabel(p.deal_date) && <div className="deal-date">{dealLabel(p.deal_date)}</div>}
          </div>
        </div>

        {badge && <span className={`badge ${badge.cls}`}>{badge.label}</span>}

        {commuteMin != null && (
          <div className="commute-line">
            통근 <b>{commuteMin}분</b>
          </div>
        )}
      </div>
    </div>
  )
}

/** 펼친 목록의 앞쪽 몇 건만 AI 적정가 배지를 조회 (관악구만 값이 옴) */
function useValuations(items, open, mode) {
  const [valuations, setValuations] = useState({})
  useEffect(() => {
    if (!open || mode !== 'commute') return
    const targets = items.slice(0, MAX_VALUATION_FETCH_PER_GROUP)
    let cancelled = false
    targets.forEach(async (p) => {
      if (valuations[p.id] !== undefined) return
      try {
        const data = await fetchPropertyValuation(p.id, { withAiReport: false })
        if (!cancelled) setValuations(prev => ({ ...prev, [p.id]: data.대상_매물.차이비율_퍼센트 }))
      } catch {
        if (!cancelled) setValuations(prev => ({ ...prev, [p.id]: 'none' }))
      }
    })
    return () => { cancelled = true }
  }, [open, items.length]) // eslint-disable-line react-hooks/exhaustive-deps
  return valuations
}

function Cards({ items, mode, onFocus, valuations }) {
  return items.map(p => {
    const diffPct = valuations[p.id]
    const badge = (typeof diffPct === 'number') ? badgeFromDiffPct(diffPct) : null
    const commuteMin = mode === 'commute' ? (p.commute_min ?? null) : null  // 서버 통근 계산기(GTFS) 결과
    return <PropertyCard key={p.id} p={p} mode={mode} onFocus={onFocus} badge={badge} commuteMin={commuteMin} />
  })
}

function DongGroup({ dong, items, mode, onFocus, onFocusGroup, departure, searchMethod, defaultOpen }) {
  const [open, setOpen] = useState(defaultOpen)
  const valuations = useValuations(items, open, mode)

  function handleHeaderClick() {
    setOpen(o => !o)
    onFocusGroup?.(toPoints(items))
  }

  return (
    <div className="dong-group">
      <div className="dong-group-header" onClick={handleHeaderClick}>
        <span className="dong-chevron">{open ? '▾' : '▸'}</span>
        <span className="dong-name">{dong}</span>
        <span className="dong-count">{items.length}건</span>
      </div>

      {open && (
        <div className="dong-group-body">
          <Cards items={items} mode={mode} onFocus={onFocus} valuations={valuations} />
        </div>
      )}
    </div>
  )
}

function SigunguGroup({ sigungu, items, dongGroups, mode, onFocus, onFocusGroup, departure, searchMethod, defaultOpen }) {
  const [open, setOpen] = useState(defaultOpen)

  function handleHeaderClick() {
    setOpen(o => !o)
    onFocusGroup?.(toPoints(items))
  }

  return (
    <div className="sigungu-group">
      <div className="sigungu-group-header" onClick={handleHeaderClick}>
        <span className="dong-chevron">{open ? '▾' : '▸'}</span>
        <span className="sigungu-name">{sigungu}</span>
        <span className="dong-count">{items.length}건 · {dongGroups.length}개 동</span>
      </div>

      {open && (
        <div className="sigungu-group-body">
          {dongGroups.map((g, i) => (
            <DongGroup
              key={g.dong}
              dong={g.dong}
              items={g.items}
              mode={mode}
              onFocus={onFocus}
              onFocusGroup={onFocusGroup}
              departure={departure}
              searchMethod={searchMethod}
              defaultOpen={i === 0} // 구 안에서 매물 가장 많은 동은 기본으로 펼쳐둠
             
            />
          ))}
        </div>
      )}
    </div>
  )
}

/** 동네 요약의 동 한 줄. 펼치면 그 동 거래를 서버에서 50건씩 받아온다 (통근 짧은 순) */
function AreaDong({ d, searchId, mode, onFocus, onFocusGroup, onItems, onExpired }) {
  const [open, setOpen] = useState(false)
  const [items, setItems] = useState([])
  const [next, setNext] = useState(0)          // 다음에 받을 위치. null = 다 받음
  const [loading, setLoading] = useState(false)
  const [err, setErr] = useState('')
  const valuations = useValuations(items, open, mode)

  async function load() {
    if (next == null || loading) return
    setLoading(true); setErr('')
    try {
      let r
      try {
        r = await fetchDongItems({ searchId, dongCode: d.동_코드, offset: next })
      } catch (e) {
        if (e.status !== 410 || !onExpired) throw e
        // 검색 만료(서버 재시작) → 같은 조건으로 다시 검색해 새 번호로 한 번 더
        const sid = await onExpired()
        r = await fetchDongItems({ searchId: sid, dongCode: d.동_코드, offset: next })
      }
      setItems(prev => [...prev, ...r.items])
      setNext(r.다음_offset)
      onItems?.(r.items)                     // 지도 점·상세 패널에서 쓸 수 있게 앱 목록에 합침
    } catch (e) {
      setErr(e.message)
    } finally {
      setLoading(false)
    }
  }

  function toggle() {
    const nowOpen = !open
    setOpen(nowOpen)
    onFocusGroup?.(d.범위)                     // 그 동 거래가 있는 범위로 지도 줌인
    if (nowOpen && !items.length) load()
  }

  return (
    <div className="dong-group">
      <div className="dong-group-header" onClick={toggle}>
        <span className="dong-chevron">{open ? '▾' : '▸'}</span>
        <span className="dong-name">{d.동}</span>
        <span className="dong-count">{d.건수.toLocaleString()}건 · 최단 {d.최단_통근_분}분</span>
      </div>
      {open && (
        <div className="dong-group-body">
          <Cards items={items} mode={mode} onFocus={onFocus} valuations={valuations} />
          {loading && <p className="detail-muted area-more">불러오는 중...</p>}
          {err && <p className="detail-error area-more">{err}</p>}
          {!loading && next != null && items.length > 0 && (
            <button type="button" className="area-more-btn" onClick={load}>
              더 보기 ({items.length.toLocaleString()} / {d.건수.toLocaleString()})
            </button>
          )}
        </div>
      )}
    </div>
  )
}

function AreaSigungu({ s, searchId, mode, onFocus, onFocusGroup, onItems, onExpired }) {
  const [open, setOpen] = useState(false)
  function toggle() {
    setOpen(o => !o)
    onFocusGroup?.(s.동.flatMap(d => d.범위))   // 동들의 범위를 모두 담는 곳으로 줌
  }
  return (
    <div className="sigungu-group">
      <div className="sigungu-group-header" onClick={toggle}>
        <span className="dong-chevron">{open ? '▾' : '▸'}</span>
        <span className="sigungu-name">{s.시군구}</span>
        <span className="dong-count">{s.건수.toLocaleString()}건 · {s.동_수}개 동 · 최단 {s.최단_통근_분}분</span>
      </div>
      {open && (
        <div className="sigungu-group-body">
          {s.동.map(d => (
            <AreaDong key={d.동_코드} d={d} searchId={searchId} mode={mode}
              onFocus={onFocus} onFocusGroup={onFocusGroup} onItems={onItems} onExpired={onExpired} />
          ))}
        </div>
      )}
    </div>
  )
}

export default function PropertyList({ properties, total, mode, onFocus, onFocusGroup, departure, searchMethod, areas, searchId, onItems, onExpired }) {
  const groups = useMemo(
    () => (mode === 'commute' ? groupBySigunguThenDong(properties) : null),
    [properties, mode]
  )

  if (!properties.length) {
    return <div className="empty-state">조건에 맞는 매물이 없습니다.</div>
  }

  // 자연어 검색: 결과 수가 적고 유사도 순서가 중요하므로 그룹핑 없이 플랫 리스트
  if (mode !== 'commute') {
    return (
      <div>
        <div className="result-count">검색 결과 <span>{properties.length}건</span></div>
        {properties.slice(0, 50).map(p => (
          <PropertyCard key={p.id} p={p} mode={mode} onFocus={onFocus} badge={null} commuteMin={null} />
        ))}
      </div>
    )
  }

  // 통근 검색: 서버가 준 '전체 거래'의 동네 요약으로 목록을 그린다 (가까운 200건만 묶으면 동 1~2개만 보임)
  if (areas?.length && searchId) {
    const dongCount = areas.reduce((n, s) => n + s.동_수, 0)
    return (
      <div>
        <div className="result-count">
          실거래 <span>{(total ?? 0).toLocaleString()}건</span>
          <div className="result-note">평일 오전 9시 도착 기준 · {areas.length}개 시군구 · {dongCount}개 동 · 최단 통근이 짧은 동네부터</div>
        </div>
        {areas.map(s => (
          <AreaSigungu key={s.시군구} s={s} searchId={searchId} mode={mode}
            onFocus={onFocus} onFocusGroup={onFocusGroup} onItems={onItems} onExpired={onExpired} />
        ))}
      </div>
    )
  }

  // AI 상담 결과 등 동네 요약이 없을 때: 받은 목록을 구 → 동으로 묶음
  return (
    <div>
      <div className="result-count">
        실거래 <span>{(total ?? properties.length).toLocaleString()}건</span>
        {total != null && total > properties.length && (
          <span className="result-note"> · 가까운 순 {properties.length}건 표시</span>
        )}
        <div className="result-note">평일 오전 9시 도착 기준 · {groups.length}개 시군구</div>
      </div>
      {groups.map((g, i) => (
        <SigunguGroup
          key={g.sigungu}
          sigungu={g.sigungu}
          items={g.items}
          dongGroups={g.dongGroups}
          mode={mode}
          onFocus={onFocus}
          onFocusGroup={onFocusGroup}
          departure={departure}
          searchMethod={searchMethod}
          defaultOpen={i === 0} // 첫 번째(매물 가장 많은 구) 그룹은 기본으로 펼쳐둠
         
        />
      ))}
    </div>
  )
}
