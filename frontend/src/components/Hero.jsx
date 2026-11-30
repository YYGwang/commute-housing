import CommuteTab from './CommuteTab'
import ChatPanel from './ChatPanel'

// 검색 전: 진한 띠 + 가운데 제목 + 띠에 걸친 흰 검색 카드(큰 검색창 + 필터 줄)
// 검색 후(overlay): 지도 위 왼쪽 위에 떠 있는 검색창·필터 줄 (AI 상담은 왼쪽 카드)
// 두 탭은 숨기기만 하고 내리지 않는다 → 탭을 바꾸거나 화면이 바뀌어도 입력값·대화가 유지됨
export default function Hero({ state, update, overlay }) {
  const tab = state.tab
  const setTab = t => update({ tab: t })

  return (
    <section className={`hero ${overlay ? 'overlay' : ''}`}>
      {!overlay && (
        <div className="hero-band">
          <h1>회사까지, 통근 가능한 동네를 찾아드려요</h1>
          <p>동네를 먼저 정하지 말고, 버스·지하철 통근 시간으로 정하세요.</p>
        </div>
      )}

      <div className="hero-inner">
        <div className={`search-shell ${overlay ? '' : 'raised'} ${tab === 'chat' ? 'chat-mode' : ''}`}>
          <div className="search-toggle" role="tablist">
            <button
              type="button" role="tab" aria-selected={tab === 'commute'}
              className={tab === 'commute' ? 'active' : ''}
              onClick={() => setTab('commute')}
            >
              통근 검색
            </button>
            <button
              type="button" role="tab" aria-selected={tab === 'chat'}
              className={tab === 'chat' ? 'active' : ''}
              onClick={() => setTab('chat')}
            >
              AI 상담
            </button>
          </div>

          <div hidden={tab !== 'commute'} className="tab-body"><CommuteTab state={state} update={update} /></div>
          <div hidden={tab !== 'chat'} className="tab-body"><ChatPanel state={state} update={update} /></div>
        </div>

        {(!overlay || state.error) && (
          <div
            className="result-summary"
            dangerouslySetInnerHTML={{
              __html: state.error ? `<span class="error">${state.error}</span>` : (state.summary || ''),
            }}
          />
        )}
      </div>
    </section>
  )
}
