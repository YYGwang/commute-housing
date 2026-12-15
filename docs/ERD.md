# 집구석탐색 데이터 구조 (ERD)

작성: 2026-12-14 · 기준: Supabase Postgres 스키마와 Neo4j 적재 결과

데이터는 세 곳에 나눠 둔다. **나누는 기준은 "어떤 질문에 답하느냐"** 다.

| 저장소 | 무엇을 | 왜 여기에 |
| --- | --- | --- |
| **Postgres (Supabase, PostGIS · pgvector)** | 실거래 원본, 주소·좌표, 행정동 경계, 상권 영역, 관리자 | 원본(기준) 데이터. 공간 검색(반경·영역 안)과 필터(예산·면적·층)에 강함 |
| **Neo4j (지식 그래프)** | 건물·역·버스·동네·거래·상권의 **연결** | "환승 없이 강남역 가는 노선이 지나는 동네의 역세권 빌라"처럼 연결을 따라가는 질문 (AI 상담 근거) |
| **파일 (`data/`)** | 대중교통 시각표, 보행 도로망, 상가정보 CSV | 처음부터 DB에 넣은 적 없는 원본 파일. 시각표·보행 도로망은 백엔드가 켜질 때 메모리(RAM)에 한 번 올려 통근 계산에 쓰고(수백만 건을 반복해서 훑어야 해서 DB 조회로는 느림), 상가정보 CSV는 적재 스크립트가 읽어 결과(가게 수·거리)만 그래프에 넣는다 |

원칙: **원본은 Postgres**, 그래프는 Postgres와 파일에서 스크립트로 만들며 언제든 지우고 다시 만들 수 있다 (`docs/ontology.md` 1장).

---

## 1. Postgres

실선은 실제 외래키, 점선은 **코드·좌표로 맞춰 쓰는 논리적 관계**다.
점선 관계에 외래키를 걸지 않은 이유: 경계·상권은 새 버전으로 통째로 갈아 끼우고(TRUNCATE 후 재적재), 매물과는 좌표로 공간 결합(`ST_Contains`)하기 때문이다.

```mermaid
erDiagram
    properties {
        int id PK "거래 1건"
        text full_address "중복 방지 키의 일부"
        text sigungu "법정 시군구"
        text dong "법정동"
        text jibun "번지"
        text contract_type "전세 / 월세"
        int deposit_man_won "보증금(만 원)"
        int monthly_rent_man_won "월세(만 원)"
        numeric area_m2 "전용면적"
        text floor
        text build_year
        date deal_date "계약일"
        text house_type "연립 / 다세대"
        numeric lat
        numeric lng
        geometry geom "Point 4326, GIST"
        varchar admin_dong_code "행정동 코드 (경계에 꽂아 구함)"
        varchar admin_dong
        varchar admin_sigungu
        real slope_pct "경사도 (관악구만)"
        vector embedding "자연어 검색용 (pgvector)"
    }
    juso_addr {
        varchar sgg_cd PK "시군구 코드"
        text dong PK "법정동"
        text jibun PK "번지"
        text status "found / not_found"
        text road_addr "도로명주소"
        varchar bd_mgt_sn "건물관리번호"
        float x_utmk "행안부 좌표 (EPSG 5179)"
        float y_utmk
        float lat "변환한 위경도"
        float lng
    }
    admin_dong_boundary {
        varchar code PK "행정동 코드 10자리"
        text full_name
        text sigungu "예: 경기도 성남시 분당구"
        text dong
        geometry geom "MultiPolygon 4326, GIST"
    }
    trade_area {
        text trar_no PK "상권번호"
        text name "예: 풍무역2번 출구"
        text sido
        text sigungu
        geometry geom "MultiPolygon 4326, GIST"
    }
    rh_raw_progress {
        varchar lawd_cd PK "시군구 코드"
        varchar deal_ymd PK "계약 연월"
        int n_items
        timestamptz done_at
    }
    admin_user {
        bigint id PK
        text email UK
        text password_hash "bcrypt"
        text role "admin / viewer"
    }
    admin_session {
        bigint id PK
        jsonb answers "질문지 답 전체"
        text note
    }
    admin_review {
        bigint id PK
        bigint session_id FK
        text step "단계 (UK: session_id + step)"
        text status "ok / fix"
        jsonb detail
    }

    admin_session ||--o{ admin_review : "단계별 판단"
    juso_addr ||..o{ properties : "주소로 좌표를 붙임"
    admin_dong_boundary ||..o{ properties : "좌표가 경계 안 (ST_Contains)"
    trade_area |o..o{ properties : "가장 가까운 상권 (그래프에 저장)"
    rh_raw_progress ||..o{ properties : "수집 진행 기록"
```

| 표 | 행 수 | 만든 스크립트 | 비고 |
| --- | --- | --- | --- |
| `properties` | 467,104 | `fetch_rh_raw.py` → `geocode_juso.py` → `move_rh_raw_to_properties.py` | 서울·경기 빌라 전월세 3년치. 중복 방지 유일 인덱스(주소·보증금·월세·계약유형·계약일·면적·건축연도) |
| `juso_addr` | 90,987 | `geocode_juso.py` | 지번 → 행안부 좌표. 매칭 99.8% (not_found 177) |
| `admin_dong_boundary` | 1,187 | `load_admin_dong_boundary.py` | 통계청 SGIS 행정동 경계 (vuski/admdongkor 가공, CC BY 4.0) |
| `trade_area` | 528 | `fetch_trade_areas.py` | 소상공인 주요상권 (서울 176 · 경기 281 · 인천 71) |
| `rh_raw_progress` | 1,290 | `fetch_rh_raw.py` | 이어받기용 (시군구 × 월) |
| `admin_user` · `admin_session` · `admin_review` | — | `create_admin_user.py`, 관리자 화면 | 유일한 실제 외래키: `admin_review.session_id` (세션 지우면 판단도 같이 지움) |

> `monthly_rent_model_dataset` 은 예전 적정가 모델 학습용 표라 위 그림에서 뺐다 (관악구 모델 재학습 때 다시 정리).
> `spatial_ref_sys` 는 PostGIS가 만드는 좌표계 목록이다.

---

## 2. Neo4j 지식 그래프

노드 9종 · 관계 11종. 개수는 2026-12 재적재 결과. 규칙(R1~R16)은 `docs/ontology.md`, 코드 쪽 상수는 `backend/app/core/ontology_rules.py`.

```mermaid
flowchart LR
    TX["Transaction<br/>거래<br/>467,104"] -- "OF 거래된 건물" --> B["Building<br/>건물<br/>136,549<br/>poi500_*<br/>near_*_m"]
    B -- "IN_DONG" --> D["Dong<br/>행정동<br/>809"]
    B -- "NEAR · distance_m<br/>(1km 안 승강장)" --> S["Stop<br/>철도 승강장<br/>779"]
    B -- "NEAR_BUS · distance_m<br/>(300m 안 정류장)" --> BS["BusStop<br/>버스정류장<br/>57,547"]
    B -- "NEAR_AREA · distance_m<br/>(건물마다 가장 가까운 상권 1개만)" --> TA["TradeArea<br/>주요 상권<br/>528<br/>poi_*"]
    S -- "PART_OF" --> ST["Station<br/>역<br/>652"]
    S -- "ON_LINE" --> L["Line<br/>철도 노선<br/>24"]
    S -- "NEXT · TRANSFER" --> S
    S -- "LOCATED_IN" --> D
    BS -- "SERVED_BY" --> BR["BusRoute<br/>버스 노선<br/>4,195"]
```

| 관계 | 개수 | 뜻 |
| --- | --- | --- |
| `OF` | 467,104 | 거래 → 건물 |
| `IN_DONG` | 136,549 | 건물 → 행정동 |
| `NEAR` | 332,826 | 건물 → 1km 안 철도 승강장 (`distance_m`) |
| `NEAR_BUS` | 1,211,104 | 건물 → 300m 안 버스정류장 (`distance_m`) |
| `NEAR_AREA` | 136,549 | 건물 → 가장 가까운 주요 상권 **1개만** (`distance_m`, 영역 안이면 0). 그래서 개수가 건물 수와 같다 |
| `PART_OF` | 779 | 승강장 → 역 |
| `ON_LINE` | 798 | 승강장 → 노선 |
| `NEXT` | 1,711 | 승강장 → 다음 정차 승강장 (급행 전용 61) |
| `TRANSFER` | 306 | 승강장 → 환승 승강장 (`seconds`) |
| `LOCATED_IN` | 762 | 승강장 → 행정동 (경계 밖 수도권 외 17곳 제외) |
| `SERVED_BY` | 240,309 | 버스정류장 → 버스 노선 |

---

## 3. Postgres ↔ Neo4j 대응

그래프는 Postgres에서 이렇게 만들어진다. 식별자가 같아서 양쪽을 오갈 수 있다.

| Neo4j | ← Postgres / 파일 | 식별자 | 적재 스크립트 |
| --- | --- | --- | --- |
| `Dong` | `admin_dong_boundary` (+ `properties` 의 법정동) | `admin_code` = `code` | `load_admin_dong_neo4j.py` |
| `Building` | `properties` 를 같은 좌표끼리 묶음 (R1) | `building_key` = `"위도,경도"` | `load_buildings_neo4j.py` |
| `Transaction` | `properties` 한 행 | `transaction_id` = `id` | `load_transactions_neo4j.py` |
| `Stop` · `Station` · `Line` · `BusStop` · `BusRoute` | `data/gtfs/` (KTDB 시각표) | GTFS `stop_id` · `route_id` | `load_transit_graph_neo4j.py` |
| `Building.poi500_*` · `near_*_m` | `data/상가/` (소상공인 상가정보 CSV) | — | `load_poi_counts_neo4j.py` |
| `TradeArea` | `trade_area` + 상가정보 | `trar_no` | `load_trade_areas_neo4j.py` |

**다시 만드는 순서:** 동 → 교통 → 건물 → 거래 → 가게 수 → 상권 (뒤의 것이 앞의 노드에 이어 붙기 때문).

---

## 4. 파일로 두는 데이터 (`data/`, 저장소에 안 올림)

| 경로 | 내용 | 쓰는 곳 |
| --- | --- | --- |
| `data/gtfs/capital_202503/` | KTDB 대중교통 시각표 수도권분 (정류장 5.8만, 연결 1,061만 → 정차 패턴 5,783) | 통근 계산기 (역방향 RAPTOR) |
| `data/osm/` · `walk_graph` | OpenStreetMap 보행 도로망 (노드 401만, 간선 434만) | 실제 길 걷기 (다익스트라) |
| `data/상가/` | 소상공인 상가정보 (서울·경기·인천 44만 곳, 업종 18종) | 가게 수·가장 가까운 가게·상권 구성 |
| `data/boundary/` | 행정동 경계 GeoJSON | `admin_dong_boundary` 적재 |
