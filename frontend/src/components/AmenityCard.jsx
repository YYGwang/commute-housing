import { useState } from 'react'

const AMENITY_ORDER = ['편의점', '음식점', '카페', '지하철역', '대형마트']

function PlaceList({ places }) {
  if (!places || !places.length) {
    return <div className="amenity-empty">결과 없음</div>
  }
  return (
    <>
      {places.map((p, i) => (
        <div key={i} className="amenity-place">
          {p.이름} <span className="amenity-dist">· 직선 {p.거리_m}m</span>
        </div>
      ))}
    </>
  )
}

function AccordionRow({ label, count, children, indent = false }) {
  const [open, setOpen] = useState(false)
  return (
    <div className={`amenity-row ${indent ? 'amenity-row-indent' : ''}`}>
      <button type="button" className="amenity-toggle" onClick={() => setOpen(o => !o)}>
        <span>{label}</span>
        <span className="amenity-count">
          {count} <span className="amenity-arrow">{open ? '▾' : '▸'}</span>
        </span>
      </button>
      {open && <div className="amenity-panel">{children}</div>}
    </div>
  )
}

/** 챗봇 대화 안에 렌더링되는 주변 상권 아코디언 카드 (지도 팝업과 같은 카카오 실시간 데이터 사용) */
export default function AmenityCard({ data }) {
  if (!data?.amenities) return null
  const { location, radiusM, amenities } = data

  const categories = AMENITY_ORDER.filter(label => amenities[label] && !amenities[label].error)
  if (!categories.length) return null

  return (
    <div className="amenity-card">
      <div className="amenity-card-title">
        {location?.label ?? '주변'} 상권 (반경 {radiusM ?? 500}m)
      </div>
      {categories.map(label => {
        const cat = amenities[label]

        if (label === '음식점' && cat.세부분류) {
          return (
            <AccordionRow key={label} label={label} count={`${cat.개수}개`}>
              {Object.entries(cat.세부분류).map(([cuisine, places]) => (
                <AccordionRow key={cuisine} label={cuisine} count={`${places.length}곳`} indent>
                  <PlaceList places={places} />
                </AccordionRow>
              ))}
            </AccordionRow>
          )
        }

        return (
          <AccordionRow key={label} label={label} count={`${cat.개수}개`}>
            <PlaceList places={cat.장소} />
          </AccordionRow>
        )
      })}
    </div>
  )
}
