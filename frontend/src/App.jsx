import { useState } from 'react'
import Header from './components/Header'
import Hero from './components/Hero'
import PropertyList from './components/PropertyList'
import PropertyDetail from './components/PropertyDetail'
import MapView from './components/MapView'

const initialState = {
  mode: 'commute',
  tab: 'commute',       // 'commute' 통근 검색 | 'chat' AI 상담
  loading: false,
  properties: [],
  total: null,          // 조건에 맞는 전체 건수 (null이면 목록 건수)
  geojson: null,
  departure: { x: 0, y: 0 },
  searchMethod: 2,
  filters: null,
  summary: '',
  error: '',
  focusedId: null,      // 선택한 매물 → 왼쪽 상세 패널
  selectedRoute: null,  // 선택한 매물의 통근 경로 (상세 패널이 받아와서 지도에 선으로 그림)
  places: null,         // 상세 패널에서 고른 업종의 주변 가게 { label, places } (카카오 실시간)
  hoverPlace: null,     // 커서를 올린 가게 → 지도에서 강조
  focusedGroup: null,
}

export default function App() {
  const [state, setState] = useState(initialState)
  const [listOpen, setListOpen] = useState(false)

  // 상태 일부만 업데이트하는 헬퍼
  const update = (patch) => setState(prev => ({ ...prev, ...patch }))

  const hasSearched = !!state.filters
  const count = (state.total ?? state.properties.length).toLocaleString()
  const selected = state.properties.find(p => p.id === state.focusedId) ?? null

  // 왼쪽 패널: 매물을 고르면 상세, 아니면 (열려 있을 때) 목록. AI 상담 중에는 상담 카드가 그 자리를 씀
  const showDetail = !!selected
  const showList = !selected && listOpen && state.tab === 'commute'
  const panelOpen = showDetail || showList

  const select = id => update({ focusedId: id, tab: 'commute', selectedRoute: null })
  const closeDetail = () => update({ focusedId: null, selectedRoute: null })

  // 검색 전: 첫 화면(직방식) / 검색 후: 화면 전체 지도 + 왼쪽 위 검색·필터 (네이버 부동산식)
  // Hero는 두 화면에서 같은 자리에 두어 입력값·대화 내용이 유지되게 한다
  return (
    <>
      <Header />
      <div className={hasSearched ? 'map-page' : 'landing'}>
        <Hero state={state} update={update} overlay={hasSearched} />

        {hasSearched && (
          <>
            <div className="map-full">
              <MapView
                state={{
                  ...state,
                  selectedRoute: selected ? state.selectedRoute : null,
                  places: selected ? state.places : null,
                  hoverPlace: selected ? state.hoverPlace : null,
                }}
                panelOpen={panelOpen}
                onSelect={select}
              />
            </div>

            {showDetail && (
              <aside className="list-panel" aria-label="매물 상세">
                <PropertyDetail
                  property={selected}
                  mode={state.mode}
                  departure={state.departure}
                  searchMethod={state.searchMethod}
                  onBack={() => { closeDetail(); setListOpen(true) }}
                  onClose={() => { closeDetail(); setListOpen(false) }}
                  onRoute={route => update({ selectedRoute: route })}
                  onPlaces={places => update({ places })}
                  onHoverPlace={hoverPlace => update({ hoverPlace })}
                />
              </aside>
            )}

            {showList && (
              <aside className="list-panel" aria-label="실거래 목록">
                <PropertyList
                  properties={state.properties}
                  total={state.total}
                  mode={state.mode}
                  onFocus={select}
                  onFocusGroup={items => update({
                    focusedGroup: { key: Date.now(), points: items.map(p => [p.lat, p.lng]).filter(([lat, lng]) => lat && lng) },
                  })}
                  departure={state.departure}
                  searchMethod={state.searchMethod}
                />
              </aside>
            )}

            <button
              type="button" className="list-toggle"
              onClick={() => {
                if (showList) { setListOpen(false); return }
                closeDetail(); update({ tab: 'commute' }); setListOpen(true)
              }}
            >
              {showList ? '목록 닫기' : <>실거래 <b>{count}건</b> 목록 보기</>}
            </button>
          </>
        )}
      </div>

      {/* 로딩 오버레이 */}
      <div className={`loading-overlay ${state.loading ? 'show' : ''}`}>
        <div className="spinner" />
        <p>{state.mode === 'commute' ? '통근 가능한 동네를 계산하는 중...' : '찾는 중...'}</p>
      </div>
    </>
  )
}
