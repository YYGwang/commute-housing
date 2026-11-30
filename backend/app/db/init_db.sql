-- PostGIS 확장 활성화
CREATE EXTENSION IF NOT EXISTS postgis;

-- 단독다가구 전월세 매물 테이블
CREATE TABLE IF NOT EXISTS properties (
    id              SERIAL PRIMARY KEY,
    sigungu         TEXT,
    dong            TEXT,
    jibun           TEXT,
    full_address    TEXT NOT NULL,
    floor           TEXT,
    house_type      TEXT,                  -- 단독/다가구/연립/다세대 등 (SH vs RH 출처 구분용)
    building_name   TEXT,                  -- 연립다세대명 등 건물명 (RH 데이터 전용, SH는 NULL)
    area_m2         NUMERIC(8, 2),
    deposit_man_won INTEGER,               -- 보증금 (만원)
    monthly_rent_man_won INTEGER DEFAULT 0, -- 월세 (만원, 전세=0)
    contract_type   TEXT,                  -- '전세' | '월세'
    deal_date       DATE,
    build_year      TEXT,
    lat             NUMERIC(10, 7),        -- 위도 (y)
    lng             NUMERIC(10, 7),        -- 경도 (x)
    geom            GEOMETRY(Point, 4326), -- PostGIS 공간 컬럼
    created_at      TIMESTAMPTZ DEFAULT NOW()
);

-- 기존에 이미 생성된 테이블에도 신규 컬럼 반영 (CREATE TABLE IF NOT EXISTS는 기존 테이블엔 영향 없음)
ALTER TABLE properties ADD COLUMN IF NOT EXISTS house_type TEXT;
ALTER TABLE properties ADD COLUMN IF NOT EXISTS building_name TEXT;

-- 공간 인덱스 (ST_Within 쿼리 성능)
CREATE INDEX IF NOT EXISTS idx_properties_geom ON properties USING GIST (geom);

-- 일반 인덱스
CREATE INDEX IF NOT EXISTS idx_properties_contract_type ON properties (contract_type);
CREATE INDEX IF NOT EXISTS idx_properties_deposit ON properties (deposit_man_won);
CREATE INDEX IF NOT EXISTS idx_properties_deal_date ON properties (deal_date);

-- 중복 방지용 복합 유니크 제약 (동일 거래 재삽입 방지, ON CONFLICT DO NOTHING이 실제로 동작하려면 필요)
DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM pg_constraint WHERE conname = 'properties_dedup_key'
    ) THEN
        ALTER TABLE properties
        ADD CONSTRAINT properties_dedup_key
        UNIQUE (full_address, deposit_man_won, monthly_rent_man_won, contract_type, deal_date, area_m2, build_year);
    END IF;
END $$;
