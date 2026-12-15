import { useRef, useState } from 'react'
import { commuteSearch, fetchDongItems } from './api/search'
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
  fitRoute: false,      // true = 경로 전체가 보이게 지도를 맞춤 (가는 방법을 직접 골랐을 때만)
  places: null,         // 상세 패널에서 고른 업종의 주변 상권 { label, places, fit } (카카오 실시간)
  hoverPlace: null,     // 커서를 올린 가게 → 지도에서 강조
  focusedGroup: null,
  areas: null,          // 통근 검색: 조건에 맞는 전체 거래의 시군구 → 행정동 요약
  searchId: null,       // 동별 거래를 더 받을 때 쓰는 검색 번호
  lastQuery: null,      // 마지막 통근 검색 조건 (검색 만료 시 다시 검색)
}

export default function App() {
  const [state, setState] = useState(initialState)
  const [listOpen, setListOpen] = useState(false)
  const [homeKey, setHomeKey] = useState(0)   // 로고를 누를 때마다 바뀜 → 검색창(Hero)을 새로 만들어 입력·대화도 비움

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
  // 서버가 다시 켜져 보관한 검색이 사라지면(410) 같은 조건으로 조용히 다시 검색해 새 번호를 받는다.
  // 동 여러 개가 동시에 410을 받아도 다시 검색은 한 번만 (진행 중인 약속을 같이 기다림)
  const refreshing = useRef(null)
  const refreshSearch = () => {
    if (!refreshing.current) {
      refreshing.current = commuteSearch(state.lastQuery)
        .then(r => { update({ searchId: r.search_id, areas: r.areas }); return r.search_id })
        .finally(() => { refreshing.current = null })
    }
    return refreshing.current
  }
  // 펼쳐서(또는 지도 원을 눌러) 받은 거래를 매물 목록에 합친다 → 지도에 점, 누르면 상세
  const addItems = items => setState(prev => {
    const have = new Set(prev.properties.map(p => p.id))
    const add = items.filter(p => !have.has(p.id))
    return add.length ? { ...prev, properties: [...prev.properties, ...add] } : prev
  })
  // 지도의 동 원을 누르면: 그 동 범위로 줌인 + 통근 가까운 순 200건을 받아 점으로 (검색이 만료됐으면 다시 검색)
  async function openArea(d) {
    update({ focusedGroup: { key: Date.now(), points: d.범위 } })
    try {
      let r
      try {
        r = await fetchDongItems({ searchId: state.searchId, dongCode: d.동_코드, limit: 200 })
      } catch (e) {
        if (e.status !== 410 || !state.lastQuery) throw e
        r = await fetchDongItems({ searchId: await refreshSearch(), dongCode: d.동_코드, limit: 200 })
      }
      addItems(r.items)
    } catch (e) {
      update({ error: e.message })
    }
  }
  // 로고 → 첫 화면: 검색 결과·선택·목록을 모두 처음 상태로 (지도는 검색 전엔 안 보이므로 같이 사라짐)
  const goHome = () => { setState(initialState); setListOpen(false); setHomeKey(k => k + 1) }

  // 검색 전: 첫 화면(직방식) / 검색 후: 화면 전체 지도 + 왼쪽 위 검색·필터 (네이버 부동산식)
  // Hero는 두 화면에서 같은 자리에 두어 입력값·대화 내용이 유지되게 한다
  return (
    <>
      <Header onHome={goHome} />
      <div className={hasSearched ? 'map-page' : 'landing'}>
        <Hero key={homeKey} state={state} update={update} overlay={hasSearched} />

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
                onAreaClick={openArea}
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
                  onRoute={(route, fit = false) => update({ selectedRoute: route, fitRoute: fit })}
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
                  areas={state.areas}
                  searchId={state.searchId}
                  onExpired={state.lastQuery ? refreshSearch : null}
                  onFocus={select}
                  onFocusGroup={points => update({ focusedGroup: { key: Date.now(), points } })}
                  // 동을 펼쳐 받은 거래를 매물 목록에 합친다 → 지도에 점이 찍히고, 눌렀을 때 상세가 열린다
                  onItems={addItems}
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
