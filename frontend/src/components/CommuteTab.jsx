import { useState } from 'react'
import { commuteSearch } from '../api/search'
import PropertyList from './PropertyList'

export default function CommuteTab({ state, update }) {
  const [address, setAddress]           = useState('')
  const [searchTime, setSearchTime]     = useState(30)
  const [searchMethod, setSearchMethod] = useState(2)
  const [contractType, setContractType] = useState('')
  const [maxDeposit, setMaxDeposit]     = useState('')
  const [maxMonthly, setMaxMonthly]     = useState('')

  async function handleSearch() {
    if (!address.trim()) { alert('주소를 입력하세요.'); return }

    update({ loading: true, error: '', summary: '검색 중...', mode: 'commute' })

    try {
      const result = await commuteSearch({
        address: address.trim(),
        searchTime,
        searchMethod,
        contractType: contractType || undefined,
        maxDeposit:   maxDeposit || undefined,
        maxMonthly:   maxMonthly || undefined,
      })
      update({
        loading:    false,
        properties: result.properties.items,
        geojson:    result.geojson,
        departure:  result.departure,
        summary:    `<b>${result.query.resolved_address}</b> 기준 ${searchTime}분 이내 — <span class="count">${result.properties.total}건</span> 매물`,
        focusedId:  null,
      })
    } catch (e) {
      update({ loading: false, error: e.message, summary: '' })
    }
  }

  return (
    <>
      <div className="panel-body">
        <div className="field">
          <label>직장 주소 / 장소명</label>
          <input
            type="text"
            placeholder="예: 강남역, 판교역, 여의도역"
            value={address}
            onChange={e => setAddress(e.target.value)}
            onKeyDown={e => e.key === 'Enter' && handleSearch()}
          />
        </div>

        <div className="field">
          <label>최대 통근 시간: {searchTime}분</label>
          <div className="range-row">
            <span>10분</span>
            <input
              type="range" min={10} max={90} step={10}
              value={searchTime}
              onChange={e => setSearchTime(Number(e.target.value))}
            />
            <span>90분</span>
          </div>
        </div>

        <div className="field">
          <label>이동 수단</label>
          <select value={searchMethod} onChange={e => setSearchMethod(Number(e.target.value))}>
            <option value={2}>지하철 + 버스</option>
            <option value={4}>지하철만</option>
            <option value={3}>버스만</option>
          </select>
        </div>

        <div className="field">
          <label>계약 유형</label>
          <div className="toggle-group">
            {[['', '전체'], ['월세', '월세'], ['전세', '전세']].map(([v, label]) => (
              <label key={v}>
                <input
                  type="radio" name="contract"
                  value={v} checked={contractType === v}
                  onChange={() => setContractType(v)}
                />
                {label}
              </label>
            ))}
          </div>
        </div>

        <div className="field">
          <label>보증금 상한 (만원)</label>
          <input
            type="number" placeholder="예: 50000 (5억)" min={0} step={1000}
            value={maxDeposit}
            onChange={e => setMaxDeposit(e.target.value)}
          />
        </div>

        <div className="field">
          <label>월세 상한 (만원)</label>
          <input
            type="number" placeholder="예: 100 (100만원)" min={0} step={10}
            value={maxMonthly}
            onChange={e => setMaxMonthly(e.target.value)}
          />
        </div>

        <button className="btn-primary" disabled={state.loading} onClick={handleSearch}>
          검색하기
        </button>
      </div>

      <div
        className="result-summary"
        dangerouslySetInnerHTML={{
          __html: state.mode === 'commute'
            ? (state.error ? `<span class="error">${state.error}</span>` : state.summary || '출발지를 입력하고 검색하세요.')
            : '출발지를 입력하고 검색하세요.',
        }}
      />

      {state.mode === 'commute' && (
        <PropertyList
          properties={state.properties}
          mode="commute"
          onFocus={id => update({ focusedId: id })}
        />
      )}
    </>
  )
}
