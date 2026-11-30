# EXPLAIN 인덱스 실습 (우리 DB · 읽기만 함)

**어디서:** Supabase 대시보드 → SQL Editor. 아래 쿼리는 전부 **읽기만** 한다 (데이터·인덱스를 바꾸지 않음).
**대상:** `properties` (실거래 약 9.1만 건)

**결과 읽는 법 (이것만 보면 됨)**
| 줄에 보이는 말 | 뜻 |
| --- | --- |
| `Seq Scan` | 처음부터 끝까지 전부 훑음 (인덱스 안 씀) |
| `Index Scan` / `Bitmap Index Scan` | 인덱스로 후보를 바로 찾음 |
| `Rows Removed by Filter: 87675` | 훑었다가 버린 행 수 → 클수록 낭비 |
| `Execution Time` | 실제 걸린 시간 |

`EXPLAIN` = 계획만 보여줌, `EXPLAIN ANALYZE` = 실제로 실행하고 시간까지 보여줌.

지금 걸린 인덱스: `id`(B-Tree, 기본키), `geom`(GIST, 공간), `contract_type`·`deposit_man_won`·`deal_date`(B-Tree), `embedding`(ivfflat, 벡터)

---

## 실습 1. B-Tree 인덱스가 있을 때 vs 없을 때
```sql
-- ① 인덱스 사용 (보증금 500~520만원)
EXPLAIN ANALYZE
SELECT id FROM properties WHERE deposit_man_won BETWEEN 500 AND 520;

-- ② 같은 쿼리를 "인덱스 쓰지 마"로 강제 (이 트랜잭션 안에서만, 끝나면 원래대로)
BEGIN;
SET LOCAL enable_indexscan = off;
SET LOCAL enable_bitmapscan = off;
EXPLAIN ANALYZE
SELECT id FROM properties WHERE deposit_man_won BETWEEN 500 AND 520;
COMMIT;
```
**제가 미리 돌려 본 결과:** ① `Bitmap Index Scan on idx_properties_deposit` 약 18ms / ② `Seq Scan`, 버린 행 87,675건, 약 30ms
**생각해 볼 것:** 9만 건이라 차이가 2배 정도지만, 3년치(약 46만 건)가 되면 Seq Scan은 행 수만큼 느려지고 인덱스는 거의 그대로다. → 왜? (힌트: O(n) vs O(log n))

## 실습 2. 인덱스가 있어도 안 쓰는 경우 ① — 거의 다 가져올 때
```sql
EXPLAIN ANALYZE
SELECT id FROM properties WHERE deposit_man_won <= 100000;
```
**예상:** 인덱스가 있는데도 `Seq Scan`. 거의 모든 행이 조건에 맞으면, 인덱스로 하나씩 찾아가는 것보다 그냥 다 읽는 게 빠르다고 DB가 판단한다 (= **선택도**가 낮음).

## 실습 3. 인덱스가 있어도 안 쓰는 경우 ② — 컬럼에 함수를 씌울 때
```sql
-- 나쁜 예: 날짜를 글자로 바꿔서 비교 → 인덱스 못 씀
EXPLAIN ANALYZE
SELECT id FROM properties WHERE deal_date::text LIKE '2026-08%';

-- 좋은 예: 컬럼은 그대로 두고 범위로 비교 → 인덱스 사용
EXPLAIN ANALYZE
SELECT id FROM properties WHERE deal_date >= '2026-08-01' AND deal_date < '2026-09-01';
```
**제가 돌려 본 나쁜 예:** `Seq Scan`, 버린 행 80,739건. 좋은 예와 비교해 보기.
**면접 포인트:** "인덱스 컬럼을 가공하면 인덱스를 못 탄다" — 자주 나오는 질문.

## 실습 4. 공간 인덱스 (GIST) — 우리 통근 검색의 bbox
```sql
-- 작은 상자 (관악구 일부) → 공간 인덱스 사용
EXPLAIN ANALYZE
SELECT id FROM properties
WHERE geom && ST_MakeEnvelope(126.93, 37.47, 126.96, 37.49, 4326);

-- 아주 큰 상자 (수도권 전체) → ?
EXPLAIN ANALYZE
SELECT id FROM properties
WHERE geom && ST_MakeEnvelope(126.5, 37.0, 127.5, 38.0, 4326);
```
**제가 돌려 본 작은 상자:** `Bitmap Index Scan on idx_properties_geom`, 6,808건.
**큰 상자는 직접 확인:** 실습 2와 같은 이유로 `Seq Scan`이 나올 것. → 통근 시간이 길수록(영역이 넓을수록) bbox 효과가 줄어드는 이유.

## 실습 5. 인덱스가 없는 컬럼
```sql
EXPLAIN ANALYZE
SELECT id FROM properties WHERE monthly_rent_man_won = 50;
```
**예상:** `monthly_rent_man_won`에는 인덱스가 없어서 무조건 `Seq Scan`.
**생각해 볼 것:** 여기에 인덱스를 걸면 빨라질까? 대신 무엇을 잃을까? (힌트: 저장 공간, INSERT 속도. 3년치 적재 때 4만~46만 건을 넣는다)
> 인덱스를 직접 만들어 보는 건 운영 DB 말고 Docker로 띄운 연습용 DB에서 (`백엔드_실습_로드맵.md` 2번).

---

## 정리표 (실습하면서 채우기)
| 실습 | 스캔 방식 | 버린 행 | 시간 | 한 줄 이유 |
| --- | --- | --- | --- | --- |
| 1-① | | | | |
| 1-② | | | | |
| 2 | | | | |
| 3 나쁜 예 | | | | |
| 3 좋은 예 | | | | |
| 4 작은 상자 | | | | |
| 4 큰 상자 | | | | |
| 5 | | | | |
