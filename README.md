# 집구석탐색

> 회사·학교에서 거꾸로 추적해, 통근 시간 안에 갈 수 있는 집을 찾아 주는 서비스

우리는 모든 교통편을 알지 못합니다. 어느 버스가 어디를 지나는지, 어떤 조합이 더 빠른지 모르니
결국 아는 지하철역 근처, **역세권 중심으로만** 집을 찾게 됩니다.
집구석탐색은 도착지(회사·학교)에서 버스·지하철의 모든 조합을 거꾸로 계산해,
**몰라서 놓치던 동네와 실제 거래**까지 선택지로 보여 줍니다.

1인 개발 (기획 · 데이터 · 백엔드 · 프론트엔드 · AI)

---

## 주요 기능

| 기능 | 설명 |
| --- | --- |
| 통근 검색 | 도착지·도착 시각·최대 통근 시간 → 시간 안에 닿는 영역과 실거래를 지도에 표시 (필터 9종) |
| 가는 방법 여러 개 | 매물마다 가장 빠른 길 / 환승 적은 길 / 지하철만 / 버스만 선택지와 경로 |
| 주변 가게 | 반경 500m 업종별 가게 (카카오 실시간 표시) |
| AI 상담 | 자연어 조건 → 지식 그래프에서 근거를 찾아 답하는 GraphRAG 에이전트 |
| 추천 Top 10 | 질문지(집 조건 → 통근 → 생활) → H3 생활권 단위 순위 + 근거 (관리자 화면) |
| 관리자 검증 화면 | 단계별 결과 확인, 판단 기록 저장, JWT 로그인·권한 |

## 핵심 기술

### 1. 역방향 RAPTOR 통근 엔진 — `backend/app/services/raptor.py`
- 출근은 "9시 도착"이 고정이고 출발지(집)만 수만 곳 → **도착지에서 한 번** 계산하면 수도권 모든 정류장의 소요 시간이 나옴
- 라운드(탑승 횟수)별 결과를 남겨 "환승 없이 / 1번 / 2번" 선택지를 바로 계산
- KTDB 대중교통 시각표: 정류장 5.8만 곳, 연결 1,061만 개 → 정차 패턴 5,783개로 전처리
- 기존 역방향 CSA 대비 100곳 중 99곳 1분 이내 일치 (나머지 1곳은 더 빠른 길 발견)

### 2. 실제 길 걷기 — `backend/app/services/walk_network.py`
- 직선 거리 대신 OpenStreetMap 보행 그래프(노드 401만)에서 다익스트라
- 정류장들에서 길을 따라 **한 번에** 퍼뜨려, 집이 몇 만 채여도 계산 한 번
- 오픈소스 Conveyal R5와 같은 시각표로 비교 검증: 5분 넘게 차이 나는 출발점 20곳 → 10곳

### 3. 데이터 파이프라인 — `backend/scripts/`
- 국토부 실거래(빌라 전월세) 3년치 37.7만 건 수집 (이어받기·중복 방지)
- 행안부 주소 API로 지번 → 건물 좌표 매칭 **99.8%** (읍·리 표기 차이를 데이터로 찾아 수정)
- 행정동은 통계청 경계 지도에 좌표를 꽂아 구함 (기존 결과와 99.1% 일치)
- 서비스 표 46.7만 건

### 4. 온톨로지 + GraphRAG — `docs/ontology.md`, `backend/app/services/agent/`
- 동네·건물·역·버스·거래를 Neo4j 지식 그래프로 (노드 8종, 관계 10종)
- "역세권 = 역까지 500m" 같은 규칙을 코드 한 곳(`app/core/ontology_rules.py`)에서 관리
- LangGraph 에이전트: 정해진 쿼리 도구 3개 + Text2Cypher(읽기 전용)

## 구조

```
React (Vite, Leaflet, 브이월드 지도)
  └─ FastAPI ─┬─ 통근 엔진 (RAPTOR + 보행 그래프)
              ├─ AI 에이전트 (LangGraph, GPT-4o)
              ├─ Supabase Postgres (PostGIS 공간 검색, pgvector)
              └─ Neo4j 지식 그래프
```

```
backend/
  app/api/routes/     API (검색, 경로, 주변 가게, AI 상담, 관리자, 로그인)
  app/services/       통근 엔진, 걷기, 추천, 에이전트, 외부 API
  app/core/           설정, 인증(JWT), 온톨로지 규칙
  scripts/            데이터 수집·전처리·적재 스크립트
frontend/src/
  components/         지도, 검색, 매물 상세, AI 상담
  admin/              관리자 화면 (질문지, 단계별 점검, Top 10)
docs/                 설계 문서 (데이터 구조 ERD.md, API 명세 API.md, 온톨로지, 계획, 학습 노트)
tools/r5/             R5 비교 검증 도구
```

## 기술 스택

| 영역 | 기술 |
| --- | --- |
| 프론트엔드 | React 18, Vite, Leaflet, 브이월드 지도 |
| 백엔드 | FastAPI, asyncpg, PyJWT, bcrypt |
| 데이터베이스 | Supabase PostgreSQL, PostGIS, pgvector, Neo4j |
| 경로·공간 | 역방향 RAPTOR, 다익스트라, numba, H3, osmium, scipy |
| AI | LangGraph, GPT-4o, Text2Cypher, LoRA, XGBoost |

## 실행하기

### 1. 환경 변수
```bash
cp .env.example .env                    # 값 채우기
echo "VITE_VWORLD_KEY=..." > frontend/.env.local
```

### 2. 데이터 준비 (처음 한 번, `backend` 에서)
데이터·모델 파일은 용량과 라이선스 때문에 저장소에 포함하지 않습니다. 아래 출처에서 받아 `data/` 에 둡니다.

```bash
# 대중교통 시각표 (KTDB GTFS → data/)
python scripts/gtfs_extract_capital.py
python scripts/gtfs_build_footpaths.py
python scripts/gtfs_build_connections.py
python scripts/build_raptor_patterns.py

# 보행 그래프 (Geofabrik 한국 OSM → data/osm/, 수도권만 잘라 capital.osm.pbf)
python scripts/build_walk_graph.py
python scripts/build_walk_footpaths.py

# 실거래 → 좌표 → 서비스 표 → 행정동
python scripts/fetch_rh_raw.py
python scripts/geocode_juso.py
python scripts/move_rh_raw_to_properties.py
python scripts/load_admin_dong_boundary.py

# 지식 그래프 (docker compose up -d neo4j 후)
python scripts/load_admin_dong_neo4j.py
python scripts/load_transit_graph_neo4j.py
python scripts/load_buildings_neo4j.py
python scripts/load_transactions_neo4j.py
python scripts/load_poi_counts_neo4j.py

# 관리자 계정
python scripts/create_admin_user.py --email you@example.com --role admin
```

### 3. 서버
```bash
cd backend && pip install -r requirements.txt && uvicorn app.main:app --reload
cd frontend && npm install && npm run dev          # http://localhost:3000
```

## 데이터 출처와 라이선스

| 데이터 | 출처 | 비고 |
| --- | --- | --- |
| 실거래가 | 국토교통부 실거래가 공개시스템 (공공데이터포털 API) | |
| 대중교통 시각표 | 국가교통DB(KTDB) 대중교통 GTFS | 이용 조건에 따름 |
| 주소·좌표 | 행정안전부 도로명주소 검색·좌표제공 API | 국외 반출 금지 등 이용 조건 준수 |
| 행정동 경계 | 통계청 SGIS (공공누리 제1유형) → [vuski/admdongkor](https://github.com/vuski/admdongkor) 가공 | CC BY 4.0, 출처 표시 |
| 보행 도로 | © OpenStreetMap contributors | ODbL |
| 주변 가게 수 | 소상공인시장진흥공단 상가(상권)정보 | |
| 배경 지도 | 국토교통부 브이월드 | |
| 도착지 검색·주변 가게 | 카카오 로컬 API | 실시간 표시만, 결과 저장하지 않음 |

> 본 저장소의 행정동 경계는 통계청 통계지리정보서비스(SGIS)에서 공공누리 제1유형으로 개방한 행정동 경계를 가공한 것이며(가공: vuski/admdongkor), CC BY 4.0으로 배포됩니다.
