import { useState } from 'react'
import { commuteSearch } from '../api/search'
import FilterPopover from './FilterPopover'

const METHOD_OPTIONS = [
  [2, '지하철+버스'],
  [4, '지하철만'],
  [3, '버스만'],
]
const CONTRACT_OPTIONS = [['', '전체'], ['월세', '월세'], ['전세', '전세']]

// 추가 필터 — 실거래 신고 데이터에 있는 항목만 (방 개수·관리비·방향은 데이터에 없음)
// 각 항목: [화면 이름, 버튼에 보일 짧은 이름, 서버로 보낼 값]
const EXTRA_FILTERS = [
  { key: 'area', title: '면적', help: '방 개수 정보가 없어서 전용면적으로 골라요.', options: [
    ['전체', null, {}],
    ['20㎡ 미만 (6평 미만)', '~20㎡', { max_area: 20 }],
    ['20~33㎡ (6~10평)', '20~33㎡', { min_area: 20, max_area: 33 }],
    ['33~50㎡ (10~15평)', '33~50㎡', { min_area: 33, max_area: 50 }],
    ['50~66㎡ (15~20평)', '50~66㎡', { min_area: 50, max_area: 66 }],
    ['66㎡ 이상 (20평 이상)', '66㎡~', { min_area: 66 }],
  ] },
  { key: 'house', title: '주택 유형', help: '지금은 빌라(다세대·연립) 실거래만 있어요.', options: [
    ['전체', null, {}], ['다세대', '다세대', { house_type: '다세대' }], ['연립', '연립', { house_type: '연립' }],
  ] },
  { key: 'year', title: '건축연도', options: [
    ['전체', null, {}],
    ['2020년 이후', '2020년~', { min_build_year: 2020 }], ['2015년 이후', '2015년~', { min_build_year: 2015 }],
    ['2010년 이후', '2010년~', { min_build_year: 2010 }], ['2000년 이후', '2000년~', { min_build_year: 2000 }],
  ] },
  { key: 'floor', title: '층', help: '방향 정보는 데이터에 없어요.', options: [
    ['전체', null, {}], ['반지하 제외', '반지하 제외', { min_floor: 1 }], ['2층 이상', '2층~', { min_floor: 2 }],
  ] },
  { key: 'deal', title: '거래 시점', help: '데이터의 가장 최근 계약일 기준이에요.', options: [
    ['전체', null, {}], ['최근 3개월', '최근 3개월', { deal_months: 3 }],
    ['최근 6개월', '최근 6개월', { deal_months: 6 }], ['최근 1년', '최근 1년', { deal_months: 12 }],
  ] },
]

// 만원 → "5억", "1억 5,000만", "3,000만"
function man(v) {
  const n = Number(v)
  const eok = Math.floor(n / 10000), rest = n % 10000
  if (!eok) return `${rest.toLocaleString()}만`
  return rest ? `${eok}억 ${rest.toLocaleString()}만` : `${eok}억`
}

export default function CommuteTab({ state, update }) {
  const [address, setAddress]           = useState('')
  const [searchTime, setSearchTime]     = useState(30)
  const [searchMethod, setSearchMethod] = useState(2)
  const [contractType, setContractType] = useState('')
  const [maxDeposit, setMaxDeposit]     = useState('')
  const [maxMonthly, setMaxMonthly]     = useState('')
  const [picked, setPicked]             = useState({})   // 추가 필터: { area: 2, house: 1, ... } (옵션 번호, 0 = 전체)

  async function handleSearch() {
    if (!address.trim()) { alert('주소를 입력하세요.'); return }

    update({ loading: true, error: '', summary: '검색 중...', mode: 'commute' })

    try {
      const query = {
        address: address.trim(),
        searchTime,
        searchMethod,
        contractType: contractType || undefined,
        maxDeposit:   maxDeposit || undefined,
        maxMonthly:   maxMonthly || undefined,
        extra: Object.assign({}, ...EXTRA_FILTERS.map(f => f.options[picked[f.key] ?? 0][2])),
      }
      const result = await commuteSearch(query)
      update({
        loading:    false,
        properties: result.properties.items,
        areas:      result.areas,       // 전체 거래의 시군구 → 행정동 요약 (목록)
        searchId:   result.search_id,   // 동을 펼칠 때 그 동 거래를 받아오는 번호
        lastQuery:  query,              // 검색이 만료(410)되면 같은 조건으로 다시 검색할 때 씀
        total:      result.properties.total,   // 조건에 맞는 전체 건수 (목록에는 가까운 순 일부만 옴)
        geojson:    result.geojson,
        departure:  result.departure,
        searchMethod,
        filters: {
          address: result.query.resolved_address,
          searchTime,
          contractType: contractType || null,
          maxDeposit: maxDeposit || null,
          maxMonthly: maxMonthly || null,
        },
        summary:    `<b>${result.query.resolved_address}</b> 기준 ${searchTime}분 이내 (평일 오전 9시 도착 기준) — 실거래 <span class="count">${result.properties.total.toLocaleString()}건</span>${result.properties.total > result.properties.returned ? ` (가까운 순 ${result.properties.returned}건 표시)` : ''}`,
        focusedId:  null,
      })
    } catch (e) {
      update({ loading: false, error: e.message, summary: '' })
    }
  }

  const budgetLabel = [maxDeposit && `보증금 ~${man(maxDeposit)}`, maxMonthly && `월 ~${man(maxMonthly)}`].filter(Boolean).join(' · ') || '예산'

  // 가운데 검색창 하나 + 아래 필터 버튼 줄 (필터는 FilterPopover를 하나씩 늘려가면 됨)
  return (
    <div className="search-area">
      <form className="search-bar" onSubmit={e => { e.preventDefault(); handleSearch() }}>
        <label className="sr-only" htmlFor="dest">회사·학교 위치 (도착지)</label>
        <input
          id="dest" type="text"
          placeholder="회사나 학교 위치 (예: 강남역, 판교테크노밸리)"
          value={address}
          onChange={e => setAddress(e.target.value)}
        />
        <button type="submit" className="search-btn" disabled={state.loading}>집 찾기</button>
      </form>

      <div className="filter-row">
        <FilterPopover label={`통근 ${searchTime}분`}>
          <div className="slider-block">
            <div className="value-line"><span>최대 통근시간</span><b>{searchTime}분</b></div>
            <input
              aria-label="최대 통근시간" type="range" min={10} max={90} step={10}
              value={searchTime}
              onChange={e => setSearchTime(Number(e.target.value))}
            />
            <div className="tick-row"><span>10분</span><span>30분</span><span>60분</span><span>90분</span></div>
          </div>
          <p className="filter-help">평일 오전 9시에 도착하는 기준이에요.</p>
        </FilterPopover>

        <FilterPopover label={METHOD_OPTIONS.find(([v]) => v === searchMethod)[1]} active={searchMethod !== 2}>
          <div className="option-list" role="radiogroup" aria-label="이동 수단">
            {METHOD_OPTIONS.map(([v, label]) => (
              <button
                type="button" key={v} role="radio" aria-checked={searchMethod === v}
                className={`option ${searchMethod === v ? 'active' : ''}`}
                onClick={() => setSearchMethod(v)}
              >
                {label}
              </button>
            ))}
          </div>
        </FilterPopover>

        <FilterPopover label={contractType ? contractType : '월세·전세'} active={!!contractType}>
          <div className="option-list" role="radiogroup" aria-label="계약 유형">
            {CONTRACT_OPTIONS.map(([v, label]) => (
              <button
                type="button" key={v} role="radio" aria-checked={contractType === v}
                className={`option ${contractType === v ? 'active' : ''}`}
                onClick={() => setContractType(v)}
              >
                {label}
              </button>
            ))}
          </div>
        </FilterPopover>

        <FilterPopover label={budgetLabel} active={!!(maxDeposit || maxMonthly)}>
          <div className="field">
            <label htmlFor="max-deposit">보증금 상한 (만원)</label>
            <input
              id="max-deposit" type="number" placeholder="예: 50000 (5억)" min={0} step={1000}
              value={maxDeposit}
              onChange={e => setMaxDeposit(e.target.value)}
            />
          </div>
          <div className="field" style={{ marginBottom: 0 }}>
            <label htmlFor="max-monthly">월세 상한 (만원)</label>
            <input
              id="max-monthly" type="number" placeholder="예: 100 (100만원)" min={0} step={10}
              value={maxMonthly}
              onChange={e => setMaxMonthly(e.target.value)}
            />
          </div>
        </FilterPopover>

        {EXTRA_FILTERS.map(f => {
          const sel = picked[f.key] ?? 0
          return (
            <FilterPopover key={f.key} label={f.options[sel][1] ?? f.title} active={sel !== 0}>
              <div className="option-list" role="radiogroup" aria-label={f.title}>
                {f.options.map(([label], i) => (
                  <button
                    type="button" key={label} role="radio" aria-checked={sel === i}
                    className={`option ${sel === i ? 'active' : ''}`}
                    onClick={() => setPicked(p => ({ ...p, [f.key]: i }))}
                  >
                    {label}
                  </button>
                ))}
              </div>
              {f.help && <p className="filter-help">{f.help}</p>}
            </FilterPopover>
          )
        })}

        {Object.values(picked).some(Boolean) && (
          <button type="button" className="filter-reset" onClick={() => setPicked({})}>필터 초기화</button>
        )}
      </div>
    </div>
  )
}
