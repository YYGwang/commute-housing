import { useEffect, useState } from 'react'
import { fetchRouteOptions, fetchPropertyValuation, fetchAmenities } from '../api/search'
import { dealLabel } from '../utils/format'

// 지도 팝업 대신 왼쪽 패널에 보여주는 매물 상세 — 지도는 경로 선만 보이게 (네이버 부동산 "매물 목록" 패널 참고)

function formatPrice(p) {
  return p.contract_type === '월세'
    ? `보증 ${p.deposit_man_won?.toLocaleString()}만 / 월 ${p.monthly_rent_man_won?.toLocaleString()}만`
    : `전세 ${p.deposit_man_won?.toLocaleString()}만`
}

const stopName = s => (s ?? '').replace(/\s\d{1,2}:\d{2}(:\d{2})?$/, '')   // "강남 08:51:00" → "강남"

/** 경로를 세로 단계로: 구간마다 색 점 + 설명 (DESIGN.md 6장 색: 지하철 초록 / 버스 숯색 / 도보 회색) */
function RouteSteps({ route }) {
  const legs = (route?.경로 ?? []).filter(l => !(l.수단.startsWith('도보') && l.분 === 0))
  if (!legs.length) return <p className="detail-muted">경로 없음</p>
  return (
    <ol className="route-steps">
      {legs.map((l, i) => {
        const kind = l.수단 === '지하철' ? 'subway' : l.수단 === '버스' ? 'bus' : 'walk'
        return (
          <li key={i} className={`route-step ${kind}`}>
            <span className="route-dot" aria-hidden="true" />
            <div>
              <div className="route-step-title">
                {kind === 'walk' ? l.수단 : `${l.수단} ${l.노선 ?? ''}`} <b>{l.분}분</b>
                {l.기다림_분 ? <span className="detail-muted"> · 대기 {l.기다림_분}분</span> : null}
              </div>
              <div className="detail-muted">
                {kind === 'walk' ? l.내용 : `${stopName(l.탑승)} 승차 → ${stopName(l.하차)} 하차`}
              </div>
            </div>
          </li>
        )
      })}
    </ol>
  )
}

/** 가는 방법 고르기 — 가장 빠름 / 환승 적은 순 / 지하철만 / 버스만. 고르면 지도 경로선도 바뀐다 */
function RouteOptions({ options, sel, onSelect }) {
  if (options.length < 2) return null
  return (
    <div className="route-options" role="radiogroup" aria-label="가는 방법">
      {options.map((o, i) => (
        <button type="button" key={i} role="radio" aria-checked={sel === i}
          className={`route-option ${sel === i ? 'active' : ''}`} onClick={() => onSelect(i)}>
          <span className="route-option-name">{o.이름}</span>
          <span><b>{o.소요_분}분</b> · 걷기 {o.도보_분}분</span>
        </button>
      ))}
    </div>
  )
}

const PLACE_ORDER =['편의점', '음식점', '카페', '지하철역', '대형마트']
const subCategory = c => (c ?? '').split('>').map(s => s.trim()).filter(Boolean).slice(1).join(' › ')

/**
 * 주변 상권 (카카오 실시간 — 저장하지 않음). 업종에 커서를 올리면 지도에 그 업종 가게가 점으로 뜨고,
 * 누르면 목록이 펼쳐지며 지도가 반경 500m에 맞춰진다. 가게 이름에 커서를 올리면 지도에서 그 가게가 강조된다.
 */
function PlacesSection({ data, onShow, onHover }) {
  const [pinned, setPinned] = useState(null)       // 눌러서 펼친 업종
  const [cuisine, setCuisine] = useState(null)     // 음식점 세부 분류
  const cats = PLACE_ORDER.filter(k => data[k] && !data[k].error)
  if (!cats.length) return <p className="detail-muted">주변 상권 정보를 불러오지 못했어요</p>

  const placesOf = k => (k === '음식점' && cuisine ? data[k].세부분류?.[cuisine] ?? [] : data[k].장소)
  // fit: true = 지도를 반경 원에 맞춤 (눌렀을 때만. 커서만 올렸을 때 지도가 움직이면 어지러움)
  const show = (k, fit = false) => onShow(k ? { label: k, places: placesOf(k), fit } : null)

  return (
    <div className="places" onMouseLeave={() => show(pinned)}>
      {cats.map(k => {
        const c = data[k]
        const open = pinned === k
        return (
          <div key={k} className="place-cat">
            <button
              type="button" className={`place-cat-btn ${open ? 'active' : ''}`} aria-expanded={open}
              onMouseEnter={() => show(k)}
              onClick={() => { const next = open ? null : k; setPinned(next); setCuisine(null); show(next, true) }}
            >
              <span>{k}</span>
              <span><b>{c.개수.toLocaleString()}곳</b> <span aria-hidden="true">{open ? '▾' : '▸'}</span></span>
            </button>

            {open && (
              <div className="place-list">
                {k === '음식점' && c.세부분류 && (
                  <div className="place-chips">
                    {[null, ...Object.keys(c.세부분류)].map(cu => (
                      <button type="button" key={cu ?? '전체'} className={`place-chip ${cuisine === cu ? 'active' : ''}`}
                        onClick={() => { setCuisine(cu); onShow({ label: k, places: cu ? c.세부분류[cu] : c.장소 }) }}>
                        {cu ?? '전체'}{cu ? ` ${c.세부분류[cu].length}` : ''}
                      </button>
                    ))}
                  </div>
                )}
                <p className="detail-muted">
                  가까운 {placesOf(k).length}곳 표시{c.개수 > c.장소.length ? ` (전체 ${c.개수.toLocaleString()}곳 · 카카오는 45곳까지 알려줘요)` : ''}
                </p>
                <ul>
                  {placesOf(k).map((pl, i) => (
                    <li key={`${pl.이름}-${i}`}
                      onMouseEnter={() => onHover(pl)} onMouseLeave={() => onHover(null)}>
                      <div className="place-name">{pl.이름}</div>
                      <div className="detail-muted">
                        {subCategory(pl.category_name) || k} · 직선 {pl.거리_m}m
                        {pl.링크 && <> · <a href={pl.링크} target="_blank" rel="noopener noreferrer">네이버 지도</a></>}
                      </div>
                    </li>
                  ))}
                </ul>
              </div>
            )}
          </div>
        )
      })}
      <p className="detail-muted place-note">카카오 실시간 정보예요. 업종에 커서를 올리거나 누르면 지도에 가게 위치가 표시되고, 가게 평점은 네이버 지도에서 볼 수 있어요.</p>
    </div>
  )
}

export default function PropertyDetail({ property: p, mode, departure, searchMethod, onBack, onClose, onRoute, onPlaces, onHoverPlace }) {
  const [options, setOptions] = useState(null)        // 가는 방법들. null = 불러오는 중, false = 실패
  const [sel, setSel] = useState(0)
  const route = options ? options[sel]?.경로 : options
  const [amenities, setAmenities] = useState(null)
  const [valuation, setValuation] = useState(null)

  function pick(i) {
    setSel(i)
    onRoute?.(options[i].경로, true)      // 직접 고른 경로 → 경로 전체가 보이게
  }

  useEffect(() => {
    let cancelled = false
    setOptions(null); setSel(0); setAmenities(null); setValuation(null); onRoute?.(null); onPlaces?.(null)

    if (mode === 'commute' && departure?.x) {
      fetchRouteOptions({ sx: p.lng, sy: p.lat, ex: departure.x, ey: departure.y, searchMethod })
        .then(r => {
          if (cancelled) return
          if (!r.방법?.length) { setOptions(false); return }
          setOptions(r.방법); onRoute?.(r.방법[0].경로, false)   // 처음엔 매물 주변에 머무름 (지도를 경로로 옮기지 않음)
        })
        .catch(() => { if (!cancelled) setOptions(false) })
    }
    fetchAmenities(p.lat, p.lng)
      .then(d => { if (!cancelled) setAmenities(d) })
      .catch(() => { if (!cancelled) setAmenities(false) })
    // 적정가 모델은 관악구만 학습됨 → 다른 지역은 조용히 숨김 (docs/나중에_할_일.md: 재학습 예정)
    fetchPropertyValuation(p.id)
      .then(d => { if (!cancelled) setValuation(d) })
      .catch(() => { if (!cancelled) setValuation(false) })

    return () => { cancelled = true; onPlaces?.(null); onHoverPlace?.(null) }
  }, [p.id]) // eslint-disable-line react-hooks/exhaustive-deps

  const t = valuation?.대상_매물
  return (
    <div className="detail">
      <div className="detail-head">
        <button type="button" className="icon-btn" aria-label="목록으로" onClick={onBack}>←</button>
        <span>매물 상세</span>
        <button type="button" className="icon-btn" aria-label="닫기" onClick={onClose}>×</button>
      </div>

      <div className="detail-body">
        <span className={`prop-tag tag-${p.contract_type}`}>{p.contract_type}</span>
        <div className="detail-price">{formatPrice(p)}</div>
        <div className="detail-sub">
          {p.dong}{p.area_m2 ? ` · ${p.area_m2}㎡` : ''}{p.build_year ? ` · ${p.build_year}년` : ''}{p.floor ? ` · ${p.floor}층` : ''}
        </div>
        {dealLabel(p.deal_date) && <div className="detail-sub">{dealLabel(p.deal_date)}</div>}

        {mode === 'commute' && (
          <section className="detail-section">
            <h3>통근 {route ? <b className="detail-min">{route.소요_분}분</b> : null}
              <span className="detail-muted"> · 평일 오전 9시 도착 기준</span></h3>
            {options === null && <p className="detail-muted">가는 방법 찾는 중...</p>}
            {options === false && <p className="detail-error">경로를 불러오지 못했어요</p>}
            {options && <RouteOptions options={options} sel={sel} onSelect={pick} />}
            {route && <RouteSteps route={route} />}
          </section>
        )}

        {t && (
          <section className="detail-section">
            <h3>AI 적정가 분석</h3>
            <p>모델 예측 월세 <b>{t.모델예측월세_만원}만</b> · 실제 <b>{t.실제월세_만원}만</b>
              {' '}({t.차이_만원 > 0 ? '예측보다 높음' : '예측보다 낮음'} {Math.abs(t.차이비율_퍼센트)}%)</p>
            {valuation.ai_report && <p className="detail-muted">{valuation.ai_report}</p>}
          </section>
        )}

        <section className="detail-section">
          <h3>주변 상권 <span className="detail-muted">· 반경 {amenities?.반경_m ?? 500}m</span></h3>
          {amenities === null && <p className="detail-muted">주변 상권 불러오는 중...</p>}
          {amenities === false && <p className="detail-error">주변 상권을 불러오지 못했어요</p>}
          {amenities && <PlacesSection data={amenities.상권_정보} onShow={v => onPlaces?.(v)} onHover={v => onHoverPlace?.(v)} />}
        </section>
      </div>
    </div>
  )
}
