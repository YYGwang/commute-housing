import { useEffect, useMemo, useState } from 'react'
import { fetchPropertyValuation } from '../api/search'
import { dealLabel } from '../utils/format'

const MAX_VALUATION_FETCH_PER_GROUP = 15 // 그룹 펼칠 때 AI 적정가 배지 조회 상한 (과도한 요청 방지)

function formatPrice(p) {
  if (p.contract_type === '월세') {
    return `보증 ${p.deposit_man_won?.toLocaleString()} / 월 ${p.monthly_rent_man_won?.toLocaleString()}만`
  }
  return `전세 ${p.deposit_man_won?.toLocaleString()}만`
}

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

function DongGroup({ dong, items, mode, onFocus, onFocusGroup, departure, searchMethod, defaultOpen }) {
  const [open, setOpen] = useState(defaultOpen)
  const [valuations, setValuations] = useState({})

  function handleHeaderClick() {
    setOpen(o => !o)
    onFocusGroup?.(items)
  }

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
  }, [open]) // eslint-disable-line react-hooks/exhaustive-deps

  return (
    <div className="dong-group">
      <div className="dong-group-header" onClick={handleHeaderClick}>
        <span className="dong-chevron">{open ? '▾' : '▸'}</span>
        <span className="dong-name">{dong}</span>
        <span className="dong-count">{items.length}건</span>
      </div>

      {open && (
        <div className="dong-group-body">
          {items.map(p => {
            const diffPct = valuations[p.id]
            const badge = (typeof diffPct === 'number') ? badgeFromDiffPct(diffPct) : null
            const commuteMin = mode === 'commute' ? (p.commute_min ?? null) : null  // 서버 통근 계산기(GTFS) 결과
            return (
              <PropertyCard
                key={p.id} p={p} mode={mode} onFocus={onFocus}
                badge={badge} commuteMin={commuteMin}
              />
            )
          })}
        </div>
      )}
    </div>
  )
}

function SigunguGroup({ sigungu, items, dongGroups, mode, onFocus, onFocusGroup, departure, searchMethod, defaultOpen }) {
  const [open, setOpen] = useState(defaultOpen)

  function handleHeaderClick() {
    setOpen(o => !o)
    onFocusGroup?.(items)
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

export default function PropertyList({ properties, total, mode, onFocus, onFocusGroup, departure, searchMethod }) {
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
