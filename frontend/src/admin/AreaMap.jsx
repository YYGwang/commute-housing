import { useEffect, useRef } from 'react'
import L from 'leaflet'

// 추천 Top 10 생활권(H3 육각형)을 지도에 그린다 — 순위 번호 + 도착지. 누르면 그 순위를 펼친다.
// 경계 좌표는 백엔드가 계산해서 보냄 (app/services/h3_areas.py) → 프론트에는 h3 라이브러리가 필요 없다.

export default function AreaMap({ res, open, onOpen }) {
  const el = useRef(null)
  const map = useRef(null)
  const layer = useRef(null)

  useEffect(() => {
    const m = L.map(el.current, { zoomControl: true, attributionControl: true })
    const KEY = import.meta.env.VITE_VWORLD_KEY
    ;(KEY
      ? L.tileLayer(`https://api.vworld.kr/req/wmts/1.0.0/${KEY}/white/{z}/{y}/{x}.png`, { attribution: '© 국토교통부 브이월드', minZoom: 6, maxZoom: 19 })
      : L.tileLayer('https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png', { attribution: '© OpenStreetMap contributors', className: 'tiles-muted' })
    ).addTo(m)
    layer.current = L.featureGroup().addTo(m)
    map.current = m
    return () => { m.remove(); map.current = null }
  }, [])

  useEffect(() => {
    const m = map.current
    if (!m) return
    layer.current.clearLayers()
    const [dl, dg] = res.도착지_좌표
    L.circleMarker([dl, dg], { radius: 7, color: '#1F2320', weight: 3, fillColor: '#B8E62E', fillOpacity: 1 })
      .bindTooltip(`도착지 · ${res.도착지}`, { permanent: true, direction: 'top', className: 'dest-tooltip' })
      .addTo(layer.current)
    for (const t of res.top) {
      if (!t.생활권) continue
      const on = open === t.순위
      L.polygon(t.생활권.경계, {
        color: on ? '#1F2320' : '#4D7C0F', weight: on ? 3 : 1.5,
        fillColor: '#84CC16', fillOpacity: on ? 0.45 : 0.22,
      })
        .bindTooltip(`${t.순위}`, { permanent: true, direction: 'center', className: 'area-rank' })
        .on('click', () => onOpen(t.순위))
        .addTo(layer.current)
    }
    m.invalidateSize()
    m.fitBounds(layer.current.getBounds(), { padding: [24, 24], maxZoom: 15 })
  }, [res, open, onOpen])

  return <div ref={el} className="adm-map" />
}
