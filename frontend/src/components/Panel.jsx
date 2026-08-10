import { useState } from 'react'
import CommuteTab from './CommuteTab'
import SemanticTab from './SemanticTab'

export default function Panel({ state, update }) {
  const [activeTab, setActiveTab] = useState('commute')

  return (
    <div className="panel">
      <div className="panel-header">
        <h1>🏠 통근 기반 주거 추천</h1>
        <p>통근 거리 검색 또는 자연어로 매물을 찾아보세요</p>
      </div>

      <div className="tab-bar">
        <button
          className={`tab-btn ${activeTab === 'commute' ? 'active' : ''}`}
          onClick={() => setActiveTab('commute')}
        >
          🚇 통근 검색
        </button>
        <button
          className={`tab-btn ${activeTab === 'semantic' ? 'active' : ''}`}
          onClick={() => setActiveTab('semantic')}
        >
          ✨ 자연어 검색
        </button>
      </div>

      <div className={`tab-panel ${activeTab === 'commute' ? 'active' : ''}`}>
        <CommuteTab state={state} update={update} />
      </div>

      <div className={`tab-panel ${activeTab === 'semantic' ? 'active' : ''}`}>
        <SemanticTab state={state} update={update} />
      </div>
    </div>
  )
}
