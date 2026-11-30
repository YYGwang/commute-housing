"""
rh_raw(3년치 실거래, 주소만) → 건물 좌표 붙이기 — 행정안전부 도로명주소 API 2개 사용

  ① 도로명주소 검색 API: "서울 관악구 신림동 1423-5"(지번) → 도로명주소 + 건물 번호(행정구역코드·도로명번호·지하여부·본번·부번)
  ② 좌표제공 검색 API:   건물 번호 → 출입구 좌표 (UTM-K, EPSG:5179) → DB 에서 위경도(EPSG:4326)로 변환
  카카오와 달리 공공 데이터라 결과를 저장해서 쓴다 (계획: 지도·위치 역할 분담, 카카오는 실시간만).

같은 주소(시군구+법정동+지번)는 한 번만 물어본다: 거래 37.7만 건 → 주소 약 9.1만 개.
결과는 표 juso_addr 에 쌓고, 이어받기 된다 (끊기거나 한도에 걸려도 다시 실행하면 남은 것만).

키 (.env, 채팅에 붙여 넣지 말 것):  JUSO_SEARCH_KEY=...   JUSO_COORD_KEY=...
실행 (backend 에서):
    python scripts/geocode_juso.py --limit 50           # 50개만 시험 (① ②)
    python scripts/geocode_juso.py --step search        # ① 만 (좌표 키가 아직 없을 때)
    python scripts/geocode_juso.py                      # ① ② 전부, 남은 것만
    python scripts/geocode_juso.py --status             # 진행 상황
"""
import argparse
import asyncio
import os
import sys
import time

import httpx
from psycopg2.extras import execute_values

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from app.core.config import settings  # noqa: E402,F401  (.env 읽기)
from scripts.load_seoul_rh import get_db_conn  # noqa: E402

SEARCH_URL = "https://business.juso.go.kr/addrlink/addrLinkApi.do"
COORD_URL = "https://business.juso.go.kr/addrlink/addrCoordApi.do"
CONCURRENCY = int(os.getenv("JUSO_CONCURRENCY", "3"))   # 동시에 보내는 요청 수 (많으면 "짧은 시간 다량 요청"으로 막힘)
GAP_SEC = 0.1            # 요청마다 쉬는 시간
RATE_WORDS = ("다량", "잠시 후")   # 너무 빨리 보낼 때 오는 메시지 → 쉬었다가 다시

DDL = """
CREATE TABLE IF NOT EXISTS juso_addr (
    sgg_cd      VARCHAR(5) NOT NULL,
    dong        TEXT NOT NULL,          -- 법정동 이름 (rh_raw.dong)
    jibun       TEXT NOT NULL,          -- 지번 (rh_raw.jibun)
    status      TEXT,                   -- found / not_found / coord_ok / coord_fail
    road_addr   TEXT,
    adm_cd      VARCHAR(10), rn_mgt_sn VARCHAR(12), udrt_yn VARCHAR(1),
    buld_mnnm   INTEGER, buld_slno INTEGER,
    bd_mgt_sn   VARCHAR(25),            -- 건물관리번호
    bd_nm       TEXT,
    x_utmk      DOUBLE PRECISION, y_utmk DOUBLE PRECISION,
    lat         DOUBLE PRECISION, lng DOUBLE PRECISION,
    n_results   INTEGER,                -- 검색 결과 수 (1이 아니면 확인 대상)
    updated_at  TIMESTAMPTZ DEFAULT now(),
    PRIMARY KEY (sgg_cd, dong, jibun)
);
ALTER TABLE juso_addr ENABLE ROW LEVEL SECURITY;
INSERT INTO juso_addr (sgg_cd, dong, jibun)
SELECT DISTINCT sgg_cd, dong, jibun FROM rh_raw
ON CONFLICT DO NOTHING;
"""


def key(name):
    v = os.getenv(name, "").strip()
    return v or None


def split_jibun(j: str):
    san = j.startswith("산")
    j = j.lstrip("산").strip()
    main, _, sub = j.partition("-")
    return san, int(main), int(sub or 0)


def legal_dong(r) -> str:
    """API 결과의 법정동 이름 — 읍·면 지역은 '화도읍 묵현리'처럼 읍면 + 리 (rh_raw.dong 형식과 같게)"""
    return f"{r.get('emdNm') or ''} {r.get('liNm') or ''}".strip()


def pick(results, dong, jibun):
    """검색 결과 중 법정동·지번이 정확히 같은 것"""
    san, mn, sl = split_jibun(jibun)
    for r in results:
        try:
            ok = (legal_dong(r) == dong and int(r.get("lnbrMnnm") or -1) == mn
                  and int(r.get("lnbrSlno") or 0) == sl and (r.get("mtYn") == "1") == san)
        except ValueError:
            ok = False
        if ok:
            return r
    # 우리 지번이 대표지번이 아닌 '관련지번'이면 위에서 안 맞는다 → 같은 법정동 결과가 딱 하나면 그 건물로 본다
    same = [r for r in results if legal_dong(r) == dong]
    return same[0] if len(same) == 1 else None


async def _call(client, url, params, tries=6):
    """API 1번 호출. 일시 오류·'짧은 시간 다량 요청'이면 점점 길게 쉬었다가 다시 (멈추지 않고 버팀)"""
    last = ""
    for attempt in range(tries):
        try:
            resp = await client.get(url, params=params)
            d = resp.json()["results"]
            code = d["common"]["errorCode"]
            if code == "0":
                await asyncio.sleep(GAP_SEC)
                return ("ok", d)
            last = d["common"].get("errorMessage", code)
            if not any(w in last for w in RATE_WORDS):
                return ("error", last)          # 키 오류 등은 바로 멈춤
        except Exception as e:
            last = f"{type(e).__name__}: {e}"
        await asyncio.sleep(10 * (attempt + 1))  # 10, 20, 30 ... 초
    return ("error", last)


async def search_one(client, sem, k, sigungu, dong, jibun):
    async with sem:
        params = {"confmKey": k, "keyword": f"{sigungu} {dong} {jibun}", "resultType": "json",
                  "currentPage": 1, "countPerPage": 10}
        kind, d = await _call(client, SEARCH_URL, params)
        return (kind, d.get("juso") or []) if kind == "ok" else (kind, d)


async def coord_one(client, sem, k, row):
    adm_cd, rn, udrt, mn, sl = row
    async with sem:
        kind, d = await _call(client, COORD_URL, {"confmKey": k, "admCd": adm_cd, "rnMgtSn": rn, "udrtYn": udrt,
                                                  "buldMnnm": mn, "buldSlno": sl, "resultType": "json"})
        if kind != "ok":
            return (kind, d)
        j = d.get("juso") or []
        return ("ok", (float(j[0]["entX"]), float(j[0]["entY"])) if j else None)


def status(conn):
    with conn.cursor() as cur:
        cur.execute("SELECT coalesce(status,'(아직)'), count(*) FROM juso_addr GROUP BY 1 ORDER BY 1")
        rows = cur.fetchall()
    total = sum(n for _, n in rows)
    print("[진행] " + ", ".join(f"{s} {n:,}" for s, n in rows) + f" / 주소 {total:,}개")


async def step_search(conn, k, limit, batch=300):
    with conn.cursor() as cur:
        cur.execute("""SELECT a.sgg_cd, a.dong, a.jibun, min(r.sigungu)
                       FROM juso_addr a JOIN rh_raw r USING (sgg_cd, dong, jibun)
                       WHERE a.status IS NULL GROUP BY 1,2,3 ORDER BY 1,2,3 LIMIT %s""", (limit,))
        todo = cur.fetchall()
    print(f"① 도로명주소 검색: {len(todo):,}개")
    sem = asyncio.Semaphore(CONCURRENCY)
    t0 = time.time()
    async with httpx.AsyncClient(timeout=15) as client:
        for i in range(0, len(todo), batch):
            part = todo[i:i + batch]
            res = await asyncio.gather(*[search_one(client, sem, k, sg, dg, jb) for _, dg, jb, sg in part])
            rows, stop = [], None
            for (sgg, dong, jb, _), (kind, val) in zip(part, res):
                if kind == "error":
                    stop = val
                    continue
                r = pick(val, dong, jb)
                if r:
                    rows.append((sgg, dong, jb, "found", r.get("roadAddr"), r.get("admCd"), r.get("rnMgtSn"),
                                 r.get("udrtYn"), int(r.get("buldMnnm") or 0), int(r.get("buldSlno") or 0),
                                 r.get("bdMgtSn"), r.get("bdNm"), len(val)))
                else:
                    rows.append((sgg, dong, jb, "not_found", None, None, None, None, None, None, None, None, len(val)))
            if rows:
                with conn.cursor() as cur:
                    execute_values(cur, """
                        UPDATE juso_addr a SET status=v.status, road_addr=v.road_addr, adm_cd=v.adm_cd,
                          rn_mgt_sn=v.rn, udrt_yn=v.udrt, buld_mnnm=v.mn::int, buld_slno=v.sl::int,
                          bd_mgt_sn=v.bd, bd_nm=v.bdnm, n_results=v.n::int, updated_at=now()
                        FROM (VALUES %s) AS v(sgg_cd, dong, jibun, status, road_addr, adm_cd, rn, udrt, mn, sl, bd, bdnm, n)
                        WHERE a.sgg_cd=v.sgg_cd AND a.dong=v.dong AND a.jibun=v.jibun""", rows)
                conn.commit()
            done = i + len(part)
            print(f"  {done:,}/{len(todo):,}  ({time.time() - t0:.0f}초)")
            if stop:
                print(f"  API 오류로 멈춤: {stop}  → 한도라면 내일 다시 실행하면 이어서 해요.")
                return False
    return True


async def step_coord(conn, k, limit, batch=300):
    with conn.cursor() as cur:
        cur.execute("""SELECT DISTINCT adm_cd, rn_mgt_sn, udrt_yn, buld_mnnm, buld_slno FROM juso_addr
                       WHERE status='found' LIMIT %s""", (limit,))
        todo = cur.fetchall()
    print(f"② 좌표 받기: 건물 {len(todo):,}개")
    sem = asyncio.Semaphore(CONCURRENCY)
    t0 = time.time()
    async with httpx.AsyncClient(timeout=15) as client:
        for i in range(0, len(todo), batch):
            part = todo[i:i + batch]
            res = await asyncio.gather(*[coord_one(client, sem, k, r) for r in part])
            ok, fail, stop = [], [], None
            for r, (kind, val) in zip(part, res):
                if kind == "error":
                    stop = val
                elif val:
                    ok.append((*r, val[0], val[1]))
                else:
                    fail.append(r)
            with conn.cursor() as cur:
                if ok:      # UTM-K(5179) → 위경도(4326) 변환은 PostGIS 로
                    execute_values(cur, """
                        UPDATE juso_addr a SET status='coord_ok', x_utmk=v.x::float8, y_utmk=v.y::float8,
                          lng=ST_X(ST_Transform(ST_SetSRID(ST_MakePoint(v.x::float8, v.y::float8), 5179), 4326)),
                          lat=ST_Y(ST_Transform(ST_SetSRID(ST_MakePoint(v.x::float8, v.y::float8), 5179), 4326)),
                          updated_at=now()
                        FROM (VALUES %s) AS v(adm, rn, udrt, mn, sl, x, y)
                        WHERE a.status='found' AND a.adm_cd=v.adm AND a.rn_mgt_sn=v.rn AND a.udrt_yn=v.udrt
                          AND a.buld_mnnm=v.mn::int AND a.buld_slno=v.sl::int""", ok)
                if fail:
                    execute_values(cur, """
                        UPDATE juso_addr a SET status='coord_fail', updated_at=now()
                        FROM (VALUES %s) AS v(adm, rn, udrt, mn, sl)
                        WHERE a.status='found' AND a.adm_cd=v.adm AND a.rn_mgt_sn=v.rn AND a.udrt_yn=v.udrt
                          AND a.buld_mnnm=v.mn::int AND a.buld_slno=v.sl::int""", fail)
            conn.commit()
            print(f"  {i + len(part):,}/{len(todo):,}  ({time.time() - t0:.0f}초)")
            if stop:
                print(f"  API 오류로 멈춤: {stop}  → 한도라면 내일 다시 실행하면 이어서 해요.")
                return False
    return True


async def run(a):
    conn = get_db_conn()
    with conn.cursor() as cur:
        cur.execute(DDL)
    conn.commit()
    status(conn)
    if a.retry_not_found:     # 맞추는 규칙을 고친 뒤 못 찾은 주소만 다시
        with conn.cursor() as cur:
            cur.execute("UPDATE juso_addr SET status = NULL WHERE status = 'not_found'")
            print(f"못 찾은 주소 {cur.rowcount:,}개를 다시 검색 대상으로")
        conn.commit()
    if a.status:
        return conn.close()
    if a.step in ("search", "all"):
        k = key("JUSO_SEARCH_KEY")
        if not k:
            sys.exit(".env 에 JUSO_SEARCH_KEY 가 없어요")
        if not await step_search(conn, k, a.limit):
            status(conn); return conn.close()
    if a.step in ("coord", "all"):
        k = key("JUSO_COORD_KEY")
        if not k:
            print("JUSO_COORD_KEY 가 아직 없어서 ② 좌표는 건너뜀 (키 받으면 --step coord)")
        else:
            await step_coord(conn, k, a.limit)
    status(conn)
    conn.close()


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--step", choices=["search", "coord", "all"], default="all")
    p.add_argument("--limit", type=int, default=10 ** 7, help="이번에 처리할 최대 개수 (시험용)")
    p.add_argument("--status", action="store_true")
    p.add_argument("--retry_not_found", action="store_true", help="못 찾은 주소만 다시 검색")
    asyncio.run(run(p.parse_args()))


if __name__ == "__main__":
    main()
