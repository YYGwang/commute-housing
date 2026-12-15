# 집구석탐색 API 명세

작성: 2026-12-15 · 기준: `backend/app/api/routes/*.py`

> **자동 문서도 있다.** 백엔드를 켜고 `http://localhost:8000/docs` (Swagger) 에 들어가면 모든 API를 바로 눌러 볼 수 있다.
> 이 문서는 그 위에 **"화면의 어디에서 쓰는지, 무엇이 돌아오는지"** 를 사람이 읽기 좋게 정리한 것이다.

---

## 0. 공통

| 항목 | 내용 |
| --- | --- |
| 주소 | 백엔드 `http://localhost:8000`. 프론트는 `/api/...` 로 부르고 Vite가 `/api` 를 떼서 백엔드로 넘긴다 (`frontend/vite.config.js`). 예: 프론트 `/api/search/reachable-area` → 백엔드 `/search/reachable-area` |
| 형식 | 요청·응답 모두 JSON. 응답 키는 화면에 바로 쓰려고 **한글 키가 섞여 있다** (예: `소요_분`) |
| 좌표 | `x`·`lng` = 경도, `y`·`lat` = 위도 (WGS84) |
| 돈 단위 | 만 원 (`deposit_man_won: 3000` = 보증금 3천만 원) |
| 이동 수단 | `2` 지하철+버스 · `3` 버스만 · `4` 지하철만 |
| 로그인 | 관리자 API만 필요. 헤더 `Authorization: Bearer <토큰>` (토큰은 `POST /auth/login`, 8시간 유효) |

**에러 모양** (FastAPI 기본): `{"detail": "사람이 읽는 메시지"}`

| 코드 | 뜻 | 예 |
| --- | --- | --- |
| 400 | 요청 값이 이상함 | 관리자 추천에 도착지 없음 |
| 401 | 로그인 필요 (토큰 없음·만료) | "로그인이 만료됐어요. 다시 로그인해 주세요." |
| 403 | 로그인은 했지만 권한 부족 | viewer 가 판단 저장 시도 |
| 404 | 찾을 수 없음 | 도착지 주소를 못 찾음 |
| 410 | 보관한 검색 결과가 사라짐 | 서버가 다시 켜진 뒤 동 목록을 펼침 → 다시 검색 |
| 422 | 값 형식 오류 (FastAPI 자동 검사) | `search_time=200` (10~90만 허용) |
| 500 | 서버 내부 오류 | 그래프(Neo4j) 꺼짐 등 |

---

## 1. 사용자 화면에서 쓰는 API

### 1-1. 통근 검색 — `GET /search/reachable-area`
화면: 첫 화면 검색 (`frontend/src/api/search.js` `commuteSearch`) · 코드: `services/commute_search.py` `search_reachable`

도착지와 시간을 넣으면 **시간 안에 닿는 영역(지도)** 과 **그 안의 실거래(통근 시간 순)** 를 돌려준다.

| 파라미터 | 필수 | 기본 | 설명 |
| --- | --- | --- | --- |
| `address` | ✓ | | 도착지 주소·장소명 (예: 강남역) |
| `search_time` | | 30 | 최대 통근 시간(분), 10~90 |
| `search_method` | | 2 | 이동 수단 (공통 표 참고) |
| `arrive_by` | | 09:00 | 도착 시각 HH:MM |
| `contract_type` | | | `전세` / `월세` |
| `max_deposit` · `max_monthly_rent` | | | 보증금·월세 상한 (만 원) |
| `property_limit` | | 50 | 돌려줄 거래 수 (1~200). 화면은 200 |
| `house_type` | | | `다세대` / `연립` |
| `min_area` · `max_area` | | | 전용면적 범위 (㎡) |
| `min_build_year` | | | 건축연도 하한 |
| `min_floor` | | | 층 하한 (반지하 = -1) |
| `deal_months` | | | 최근 N개월 거래만 |

```json
{
  "query": { "address": "강남역", "resolved_address": "서울 강남구 …", "search_time": 30, "…": "…" },
  "departure": { "x": 127.0276, "y": 37.4979 },          // 도착지(회사) 좌표 — 이름은 예전 그대로
  "geojson": { "type": "FeatureCollection", "…": "…" },   // 시간 안에 닿는 영역
  "properties": {
    "total": 41627, "returned": 200,
    "items": [ { "id": 1, "full_address": "…", "contract_type": "월세", "deposit_man_won": 1000,
                 "monthly_rent_man_won": 60, "area_m2": 28.5, "floor": "3", "build_year": "2015",
                 "deal_date": "2026-08-21", "lat": 37.48, "lng": 126.93,
                 "admin_dong": "서원동", "admin_sigungu": "서울특별시 관악구", "commute_min": 21 } ]
  },
  "search_id": "3974ecb7a381",      // 동별 목록을 더 받을 때 쓰는 번호 (1-1b)
  "timing": { "주소": 88, "통근_계산": 0, "영역_지도": 30, "DB_조회": 4250, "DB_행_수": 193450, "매물_통근": 340, "동네_요약": 112 },  // 단계별 ms
  "areas": [                        // 조건에 맞는 '전체' 거래의 동네 요약 — 최단 통근이 짧은 순
    { "시군구": "서울특별시 관악구", "건수": 14245, "동_수": 21, "최단_통근_분": 13,
      "동": [ { "동_코드": "1162…", "동": "남현동", "건수": 1071, "건물_수": 402, "최단_통근_분": 13,
                "범위": [[37.47, 126.97], [37.48, 126.99]] } ] }
  ]
}
```
- `items` 는 통근 짧은 순 `property_limit` 건만 (지도 첫 화면 점). **목록의 동네는 `areas`** 로 그린다 (전체 거래 기준).
- 묶는 기준은 **행정동** (`admin_dong_code`). 건수·통근 분은 가격 통계가 아니다.

### 1-1b. 동별 거래 — `GET /search/reachable-area/dong`
화면: 목록에서 동을 펼칠 때·"더 보기" (`fetchDongItems`) · 코드: `commute_search.dong_items`

| 파라미터 | 필수 | 기본 | 설명 |
| --- | --- | --- | --- |
| `search_id` | ✓ | | 1-1 응답의 `search_id` |
| `dong_code` | ✓ | | `areas[].동[].동_코드` |
| `offset` · `limit` | | 0 · 50 | 몇 번째부터 몇 건 (limit 최대 200) |

```json
{ "동_코드": "1162…", "전체": 1071, "items": [ { "id": 123, "…": "1-1 items 와 같은 모양", "commute_min": 13 } ], "다음_offset": 50 }
```
서버는 최근 검색 8개의 결과(동별 거래 번호·통근 분)만 메모리에 보관한다. 서버가 다시 켜지면 **410** → 다시 검색.

### 1-2. 가는 방법 여러 개 — `GET /search/route_options`
화면: 매물 상세의 경로 (`fetchRouteOptions`) · 코드: `commute_search.route_options`

| 파라미터 | 필수 | 설명 |
| --- | --- | --- |
| `sx`, `sy` | ✓ | 출발(집) 경도·위도 |
| `ex`, `ey` | ✓ | 도착(회사) 경도·위도 |
| `search_method` | | 이동 수단, 기본 2 |

```json
{
  "기준": "평일 09:00 도착",
  "방법": [
    { "이름": "가장 빠름", "소요_분": 21, "탑승_횟수": 1, "도보_분": 7,
      "노선": ["서울2호선"], "수단": ["지하철"], "경로": { "경로": [ { "수단": "도보", "분": 4 }, "…" ] } },
    { "이름": "환승 적은 순", "…": "…" }, { "이름": "지하철만", "…": "…" }, { "이름": "버스만", "…": "…" }
  ]
}
```
가장 빠른 것보다 25분 넘게 더 걸리거나 30분 넘게 걷는 방법은 빠진다.

### 1-3. 주변 가게 — `GET /amenities`
화면: 매물 상세 "주변 가게", 지도 위 가게 점 (`fetchAmenities`) · 코드: `services/amenities.py`

| 파라미터 | 필수 | 기본 | 설명 |
| --- | --- | --- | --- |
| `lat`, `lng` | ✓ | | 기준점 |
| `radius_m` | | 500 | 반경 100~2000 |

```json
{
  "반경_m": 500,
  "상권_정보": {
    "편의점": { "개수": 32, "장소": [ { "이름": "CU 신림역점", "거리_m": 85, "주소": "…", "전화": "…",
                                       "lat": 37.48, "lng": 126.93, "링크": "https://map.naver.com/p/search/…" } ] },
    "음식점": { "개수": 595, "장소": [ "…" ], "세부분류": { "한식": [ "…" ], "중식": [ "…" ] } },
    "카페": { "…": "…" }, "대형마트": { "…": "…" }, "지하철역": { "…": "…" }
  }
}
```
**카카오 로컬 API 실시간 결과** (저장하지 않음, 약관). 업종마다 가까운 순 최대 45곳. `링크`는 네이버 지도 검색.

### 1-4. AI 상담 — `POST /chat`
화면: AI 상담 패널 (`sendChatMessage`) · 코드: `services/agent/graph.py` (LangGraph)

```json
// 요청
{ "message": "강남역 1시간 안, 월세 60 이하", "history": [ { "role": "user", "content": "…" } ],
  "selected_property_id": 1234 }
// 응답
{ "reply": "조건에 맞는 실거래를 찾았어요 …", "action": { "…": "지도·목록을 갱신할 검색 결과 (없으면 null)" } }
```
`selected_property_id` 가 있으면 "이 매물", "여기 근처" 를 그 매물로 해석한다.

### 1-5. AI 적정가 — `GET /valuation/property/{property_id}`
화면: 매물 상세 적정가 (`fetchPropertyValuation`) · 코드: `services/valuation.py`

| 파라미터 | 설명 |
| --- | --- |
| `property_id` (경로) | `properties.id` |
| `with_ai_report` | AI 문장 리포트 포함 (기본 true, Mac 로컬 모델 필요) |

**관악구 매물만 지원** (모델을 관악구 데이터로만 학습). 그 밖은 404 → 화면에서 적정가 칸을 숨긴다.

---

## 2. 관리자 화면 API (`/admin/*`, 로그인 필요)

### 2-1. 로그인 — `POST /auth/login` · `GET /auth/me`
```json
// 요청
{ "email": "you@example.com", "password": "…" }
// 응답
{ "access_token": "eyJ…", "token_type": "bearer", "email": "you@example.com", "role": "admin" }
```
틀리면 401 "이메일 또는 비밀번호가 맞지 않아요." (어느 쪽이 틀렸는지 알려주지 않음). `GET /auth/me` 는 토큰이 아직 유효한지 + 내 역할.

| 역할 | 할 수 있는 것 |
| --- | --- |
| `viewer` | `/admin/*` 조회 |
| `admin` | 조회 + 판단 기록 저장 (`POST /admin/sessions`) |

### 2-2. 단계별 점검
| API | 하는 일 | 주요 파라미터 |
| --- | --- | --- |
| `GET /admin/check/house` | 1단계: 집 조건에 맞는 거래가 DB에 실제로 있나 | `contract`, `deposit`, `monthly`, `area`(`~20`·`20-33`·`33-50`·`50~`), `newness`, `floor`, `house_type` |
| `GET /admin/check/commute` | 2단계: 시간 안에 오는 교통편·동네 + 네이버 길찾기 비교 링크 | `dest`(필수), `minutes`(10~90), `mode`(2~4), `arrive`(HH:MM 또는 `flex`) |

### 2-3. 추천 Top 10 — `POST /admin/recommend`
화면: `frontend/src/admin/RecommendCheck.jsx` · 코드: `services/admin_recommend.py`

요청 본문 = 질문지 답 전체 (`frontend/src/admin/questions.js` 의 id → 값) + `unit`.
```json
{ "contract": "월세", "deposit": 3000, "monthly": 70, "dest": "강남역", "minutes": 45, "mode": 2,
  "arrive": "09:00", "meal": "cook", "nearby": ["cafe", "gym"], "walk": 10, "unit": "h3" }
```
```json
{
  "도착지": "서울 강남구 …", "기준": "평일 09:00 도착 · 45분 이내", "단위": "생활권 (H3 육각형, 한 변 약 460m)",
  "후보_동네": 670, "거래_수": 51105,
  "반영_비율": { "생활 편의": 0.8, "거래 수": 0.2 },
  "생활_업종": ["슈퍼마켓(많을수록)", "반찬가게(많을수록)", "카페(많을수록)", "헬스장(많을수록)"],
  "경고": ["동네 분위기는 아직 적합도에 넣지 않았어요 (나중에 추가 예정)."],
  "top": [ {
    "순위": 1, "동네": "역삼1동 · 강남(신분당선)역 남동쪽", "지역": "서울특별시 강남구",
    "적합도": 0.871, "항목별": { "생활 편의": 0.88, "거래 수": 0.85 },
    "최단_통근_분": 5, "조건_맞는_거래": 141, "대표_경로": "도보 4분 → …",
    "주변_가게": [ { "업종": "슈퍼마켓", "개수_500m": 25, "가장_가까운_m": 89 } ],
    "가까운_상권": { "이름": "강남역 …", "거리_m": 0, "가게_수": 1100, "구성": { "술집": 120, "음식점": 340, "카페": 90 } },
    "가장_가까운_역_m": 325, "최근_거래": [ { "가격": "월세 1000/60", "면적": 28.5, "층": "3", "건축": "2015", "계약일": "2026-08-21" } ],
    "생활권": { "칸": "8830e1…", "이름": "강남(신분당선)역 남동쪽", "경계": [ "…" ], "걸친_동": ["역삼1동 141건"] }
  } ]
}
```
- **적합도** = 생활 편의 0.8 + 거래 수 0.2. **통근 시간은 거르기(필터)만** 하고 순위에는 넣지 않는다.
- `가까운_상권` 은 1km 안일 때만, 아니면 `null`. `주변_가게` · `가까운_상권` 은 정보이며 순위에 쓰지 않는다.
- `unit`: `h3`(생활권, 기본) / `dong`(행정동).

### 2-4. 판단 기록
| API | 권한 | 하는 일 |
| --- | --- | --- |
| `POST /admin/sessions` | admin | `{answers, reviews, note?, id?}` 저장 (`id` 가 있으면 덮어씀) → `admin_session`·`admin_review` 표 |
| `GET /admin/sessions?limit=30` | viewer 이상 | 최근 기록 목록 |
| `GET /admin/sessions/{id}` | viewer 이상 | 기록 하나 (질문지 답 + 단계별 판단) |

---

## 3. 화면에서 안 쓰는 API (내부·예전 기능)

지금 프론트에서 부르지 않는다. 2026-12 정리: `/geocode` · `/transit/reachable-area` · `/search/route` 는 삭제했고, 아래 두 개만 남겼다.

| API | 하는 일 | 상태 |
| --- | --- | --- |
| `GET /search/semantic?q=` | 자연어 유사도 검색 (pgvector) | 화면 탭을 지움. 서울·경기 새 데이터는 임베딩 안 됨 |
| `GET /valuation/summary?sigungu=&dong=&house_type=` | 동네·유형별 적정가 요약 | 관악구만, 화면 미사용 |
