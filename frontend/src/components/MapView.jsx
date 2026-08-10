import { useEffect, useRef } from 'react'
import L from 'leaflet'
import { fetchRoute } from '../api/search'

// ── 팝업 HTML 빌더 함수들 ─────────────────────────────────

function formatPrice(p) {
  return p.contract_type === '월세'
    ? `보증 ${p.deposit_man_won?.toLocaleString()}만 / 월 ${p.monthly_rent_man_won?.toLocaleString()}만`
    : `전세 ${p.deposit_man_won?.toLocaleString()}만`
}

/** description 컬럼에서 POI 파트 추출 → 태그 HTML */
function buildPoiHtml(description) {
  if (!description) return ''
  const match = description.match(/주변:\s*(.+)$/)
  if (!match) return ''

  const tags = match[1]
    .split(',')
    .map(s => s.trim())
    .filter(Boolean)
    .map(s => `<span style="display:inline-block;padding:2px 7px;border-radius:12px;font-size:11px;background:#e8f0ff;color:#4f6ef7;margin:2px 2px 0 0">${s}</span>`)
    .join('')

  return `
    <div style="margin-top:8px;padding:8px;background:#f7f8ff;border-radius:8px">
      <div style="font-size:11px;font-weight:700;color:#4f6ef7;margin-bottom:5px">📍 주변 시설</div>
      ${tags}
    </div>`
}

/** 시맨틱 유사도 배지 */
function buildSimHtml(similarity) {
  if (similarity == null) return ''
  const pct = Math.round(similarity * 100)
  return `<span style="display:inline-block;padding:3px 8px;border-radius:12px;font-size:11px;font-weight:700;background:#4f6ef7;color:#fff;margin-bottom:6px">유사도 ${pct}%</span><br/>`
}

/** 경로 정보 HTML */
function buildRouteHtml(routes) {
  if (!routes.length) return '<span style="font-size:12px;color:#aaa">경로 없음</span>'

  const ICON  = { '지하철': '🚇', '버스': '🚌', '도보': '🚶' }
  const COLOR = { '지하철': '#3f51b5', '버스': '#2e7d32', '도보': '#888' }

  return routes.slice(0, 2).map((r, i) => {
    const steps = r.steps.map(s => {
      const extra = s.stations ? ` (${s.stations}정거장)` : ''
      return `<span style="color:${COLOR[s.type]};font-size:11px">${ICON[s.type]} ${s.name} ${s.time}분${extra}</span>`
    }).join('<span style="color:#ccc;margin:0 3px">→</span>')

    return `
      <div style="${i > 0 ? 'margin-top:8px;padding-top:8px;border-top:1px dashed #eee' : ''}">
        <div style="font-size:12px;font-weight:700;color:#333;margin-bottom:4px">
          총 ${r.total_time}분 · 도보 ${Math.round(r.total_walk_m)}m
        </div>
        <div style="line-height:1.8">${steps}</div>
      </div>`
  }).join('')
}

/** 팝업 전체 HTML 조합 */
function buildPopupHtml(p, mode, routeHtml) {
  return `
    <div style="min-width:230px;max-width:280px">
      ${buildSimHtml(p.similarity)}
      <div style="font-weight:700;font-size:14px;margin-bottom:4px">${p.dong}</div>
      <div style="font-size:13px;color:#333">${formatPrice(p)}</div>
      <div style="font-size:12px;color:#777;margin-top:4px">
        ${p.area_m2 ? p.area_m2 + '㎡' : '면적 미상'}
        ${p.build_year ? ' · ' + p.build_year + '년 건축' : ''}
      </div>
      <div style="font-size:11px;color:#aaa;margin-top:2px">${p.deal_date ?? ''}</div>
      ${buildPoiHtml(p.description)}
      ${routeHtml ? `<div style="margin-top:10px;padding-top:10px;border-top:1px solid #eee">${routeHtml}</div>` : ''}
    </div>`
}

// ── 컴포넌트 ──────────────────────────────────────────────

export default function MapView({ state }) {
  const mapElRef    = useRef(null)   // 지도를 마운트할 div 참조
  const leafletMap  = useRef(null)   // L.map 인스턴스
  const isoLayer    = useRef(null)   // 이소크론 GeoJSON 레이어
  const markerGroup = useRef(null)   // 마커 레이어 그룹
  const markerMap   = useRef(new Map()) // id → 마커 매핑 (리스트 클릭용)

  // ── 최초 지도 초기화 (마운트 시 1회만 실행) ────────────
  useEffect(() => {
    if (!mapElRef.current || leafletMap.current) return

    const map = L.map(mapElRef.current).setView([37.498, 127.028], 12)
    L.tileLayer('https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png', {
      attribution: '© OpenStreetMap contributors',
    }).addTo(map)

    markerGroup.current = L.layerGroup().addTo(map)
    leafletMap.current  = map

    return () => {
      map.remove()
      leafletMap.current = null
    }
  }, [])

  // ── 이소크론 업데이트 (통근 검색 결과 geojson 변경 시) ─
  useEffect(() => {
    const map = leafletMap.current
    if (!map) return

    if (isoLayer.current) { map.removeLayer(isoLayer.current); isoLayer.current = null }

    if (state.geojson) {
      isoLayer.current = L.geoJSON(state.geojson, {
        style: { color: '#4f6ef7', weight: 2, fillColor: '#4f6ef7', fillOpacity: 0.12 },
      }).addTo(map)
      map.fitBounds(isoLayer.current.getBounds(), { padding: [20, 20] })
    }
  }, [state.geojson])

  // ── 마커 업데이트 (매물 목록 변경 시) ─────────────────
  useEffect(() => {
    const map   = leafletMap.current
    const group = markerGroup.current
    if (!map || !group) return

    group.clearLayers()
    markerMap.current.clear()

    state.properties.forEach(p => {
      if (!p.lat || !p.lng) return

      // 검색 모드에 따라 마커 색상 구분
      const fillColor = state.mode === 'semantic'
        ? '#7c5ff5'
        : (p.contract_type === '월세' ? '#ff7043' : '#43a047')

      const marker = L.circleMarker([p.lat, p.lng], {
        radius: 7, fillColor, color: '#fff', weight: 2, fillOpacity: 0.9,
      })

      // 초기 팝업 (경로 로딩 중 상태)
      const initialRoute = state.mode === 'commute'
        ? '<span style="font-size:12px;color:#aaa">경로 조회 중...</span>'
        : ''
      marker.bindPopup(buildPopupHtml(p, state.mode, initialRoute), { maxWidth: 300 })

      // 통근 모드: 팝업 열릴 때 경로 비동기 조회
      if (state.mode === 'commute' && state.departure.x) {
        let loaded = false
        marker.on('popupopen', async () => {
          if (loaded) return
          loaded = true
          try {
            const { routes } = await fetchRoute({
              sx: p.lng, sy: p.lat,
              ex: state.departure.x, ey: state.departure.y,
            })
            marker.setPopupContent(buildPopupHtml(p, state.mode, buildRouteHtml(routes)))
          } catch {
            marker.setPopupContent(buildPopupHtml(p, state.mode,
              '<span style="font-size:11px;color:#e53935">경로 조회 실패</span>'))
          }
        })
      }

      marker.addTo(group)
      markerMap.current.set(p.id, marker)
    })

    // 시맨틱 검색: 결과 전체가 보이도록 지도 범위 조정
    if (state.mode === 'semantic' && state.properties.length > 0) {
      const latlngs = state.properties
        .filter(p => p.lat && p.lng)
        .map(p => L.latLng(p.lat, p.lng))
      if (latlngs.length) {
        map.fitBounds(L.latLngBounds(latlngs), { padding: [40, 40], maxZoom: 14 })
      }
    }
  }, [state.properties, state.mode]) // eslint-disable-line react-hooks/exhaustive-deps

  // ── 리스트 클릭 → 해당 마커 팝업 열기 ────────────────
  useEffect(() => {
    if (state.focusedId == null) return
    const marker = markerMap.current.get(state.focusedId)
    const map    = leafletMap.current
    if (!marker || !map) return

    map.setView(marker.getLatLng(), Math.max(map.getZoom(), 15))
    marker.openPopup()
  }, [state.focusedId])

  return <div ref={mapElRef} className="map-container" />
}
