import { useState } from 'react'
import Panel from './components/Panel'
import MapView from './components/MapView'

const initialState = {
  mode: 'commute',
  loading: false,
  properties: [],
  geojson: null,
  departure: { x: 0, y: 0 },
  summary: '',
  error: '',
  focusedId: null,
}

export default function App() {
  const [state, setState] = useState(initialState)

  // 상태 일부만 업데이트하는 헬퍼
  const update = (patch) => setState(prev => ({ ...prev, ...patch }))

  return (
    <>
      <Panel state={state} update={update} />
      <MapView state={state} />

      {/* 로딩 오버레이 */}
      <div className={`loading-overlay ${state.loading ? 'show' : ''}`}>
        <div className="spinner" />
        <p>{state.mode === 'commute' ? '이소크론 계산 중...' : '임베딩 검색 중...'}</p>
      </div>
    </>
  )
}
