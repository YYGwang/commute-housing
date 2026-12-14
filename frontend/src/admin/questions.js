// 질문지 — docs/질문지_초안.md v0.2 와 같은 내용.
// 질문을 추가·수정할 때는 여기 한 곳만 고치면 관리자 페이지에 바로 반영된다.
//
//   step    : 'house'(집 조건) | 'commute'(통근) | 'life'(생활)
//   type    : 'single'(하나 고르기) | 'multi'(여러 개) | 'text'(입력)
//   data    : 'ok'(지금 데이터로 가능) | 'partial'(일부·대체) | 'none'(데이터 없음)
//   source  : 이 답을 분석할 때 쓰는 데이터 (관리자 확인용)
//   showIf  : (answers) => boolean — 조건부 질문

export const STEPS = [
  { id: 'house',   title: '집 조건', desc: '조건에 맞는 거래가 DB에 실제로 있는지 점검' },
  { id: 'commute', title: '통근',   desc: '시간 안에 오는 교통편·동네 확인 (네이버 지도와 비교)' },
  { id: 'life',    title: '생활',   desc: '생활 선호를 가게 수·상권으로 분석' },
]

export const QUESTIONS = [
  // ── 1단계 집 조건 ─────────────────────────
  { id: 'contract', step: 'house', text: '전세예요, 월세예요?', type: 'single', data: 'ok', source: '계약 유형',
    options: [['월세', '월세'], ['전세', '전세'], ['둘다', '둘 다']] },
  { id: 'deposit', step: 'house', text: '보증금은 얼마까지 돼요?', type: 'single', data: 'ok', source: '보증금',
    options: [[500, '500만'], [1000, '1천만'], [3000, '3천만'], [5000, '5천만'], [10000, '1억'], [20000, '2억'], [null, '3억 이상 (상한 없음)']] },
  { id: 'monthly', step: 'house', text: '월세는 얼마까지 돼요?', type: 'single', data: 'ok', source: '월세',
    showIf: a => a.contract !== '전세',
    options: [[40, '40만'], [50, '50만'], [60, '60만'], [70, '70만'], [80, '80만'], [100, '100만'], [null, '상관없음']] },
  { id: 'area', step: 'house', text: '어느 정도 넓이가 필요해요?', type: 'single', data: 'partial', source: '전용면적 (방 개수 정보 없음)',
    options: [['~20', '원룸 (20㎡ 안팎)'], ['20-33', '넓은 원룸 (20~33㎡)'], ['33-50', '투룸급 (33~50㎡)'], ['50~', '더 넓게 (50㎡~)'], [null, '상관없음']] },
  { id: 'newness', step: 'house', text: '신축이 좋아요?', type: 'single', data: 'ok', source: '건축연도',
    options: [[null, '상관없음'], [10, '10년 이내'], [5, '5년 이내']] },
  { id: 'floor', step: 'house', text: '반지하·1층은 괜찮아요?', type: 'single', data: 'ok', source: '층',
    options: [[null, '괜찮음'], [1, '반지하 제외'], [2, '2층 이상만']] },
  { id: 'house_type', step: 'house', text: '집 종류는요?', type: 'multi', data: 'partial', source: '빌라(다세대·연립)만 있음',
    options: [['빌라', '빌라 (다세대·연립)'], ['오피스텔', '오피스텔'], ['아파트', '아파트']] },

  // ── 2단계 통근 ───────────────────────────
  { id: 'dest', step: 'commute', text: '매일 가는 곳이 어디예요?', type: 'text', data: 'ok', source: '카카오 장소 검색 (실시간)',
    placeholder: '예: 강남역, 판교테크노밸리' },
  { id: 'minutes', step: 'commute', text: '최대 몇 분까지 괜찮아요?', type: 'single', data: 'ok', source: '시각표 통근 계산',
    options: [[30, '30분'], [45, '45분'], [60, '60분'], [75, '75분'], [90, '90분']] },
  { id: 'arrive', step: 'commute', text: '몇 시까지 도착해야 해요?', type: 'single', data: 'partial', source: '시각표 (지금은 9시 고정)',
    options: [['08:00', '8시'], ['09:00', '9시'], ['10:00', '10시'], ['flex', '유연근무']] },
  { id: 'mode', step: 'commute', text: '버스 타는 것 괜찮아요?', type: 'single', data: 'ok', source: '이동 수단',
    options: [[4, '지하철만'], [2, '버스도 괜찮음'], [3, '버스만']] },
  { id: 'transfers', step: 'commute', text: '환승은 몇 번까지 괜찮아요?', type: 'single', data: 'partial', source: '경로 구간 수 (필터 새로 필요)',
    options: [[0, '0번'], [1, '1번'], [null, '2번 이상도 OK']] },

  // ── 3단계 생활 (계속 추가 예정) ────────────
  { id: 'meal', step: 'life', text: '밥은 주로 어떻게 해요?', type: 'single', data: 'ok', source: '마트·반찬가게 수 vs 음식점·편의점 수 (상가정보)',
    options: [['cook', '집에서 해 먹음'], ['half', '반반'], ['eatout', '주로 사 먹음·배달']] },
  { id: 'food', step: 'life', text: '즐겨 먹는 음식은요?', type: 'multi', data: 'ok', source: '업종별 가게 수 (상가정보)',
    options: [['korean', '한식'], ['chinese', '중식'], ['japanese', '일식'], ['western', '양식'], ['bunsik', '분식'], ['any', '상관없음']] },
  { id: 'nearby', step: 'life', text: '집 근처에 꼭 있었으면 하는 곳은?', type: 'multi', data: 'ok', source: '업종별 가게 수 (상가정보 18종)',
    options: [['cafe', '카페'], ['convenience', '편의점'], ['gym', '헬스장'], ['yoga', '요가·필라테스'], ['clinic', '병원·약국'], ['laundry', '세탁소'], ['study_cafe', '스터디카페']] },
  { id: 'vibe', step: 'life', text: '동네 분위기는요?', type: 'single', data: 'none', source: '점수에서 뺌 (느낌 평가는 나중에 디벨롭)',
    options: [['quiet', '조용한 곳'], [null, '상관없음'], ['lively', '번화한 곳']] },
  { id: 'slope', step: 'life', text: '오르막길은 괜찮아요?', type: 'single', data: 'partial', source: '경사도 (관악구만)',
    options: [[null, '괜찮음'], ['avoid', '피하고 싶음']] },
  { id: 'walk', step: 'life', text: '역이나 정류장까지 걷는 거리는요?', type: 'single', data: 'ok', source: '건물–역·정류장 거리 (그래프)',
    options: [[5, '5분 이내'], [10, '10분 이내'], [null, '상관없음']] },
  { id: 'park', step: 'life', text: '산책·러닝할 곳이 필요해요?', type: 'single', data: 'none', source: '공원·러닝 코스 (데이터 없음)',
    options: [['need', '필요'], [null, '상관없음']] },
]

export const DATA_LABEL = { ok: '데이터 있음', partial: '일부·대체', none: '데이터 없음' }
