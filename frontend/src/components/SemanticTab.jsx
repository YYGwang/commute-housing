import { useState } from 'react'
import { semanticSearch } from '../api/search'
import PropertyList from './PropertyList'

const CHIPS = ['조용한 동네 전세', '신축 소형 월세', '관악구 저렴한 전세', '강남구 넓은 전세']

export default function SemanticTab({ state, update }) {
  const [query, setQuery]   = useState('')
  const [minSim, setMinSim] = useState(0.25)

  async function handleSearch() {
    if (!query.trim()) { alert('검색어를 입력하세요.'); return }

    update({ loading: true, error: '', summary: '검색 중...', mode: 'semantic', geojson: null })

    try {
      const result = await semanticSearch({ q: query.trim(), limit: 30, minSimilarity: minSim })
      const summary = result.total === 0
        ? `"${query}" — 결과 없음. 유사도 범위를 낮춰보세요.`
        : `"${query}" — <span class="count">${result.total}건</span> 매물`

      update({ loading: false, properties: result.items, summary, focusedId: null })
    } catch (e) {
      update({ loading: false, error: e.message, summary: '' })
    }
  }

  return (
    <>
      <div className="semantic-body">
        <div className="semantic-hint">
          <strong>자연어로 원하는 집을 설명하세요.</strong><br />
          주관적인 조건을 입력하면 AI가 유사한 매물을 찾아드립니다.
        </div>

        <div className="chip-row">
          {CHIPS.map(chip => (
            <button key={chip} className="chip" onClick={() => setQuery(chip)}>
              {chip}
            </button>
          ))}
        </div>

        <textarea
          className="semantic-textarea"
          placeholder={'예: 강남구 조용한 전세\n관악구 역 가까운 소형 월세'}
          value={query}
          onChange={e => setQuery(e.target.value)}
          onKeyDown={e => { if (e.key === 'Enter' && !e.shiftKey) { e.preventDefault(); handleSearch() } }}
        />

        <div className="slider-row">
          <div className="slider-label">
            결과 범위 <span>{minSim.toFixed(2)}</span>
          </div>
          <input
            type="range" className="sim-slider"
            min={0.05} max={0.6} step={0.05}
            value={minSim}
            onChange={e => setMinSim(Number(e.target.value))}
          />
          <div className="slider-hint">
            <span>넓게 (많은 결과)</span>
            <span>좁게 (정확한 결과)</span>
          </div>
        </div>

        <button className="btn-primary" disabled={state.loading} onClick={handleSearch}>
          검색하기
        </button>
      </div>

      <div
        className="result-summary"
        dangerouslySetInnerHTML={{
          __html: state.mode === 'semantic'
            ? (state.error ? `<span class="error">${state.error}</span>` : state.summary || '자연어로 원하는 조건을 입력하세요.')
            : '자연어로 원하는 조건을 입력하세요.',
        }}
      />

      {state.mode === 'semantic' && (
        <PropertyList
          properties={state.properties}
          mode="semantic"
          onFocus={id => update({ focusedId: id })}
        />
      )}
    </>
  )
}
