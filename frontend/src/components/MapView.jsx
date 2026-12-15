import { useEffect, useRef } from 'react'
import L from 'leaflet'

// 지도는 점·영역·경로 선만 그린다. 매물 상세는 지도 팝업이 아니라 왼쪽 패널(PropertyDetail)에서 보여준다
// → 상세 창이 경로를 가리지 않게 (2026-11 결정)

// DESIGN.md 2장 색 (Leaflet 스타일은 CSS 변수를 못 읽어서 값을 직접 씀)
const C = { ink: '#1F2320', muted: '#80867D', lime: '#B8E62E', green: '#4D7C0F' }

// 지도 위에 떠 있는 것들을 비켜서 보여줄 여백 (위: 검색창·필터 두 줄, 아래: 목록 버튼, 왼쪽: 패널이 열렸을 때)
const PANEL_W = 424
const padTL = panelOpen => L.point(panelOpen ? PANEL_W + 24 : 24, 150)
const PAD_BR = L.point(24, 90)
const ZOOM_PROPERTY = 16   // 매물을 고르면 이 정도로 줌인 (골목·주변 가게가 보이는 수준)

const stopName = s => (s ?? '').replace(/\s\d{1,2}:\d{2}(:\d{2})?$/, '')   // "강남 08:51:00" → "강남"
// 외부(카카오) 가게 이름을 정보창 HTML에 넣기 전에 특수문자 처리
const esc = s => String(s ?? '').replace(/[&<>"']/g, ch => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[ch]))

/** 경로를 지도 선으로 (DESIGN.md 6장: 지하철 초록 / 버스 숯색 / 도보 회색 점선) + 타는 곳·내리는 곳 점 */
function drawRoute(layer, route, map, panelOpen, fit) {
  layer.clearLayers()
  ;(route?.경로 ?? []).forEach(l => {
    const pts = l.좌표 ?? []
    if (pts.length < 2) return
    const walk = l.수단.startsWith('도보')
    L.polyline(pts, walk
      ? { color: C.muted, weight: 3, dashArray: '4 6', opacity: 0.9, interactive: false }
      : { color: l.수단 === '지하철' ? C.green : C.ink, weight: 6, opacity: 0.85, lineCap: 'round', interactive: false },
    ).addTo(layer)
    if (!walk) {
      const name = l.노선 ? `${l.노선} ` : ''
      ;[[pts[0], `${stopName(l.탑승)} 승차`], [pts[pts.length - 1], `${stopName(l.하차)} 하차`]].forEach(([pt, label]) => {
        L.circleMarker(pt, { radius: 5, weight: 2, color: C.ink, fillColor: '#fff', fillOpacity: 1, interactive: false })
          .bindTooltip(`${name}${label}`, { permanent: true, direction: 'right', offset: [8, 0], className: 'stop-tooltip' })
          .addTo(layer)
      })
    }
  })
  // 경로 전체가 패널·검색창·목록 버튼을 비켜서 화면에 들어오게 — 가는 방법을 직접 골랐을 때만 (처음엔 매물 주변에 머무름)
  const b = layer.getBounds()
  if (fit && map && b.isValid()) {
    map.fitBounds(b, { paddingTopLeft: padTL(panelOpen), paddingBottomRight: PAD_BR, maxZoom: 16 })
  }
}

export default function MapView({ state, panelOpen = false, onSelect }) {
  const mapElRef     = useRef(null)   // 지도를 마운트할 div 참조
  const leafletMap   = useRef(null)   // L.map 인스턴스
  const isoLayer     = useRef(null)   // 통근 가능 영역 GeoJSON 레이어
  const markerGroup  = useRef(null)   // 매물 점 레이어 그룹
  const markerMap    = useRef(new Map()) // id → 점 (목록 클릭용)
  const destMarker   = useRef(null)   // 도착지(회사·학교) 표시
  const routeLayer   = useRef(null)   // 선택한 매물의 통근 경로 선
  const selectedRef  = useRef(null)   // 크게 표시 중인 점
  const placeLayer   = useRef(null)   // 주변 가게 점
  const placeMarkers = useRef(new Map()) // 가게 → 점 (목록 커서 강조용)
  const panelOpenRef = useRef(panelOpen)
  panelOpenRef.current = panelOpen
  const onSelectRef  = useRef(onSelect)
  onSelectRef.current = onSelect

  // ── 최초 지도 초기화 (마운트 시 1회만 실행) ────────────
  useEffect(() => {
    if (!mapElRef.current || leafletMap.current) return

    // 왼쪽 위는 검색창·필터가 덮으므로 확대/축소 버튼은 오른쪽 아래로
    const map = L.map(mapElRef.current, { zoomControl: false }).setView([37.498, 127.028], 12)
    L.control.zoom({ position: 'bottomright' }).addTo(map)

    // 배경 지도: 브이월드(국토교통부) 흰색 지도. 키는 frontend/.env.local 의 VITE_VWORLD_KEY, 주소 순서는 z/y/x
    // 키가 없으면 개발용으로만 OSM 흑백 처리 (OSM 기본 타일은 서비스 공개용이 아님)
    const VWORLD_KEY = import.meta.env.VITE_VWORLD_KEY
    const base = VWORLD_KEY
      ? L.tileLayer(`https://api.vworld.kr/req/wmts/1.0.0/${VWORLD_KEY}/white/{z}/{y}/{x}.png`,
          { attribution: '© 국토교통부 브이월드', minZoom: 6, maxZoom: 19 })
      : L.tileLayer('https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png',
          { attribution: '© OpenStreetMap contributors', className: 'tiles-muted' })
    base.addTo(map)

    routeLayer.current  = L.featureGroup().addTo(map)   // 매물 점보다 아래에 깔리도록 먼저 추가
    markerGroup.current = L.layerGroup().addTo(map)
    // 주변 상권 점도 여기서 만든다. 효과(useEffect) 안에서 '없으면 만들기'로 두면 개발 모드(StrictMode)가
    // 지도를 한 번 지웠다 다시 만들 때 옛 지도에 붙은 층을 계속 써서 점이 안 보였다 (2026-12 버그)
    placeLayer.current  = L.featureGroup().addTo(map)
    leafletMap.current  = map
    // 지도 칸 크기가 화면 배치 뒤에 정해지므로 한 번 다시 재서 빈 타일(회색 테두리)을 없앤다
    const t = setTimeout(() => map.invalidateSize(), 0)

    return () => {
      clearTimeout(t)
      map.remove()
      leafletMap.current = null
    }
  }, [])

  // ── 통근 가능 영역 (검색 결과 geojson 변경 시) ─
  useEffect(() => {
    const map = leafletMap.current
    if (!map) return
    if (isoLayer.current) { map.removeLayer(isoLayer.current); isoLayer.current = null }
    if (state.geojson) {
      isoLayer.current = L.geoJSON(state.geojson, {
        // DESIGN.md 7장: 영역은 --area 25%, 칸 테두리 없음
        style: { stroke: false, fillColor: '#84CC16', fillOpacity: 0.25 },
        interactive: false,
      }).addTo(map)
      map.fitBounds(isoLayer.current.getBounds(), { paddingTopLeft: padTL(panelOpenRef.current), paddingBottomRight: PAD_BR })
    }
  }, [state.geojson])

  // ── 도착지 표시 (DESIGN.md 7장: 라임 원 + 숯색 테두리, 가장 눈에 띄게) ─
  useEffect(() => {
    const map = leafletMap.current
    if (!map) return
    if (destMarker.current) { map.removeLayer(destMarker.current); destMarker.current = null }

    const { x, y } = state.departure   // 통근 검색에서 departure = 도착지 좌표
    if (state.mode !== 'commute' || !x || !y) return
    destMarker.current = L.circleMarker([y, x], {
      radius: 10, weight: 3, fillOpacity: 1, fillColor: C.lime, color: C.ink, pane: 'markerPane', interactive: false,
    })
      .bindTooltip(`도착지 · ${state.filters?.address ?? ''}`, { permanent: true, direction: 'top', offset: [0, -10], className: 'dest-tooltip' })
      .addTo(map)
  }, [state.departure, state.mode]) // eslint-disable-line react-hooks/exhaustive-deps

  // ── 매물 점 (목록 변경 시) — 누르면 왼쪽 상세 패널이 열린다 ──
  useEffect(() => {
    const map   = leafletMap.current
    const group = markerGroup.current
    if (!map || !group) return

    group.clearLayers()
    markerMap.current.clear()
    selectedRef.current = null

    state.properties.forEach(p => {
      if (!p.lat || !p.lng) return
      // DESIGN.md 7장: 월세 = 숯색 채움, 전세 = 흰 채움 + 숯색 테두리 (모양으로도 구분)
      const isMonthly = state.mode === 'semantic' || p.contract_type === '월세'
      const marker = L.circleMarker([p.lat, p.lng], {
        radius: 6, weight: 2, fillOpacity: 1,
        fillColor: isMonthly ? C.ink : '#FFFFFF',
        color: isMonthly ? '#FFFFFF' : C.ink,
      })
      marker.on('click', () => onSelectRef.current?.(p.id))
      marker.addTo(group)
      markerMap.current.set(p.id, marker)
    })

    // 자연어 검색: 결과 전체가 보이도록 지도 범위 조정
    if (state.mode === 'semantic' && state.properties.length > 0) {
      const latlngs = state.properties.filter(p => p.lat && p.lng).map(p => L.latLng(p.lat, p.lng))
      if (latlngs.length) map.fitBounds(L.latLngBounds(latlngs), { padding: [40, 40], maxZoom: 14 })
    }
  }, [state.properties, state.mode])

  // ── 선택한 매물: 점을 크게 + (경로가 오기 전엔) 그 점으로 이동 ──
  useEffect(() => {
    const map = leafletMap.current
    if (!map) return
    if (selectedRef.current) { selectedRef.current.setRadius(6); selectedRef.current = null }
    routeLayer.current?.clearLayers()

    const marker = state.focusedId != null ? markerMap.current.get(state.focusedId) : null
    if (!marker) return
    marker.setRadius(9)
    marker.bringToFront()
    selectedRef.current = marker
    map.setView(marker.getLatLng(), Math.max(map.getZoom(), ZOOM_PROPERTY), { animate: false })   // 매물 주변으로 줌인
    if (panelOpenRef.current) map.panBy([-PANEL_W / 2, 0], { animate: false })   // 패널 오른쪽 빈 곳 가운데로
  }, [state.focusedId])

  // ── 선택한 매물의 경로 선 (상세 패널이 경로를 받아오면 그린다) ──
  useEffect(() => {
    const layer = routeLayer.current
    if (!layer) return
    if (!state.selectedRoute) { layer.clearLayers(); return }
    drawRoute(layer, state.selectedRoute, leafletMap.current, panelOpenRef.current, state.fitRoute)
  }, [state.selectedRoute]) // eslint-disable-line react-hooks/exhaustive-deps

  // ── 주변 상권 (상세 패널에서 고른 업종, 카카오 실시간) — 가게 위치에 점, 커서를 올리면 정보, 누르면 네이버 지도 검색 ──
  useEffect(() => {
    const map = leafletMap.current
    if (!map) return
    const layer = placeLayer.current
    if (!layer) return
    layer.clearLayers()
    placeMarkers.current = new Map()

    const sel = state.focusedId != null ? markerMap.current.get(state.focusedId) : null
    const list = state.places?.places ?? []
    if (!sel || !list.length) return

    // 기준 반경 500m를 옅은 점선 원으로 (가게 수를 센 범위)
    L.circle(sel.getLatLng(), { radius: 500, color: C.ink, weight: 1, dashArray: '4 6', fill: false, interactive: false }).addTo(layer)

    list.forEach(pl => {
      if (pl.lat == null || pl.lng == null) return
      const m = L.circleMarker([pl.lat, pl.lng], {
        radius: 6, weight: 2, color: '#fff', fillColor: C.green, fillOpacity: 1, bubblingMouseEvents: false,
      })
      const sub = (pl.category_name ?? '').split('>').map(s => s.trim()).filter(Boolean).slice(1).join(' › ')
      m.bindTooltip(
        `<b>${esc(pl.이름)}</b><br/>${esc(sub || state.places.label)} · 직선 ${pl.거리_m}m` +
        (pl.전화 ? `<br/>${esc(pl.전화)}` : '') + (pl.링크 ? '<br/><span class="tip-hint">눌러서 네이버 지도에서 보기</span>' : ''),
        { direction: 'top', offset: [0, -6], className: 'place-tooltip' },
      )
      if (pl.링크) m.on('click', () => window.open(pl.링크, '_blank', 'noopener'))
      m.addTo(layer)
      placeMarkers.current.set(pl, m)
    })
    // 업종을 눌렀을 때: 반경 500m 원과 가게 점들이 모두 보이게 지도를 맞춤 (패널 오른쪽 빈 곳에)
    if (state.places?.fit) {
      // 원(L.circle)의 getBounds() 는 화면에 그려진 뒤에만 계산돼서 바로 부르면 에러 → 매물 중심에서 1km 사각형(반경 500m)으로 계산
      map.fitBounds(sel.getLatLng().toBounds(1000), { paddingTopLeft: padTL(panelOpenRef.current), paddingBottomRight: PAD_BR, maxZoom: 17 })
    }
  }, [state.places, state.focusedId])

  // ── 목록에서 가게에 커서 → 지도에서 그 가게 강조 ──
  useEffect(() => {
    placeMarkers.current?.forEach((m, pl) => {
      const on = pl === state.hoverPlace
      m.setRadius(on ? 9 : 6)
      if (on) { m.bringToFront(); m.openTooltip() } else m.closeTooltip()
    })
  }, [state.hoverPlace])

  // ── 동 그룹 헤더 클릭 → 해당 동의 매물들이 모두 보이도록 지도 이동/확대 ──
  useEffect(() => {
    const map = leafletMap.current
    const points = state.focusedGroup?.points
    if (!map || !points || !points.length) return
    if (points.length === 1) {
      map.setView(points[0], Math.max(map.getZoom(), 16))
    } else {
      map.fitBounds(L.latLngBounds(points), { paddingTopLeft: padTL(panelOpenRef.current), paddingBottomRight: PAD_BR, maxZoom: 16 })
    }
  }, [state.focusedGroup])

  return <div ref={mapElRef} className="map-container" />
}
