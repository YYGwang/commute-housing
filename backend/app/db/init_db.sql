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

-- 공간 인덱스 (ST_Within 쿼리 성능)
CREATE INDEX IF NOT EXISTS idx_properties_geom ON properties USING GIST (geom);

-- 일반 인덱스
CREATE INDEX IF NOT EXISTS idx_properties_contract_type ON properties (contract_type);
CREATE INDEX IF NOT EXISTS idx_properties_deposit ON properties (deposit_man_won);
CREATE INDEX IF NOT EXISTS idx_properties_deal_date ON properties (deal_date);
