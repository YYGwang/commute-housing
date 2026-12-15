# 우리 프로젝트로 보는 데이터 모델과 API 설계

집구석탐색에서 실제로 만든 코드를 예시로, "데이터 모델 설계"와 "API 설계·구현"이 무엇인지 설명한다.
각 절 끝의 **잘한 점 / 부족한 점**은 면접에서 그대로 말할 수 있게 정리했다.

---

# 1부. 데이터 모델 설계

데이터 모델 설계 = **"어떤 정보를, 어떤 표에, 어떤 형태로 담고, 어떻게 빨리 찾을지"를 정하는 일**이다.
순서: ① 무엇을 담을지(열) → ② 한 줄을 어떻게 구별할지(키) → ③ 무엇으로 자주 찾는지(인덱스) → ④ 표를 어떻게 나눌지(정규화)

## 1-1. 열(컬럼)과 자료형 정하기 — `backend/app/db/init_db.sql`

```sql
CREATE TABLE IF NOT EXISTS properties (
    id              SERIAL PRIMARY KEY,          -- 줄마다 붙는 번호 (기본키)
    sigungu         TEXT,                        -- 시군구
    full_address    TEXT NOT NULL,               -- 주소는 꼭 있어야 함
    area_m2         NUMERIC(8, 2),               -- 면적: 소수 둘째 자리까지 정확히
    deposit_man_won INTEGER,                     -- 보증금 (만원 단위 정수)
    monthly_rent_man_won INTEGER DEFAULT 0,      -- 월세 (전세면 0)
    contract_type   TEXT,                        -- '전세' | '월세'
    deal_date       DATE,                        -- 계약일
    lat             NUMERIC(10, 7),              -- 위도
    lng             NUMERIC(10, 7),              -- 경도
    geom            GEOMETRY(Point, 4326),       -- 지도 계산용 좌표 (PostGIS)
    ...
);
```

**여기서 내린 결정과 이유**
| 결정 | 이유 |
| --- | --- |
| 금액을 `INTEGER` + **만원 단위** | 국토부 원본이 만원 단위. 소수가 없어 정수가 정확·빠름. 열 이름에 `_man_won`을 붙여 단위 실수를 막음 (실제로 GPT가 0 하나 빼먹은 버그가 있었고, 그 뒤 사람이 읽는 표기를 따로 만들어 줌) |
| 면적을 `NUMERIC(8,2)` | `FLOAT`는 29.97이 29.969999…처럼 저장될 수 있음. 비교·중복 검사에 쓰는 값이라 정확한 숫자형 |
| 날짜를 `DATE` | 문자열로 두면 "최근 3개월" 같은 계산이 안 됨 |
| 좌표를 `lat/lng` + `geom` 둘 다 | `lat/lng`은 사람이 보기 쉽고, `geom`은 공간 인덱스·거리 계산용 |

## 1-2. 키 — 한 줄을 어떻게 구별하나

```sql
-- 기본키: 줄 번호
id SERIAL PRIMARY KEY

-- 고유 제약: "같은 거래"를 두 번 넣지 않기
ALTER TABLE properties ADD CONSTRAINT properties_dedup_key
UNIQUE (full_address, deposit_man_won, monthly_rent_man_won, contract_type, deal_date, area_m2, build_year);
```
- 실거래 원본에는 "거래 번호"가 없다. 그래서 **어떤 값이 모두 같으면 같은 거래인지**를 직접 정의했다 (주소·보증금·월세·계약유형·계약일·면적·건축연도).
- 이 제약이 있어야 `INSERT ... ON CONFLICT DO NOTHING`이 동작한다 → 수집 스크립트를 여러 번 돌려도 중복이 안 생긴다 (멱등성).

## 1-3. 인덱스 — 무엇으로 자주 찾나

```sql
CREATE INDEX idx_properties_geom ON properties USING GIST (geom);       -- 공간 검색
CREATE INDEX idx_properties_contract_type ON properties (contract_type);
CREATE INDEX idx_properties_deposit ON properties (deposit_man_won);
CREATE INDEX idx_properties_deal_date ON properties (deal_date);
```
- 인덱스 = 책 뒤의 "찾아보기". 없으면 매번 처음부터 끝까지 다 읽는다(Seq Scan).
- `GIST`는 좌표 같은 **공간 데이터용 인덱스**. 통근 검색에서 "통근 가능 영역의 사각 범위 안" 조건에 쓴다:
  ```sql
  WHERE geom && ST_MakeEnvelope(경도최소, 위도최소, 경도최대, 위도최대, 4326)
  ```
- **배운 점 (실제로 확인한 것):** 강남역 30분 검색에서 `EXPLAIN`을 보니 인덱스를 안 쓰고 전체를 읽었다. 범위가 서울 대부분(전체 9.1만 건 중 6.5만 건)을 덮어서, 인덱스로 찾는 것보다 그냥 다 읽는 게 빠르다고 DB가 판단한 것. → **인덱스는 "조금만 골라낼 때" 효과가 크다.** 3년치(약 46만 건)로 늘면 효과가 더 커진다.

## 1-4. 정규화 — 지금 구조의 한계

지금 `properties`는 **거래 한 건 = 한 줄**이고, 건물 정보(주소, 좌표, 건축연도)가 거래마다 반복된다.
```
id  full_address              lat      lng       build_year  deposit  monthly  deal_date
1   서울 관악구 봉천동 123-4   37.48..  126.95..  2018        1000     50       2026-03-02
2   서울 관악구 봉천동 123-4   37.48..  126.95..  2018        1000     48       2024-08-11   ← 건물 정보 반복
```
- 문제: 건물 좌표를 고치려면 거래 줄을 전부 고쳐야 하고, 하나라도 빠지면 값이 어긋난다 (갱신 이상).
- 정규화하면:
```
buildings (id, 주소, 법정동, 지번, 위도, 경도, 건축연도)          ← 건물 1개 = 1줄 (약 4.6만)
transactions (id, building_id → buildings.id, 계약일, 보증금, 월세, 면적, 층)   ← 거래 1건 = 1줄
```
- **언제 비정규화가 나은가:** 화면에 바로 뿌리는 조회는 표를 합치지 않는 게 빠를 때가 있다. 그래서 실무는 "원본은 정규화, 자주 보는 결과는 따로 만들어 두기(뷰·캐시)"를 섞는다.
- 계획: 3년치를 행정안전부 좌표로 다시 넣을 때(좌표는 원래 건물 단위) 이 구조로 바꾼다.

## 1-5. 운영을 위한 표 — `rh_raw`, `rh_raw_progress`

```sql
CREATE TABLE rh_raw (...);                 -- 좌표 없이 받아 두는 임시 보관 표 (원본 그대로)
CREATE TABLE rh_raw_progress (
    lawd_cd  VARCHAR(5),                   -- 시군구 코드
    deal_ymd VARCHAR(6),                   -- 계약 연월
    n_items  INTEGER,
    done_at  TIMESTAMPTZ DEFAULT now(),
    PRIMARY KEY (lawd_cd, deal_ymd)        -- (시군구, 월) 하나당 한 줄
);
```
- **받기(원본)와 다듬기(좌표 붙이기)를 표로 나눔** → 좌표 방식이 바뀌어도 원본을 다시 받을 필요가 없다 (스테이징 테이블).
- **진행 기록 표** → 중간에 끊겨도 "어디까지 했는지"를 DB가 기억해서 이어받기가 된다.

## 1-6. 그래프 모델 — Neo4j (`docs/ontology.md`)

표(관계형 DB)가 아니라 **점(노드)과 선(관계)** 으로 설계한 부분.
```
(건물)-[NEAR {distance_m}]->(승강장)-[ON_LINE]->(노선)
(건물)-[NEAR_BUS]->(버스정류장)-[SERVED_BY]->(버스노선)
(거래)-[OF]->(건물)-[IN_DONG]->(행정동)
(승강장)-[NEXT]->(승강장)        (승강장)-[TRANSFER {seconds}]->(승강장)
```
- **왜 그래프인가:** "이 건물 근처 역에서 몇 정거장 가면 강남이냐", "5511번 버스가 서는 정류장 근처 건물" 같은 **관계를 여러 번 따라가는 질문**은 표로 하면 JOIN이 많아지고 느리다. 그래프는 이걸 자연스럽게 표현한다.
- 규칙(R1~R14)을 문서로 고정해 "같은 이름의 역은 하나로 묶는다", "버스정류장은 300m까지만" 같은 기준이 흔들리지 않게 했다.

### 1부 정리 (면접용)
- **잘한 점:** 실데이터 9.1만 건으로 자료형·고유 제약·공간 인덱스를 설계하고, `EXPLAIN`으로 실제 동작을 확인했다. 원본/가공 표 분리와 이어받기 설계. 관계 질문용 그래프 모델을 따로 설계했다.
- **부족한 점:** ERD 문서가 없고, 표가 정규화되어 있지 않으며, 외래키·마이그레이션 도구(Alembic)를 쓰지 않았다. → 3년치 확장 때 보완 예정.

---

# 2부. API 설계·구현

API 설계 = **"화면(프론트)이 서버에 무엇을, 어떤 형식으로 요청하고, 무엇을 돌려받는지" 약속을 정하는 일.**
구현 = 그 약속대로 동작하게 코드를 짜는 일.

## 2-1. 전체 구조 — `backend/app/main.py`

```python
app = FastAPI(title="Commute Housing API", version="0.2.0", lifespan=lifespan)

app.include_router(search_router)      # /search/...   통근 검색
app.include_router(route_router)       # /search/route_options 가는 방법 여러 개
app.include_router(chat_router)        # /chat         AI 상담
app.include_router(amenities_router)   # /amenities    주변 가게
...
```
- 기능별로 **라우터 파일을 나눔** (`api/routes/search.py`, `chat.py` …).
- `lifespan`: 서버가 켜질 때 DB 연결 묶음(커넥션 풀)을 한 번 만들고, 꺼질 때 정리 → 요청마다 DB에 새로 접속하지 않아 빠르다.

## 2-2. 계층 나누기 — 라우트(입구) vs 서비스(실제 일)

```
화면 → [라우트] api/routes/search.py      : 입력 받기·검사, 에러를 HTTP 코드로 바꾸기
         ↓
       [서비스] services/commute_search.py : 지오코딩 → 통근 계산 → DB 조회 → 결과 조립
         ↓
       [DB / 통근 엔진] transit_router.py, Postgres
```
- 이렇게 나누면 같은 서비스 함수를 **화면 API와 AI 상담(챗봇 도구)이 같이 쓴다.** 실제로 `search_reachable()`은 `/search/reachable-area`와 챗봇의 `commute_search_node`가 공유한다.

## 2-3. 입력 검증 — `api/routes/search.py`

```python
@router.get("/reachable-area")
async def search_reachable_area(
    address: str = Query(..., description="도착지 주소 또는 장소명"),       # ... = 꼭 필요
    search_time: int = Query(30, ge=10, le=90),                              # 10~90분만
    search_method: int = Query(2, ge=2, le=4),                               # 2·3·4만
    house_type: Optional[str] = Query(None, pattern="^(다세대|연립)$"),       # 정해진 값만
    min_floor: Optional[int] = Query(None, ge=-2, le=60),
    ...
):
```
- `ge/le`(이상·이하), `pattern`(정해진 형식)으로 범위를 정해 두면, 틀린 값이 오면 **FastAPI가 자동으로 422 에러**를 돌려준다. 서비스 코드까지 이상한 값이 들어오지 않는다.
- 이 설명들은 `http://localhost:8000/docs` 의 자동 API 문서(Swagger)에 그대로 나온다.

## 2-4. SQL을 안전하게 만들기 — `services/commute_search.py`

```python
conditions, params = ["lat IS NOT NULL"], []

def add(cond, value):
    params.append(value)
    conditions.append(cond.format(len(params)))     # "$1", "$2" 처럼 자리표시자

if max_deposit is not None:
    add("deposit_man_won <= ${}", max_deposit)
if extra.get("min_floor") is not None:
    add("floor::int >= ${}", int(extra["min_floor"]))

query = f"SELECT ... FROM properties WHERE {' AND '.join(conditions)}"
rows = await conn.fetch(query, *params)               # 값은 따로 전달
```
- 사용자 값을 SQL 문장에 **직접 붙이지 않고** `$1, $2` 자리에 따로 넘긴다 → **SQL 인젝션 방지.**
- 필터가 몇 개든 조건을 하나씩 쌓는 방식이라, 필터를 추가해도 코드가 엉키지 않는다 (실제로 면적·층·건축연도·거래시점 필터를 이렇게 붙였다).

## 2-5. 에러 처리

```python
try:
    return await search_reachable(...)
except ValueError as e:                       # 예: 주소를 못 찾음
    raise HTTPException(status_code=404, detail=str(e))
except Exception as e:                        # 예상 못 한 오류
    raise HTTPException(status_code=500, detail=f"통근 검색 오류: {str(e)}")
```
- 상황에 맞는 HTTP 코드: 400대 = 요청한 쪽 문제(422 형식 오류, 404 못 찾음), 500대 = 서버 문제.
- **부족한 점:** 500 에러에 내부 오류 메시지를 그대로 보여 준다 (실제로 화면에 "tenant/user ... not found" 같은 DB 오류가 그대로 떴다). 실무에서는 사용자에게는 일반 문구 + 오류 번호만 주고, 자세한 내용은 로그에 남긴다.

## 2-6. 응답 설계

```json
{
  "query": { "resolved_address": "강남역 2호선", "search_time": 30, ... },  // 요청을 어떻게 이해했는지
  "departure": { "x": 127.02, "y": 37.49 },
  "geojson": { "type": "MultiPolygon", ... },                              // 통근 가능 영역
  "properties": { "total": 41627, "returned": 200, "items": [ ... ] }      // 전체 수와 실제로 준 수를 분리
}
```
- `total`(조건에 맞는 전체)과 `returned`(이번에 보낸 수)를 나눠, 화면이 "실거래 41,627건 · 가까운 200건 표시"를 정확히 쓸 수 있다. (처음엔 200건만 세서 "200건"으로 잘못 보였던 것을 고친 것)
- `query`에 서버가 이해한 조건을 돌려줘서, 화면과 서버의 이해가 같은지 확인할 수 있다.

### 2부 정리 (면접용)
- **잘한 점:** 라우트/서비스 계층 분리로 화면과 AI 상담이 같은 로직을 공유. 입력 범위 검증, 자리표시자로 SQL 인젝션 방지, 커넥션 풀, 전체 수와 반환 수를 분리한 응답.
- **부족한 점:** 인증·인가(JWT) 없음, 에러 응답 형식이 통일되지 않고 내부 메시지가 노출됨, API 테스트 없음, 버전 관리(`/v1/`) 없음. → `백엔드_실습_로드맵.md` 1·4번에서 보완.

---

# 직접 해 보기 (각 10~30분)

1. **Swagger 보기:** 백엔드를 켜고 `http://localhost:8000/docs` 접속 → `/search/reachable-area`에서 `search_time`에 `5`를 넣어 실행 → 422가 나오는지 확인 (입력 검증)
2. **EXPLAIN 직접 보기:** Supabase SQL 편집기에서
   ```sql
   EXPLAIN ANALYZE SELECT id FROM properties
   WHERE geom && ST_MakeEnvelope(126.93, 37.47, 126.97, 37.50, 4326);
   ```
   범위를 좁혔을 때 `Index Scan`(인덱스 사용)으로 바뀌는지, 넓혔을 때 `Seq Scan`으로 바뀌는지 비교
3. **정규화 연습:** 아래 질문에 SQL로 답해 보기 — "같은 주소에서 거래가 가장 많은 건물 10개" (`GROUP BY full_address`). 그리고 건물 표가 따로 있었다면 쿼리가 어떻게 바뀔지 종이에 써 보기
