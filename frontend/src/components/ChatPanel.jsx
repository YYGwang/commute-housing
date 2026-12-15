import { useEffect, useRef, useState } from 'react'
import { sendChatMessage } from '../api/search'
import AmenityCard from './AmenityCard'
import RecommendCard from './RecommendCard'

const WELCOME = '안녕하세요! 회사 위치, 통근 시간, 예산, 원하는 생활 환경을 편하게 말씀해 주세요. 실제 거래와 시각표 데이터로 맞는 동네를 찾아드릴게요.\n예: "강남역까지 1시간, 월세 80만 이하, 카페 많은 곳", "이 매물 주변에 뭐 있어?"'

export default function ChatPanel({ state, update }) {
  const [messages, setMessages] = useState([{ role: 'assistant', content: WELCOME }])
  const [input, setInput] = useState('')
  const [loading, setLoading] = useState(false)
  const bottomRef = useRef(null)

  useEffect(() => {
    bottomRef.current?.scrollIntoView({ behavior: 'smooth' })
  }, [messages, loading])

  async function handleSend() {
    const text = input.trim()
    if (!text || loading) return

    const nextMessages = [...messages, { role: 'user', content: text }]
    setMessages(nextMessages)
    setInput('')
    setLoading(true)

    try {
      const history = nextMessages.slice(-10).map(({ role, content }) => ({ role, content }))
      const result = await sendChatMessage(text, history, state.focusedId)
      const a = result.action
      setMessages(prev => [...prev, {
        role: 'assistant',
        content: result.reply || '(응답 없음)',
        amenity: a?.type === 'amenity_lookup' ? a : null,
        recommend: a?.recommendation ?? null,
      }])

      if (a?.type === 'commute_search') {
        update({
          mode: 'commute',
          properties: a.properties,
          areas: null, searchId: null, lastQuery: null,   // AI 상담 결과는 받은 목록으로 묶음 (동네 요약 없음)
          total: a.total ?? null,   // 추천은 전체 건수를 같이 줌, 없으면 목록 건수로 표시
          geojson: a.geojson,
          departure: a.departure,
          searchMethod: a.searchMethod,
          filters: a.filters,
          focusedId: null,
          summary: `<b>${a.filters.address}</b> 기준 ${a.filters.searchTime}분 이내 — 실거래 <span class="count">${(a.total ?? a.properties.length).toLocaleString()}건</span> (AI 상담)`,
        })
      } else if (a?.type === 'semantic_search') {
        update({
          mode: 'semantic',
          properties: a.properties,
          total: null,
          geojson: null,
          filters: a.filters,
          focusedId: null,
          summary: `"${a.filters.query}" — 실거래 <span class="count">${a.properties.length}건</span> (AI 상담)`,
        })
      }
    } catch (e) {
      setMessages(prev => [...prev, { role: 'assistant', content: `오류가 발생했어요: ${e.message}` }])
    } finally {
      setLoading(false)
    }
  }

  return (
    <div className="chat-panel">
      <div className="chat-messages">
        {messages.map((m, i) => (
          <div key={i} className={`chat-bubble ${m.role}`}>
            {m.content}
            {m.amenity && <AmenityCard data={m.amenity} />}
            {m.recommend && <RecommendCard data={m.recommend} onPick={id => update({ focusedId: id, tab: 'commute', selectedRoute: null })} />}
          </div>
        ))}
        {loading && <div className="chat-bubble assistant chat-typing">동네를 찾는 중...</div>}
        <div ref={bottomRef} />
      </div>
      <div className="chat-input-row">
        <label className="sr-only" htmlFor="chat-input">AI 상담 질문</label>
        <input
          id="chat-input" type="text"
          placeholder="예: 강남역까지 1시간, 월세 80만 이하, 카페 많은 곳"
          value={input}
          onChange={e => setInput(e.target.value)}
          onKeyDown={e => e.key === 'Enter' && handleSend()}
          disabled={loading}
        />
        <button type="button" className="chat-send-btn" onClick={handleSend} disabled={loading || state.loading}>
          전송
        </button>
      </div>
    </div>
  )
}
