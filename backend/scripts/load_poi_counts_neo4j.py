"""
건물(Building)마다 주변 업종별 가게 수를 세어 속성으로 넣는다 (docs/ontology.md R14).

  (:Building {poi500_cafe: 120, poi500_korean: 308, ...})   반경 POI_RADIUS_M(500m) 안 가게 수
  (:Building {near_cafe_m: 35, near_supermarket_m: 210, ...})  업종별 가장 가까운 가게까지 직선거리 (R15)

데이터: 소상공인시장진흥공단 상가(상권)정보 (data/상가/…/*_서울_*.csv, *_경기_*.csv, *_인천_*.csv)
  - 인천도 읽는다: 부천·김포 경계 건물의 500m 안에 인천 가게가 들어오기 때문
  - 좌표는 파일에 있는 경도·위도를 그대로 쓴다
  - 개수는 하나하나 확인할 수 있는 사실이라 저장한다 (R6 예외). 가격 통계와 다르다

업종 → 속성 이름은 app/core/ontology_rules.py의 POI_CATEGORIES 한 곳에서 정한다. 챗봇·Text2Cypher도 이 표를 쓴다.

실행 (backend 디렉토리에서):
    python3 scripts/load_poi_counts_neo4j.py --dry-run   # 파일만 읽어 업종별 가게 수 확인
    python3 scripts/load_poi_counts_neo4j.py             # 건물마다 계산해서 Neo4j에 저장
"""
import argparse
import os
import sys
import unicodedata
from collections import defaultdict

import numpy as np
import pandas as pd

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from dotenv import load_dotenv
load_dotenv(os.path.join(os.path.dirname(__file__), "../../.env"))

from app.core.ontology_rules import POI_CATEGORIES, POI_NEAR_PROPS, POI_PROPS, POI_RADIUS_M

POI_DIR = os.path.join(os.path.dirname(__file__), "../../data/상가")
REGIONS = ["서울", "경기", "인천"]
BATCH = 5000

CATEGORIES = POI_CATEGORIES   # 업종 표는 app/core/ontology_rules.py 한 곳에서 관리
PROP = POI_PROPS


def read_shops() -> pd.DataFrame:
    folders = [os.path.join(POI_DIR, d) for d in os.listdir(POI_DIR) if os.path.isdir(os.path.join(POI_DIR, d))]
    if not folders:
        raise SystemExit("data/상가/ 아래에 압축을 푼 폴더가 없습니다.")
    files = {unicodedata.normalize("NFC", f): os.path.join(folders[0], f) for f in os.listdir(folders[0])}
    parts = []
    for region in REGIONS:
        path = next((p for n, p in files.items() if f"_{region}_" in n and n.endswith(".csv")), None)
        if path is None:
            raise SystemExit(f"{region} 파일이 없습니다.")
        parts.append(pd.read_csv(path, dtype=str, usecols=[
            "상권업종중분류명", "상권업종소분류명", "경도", "위도"]))
    df = pd.concat(parts, ignore_index=True).dropna(subset=["경도", "위도"])
    df["lat"] = df["위도"].astype(float)
    df["lng"] = df["경도"].astype(float)
    # 가게 × 업종 표 (True/False). 한 가게가 여러 업종에 들어갈 수 있다 (예: 치과는 치과이면서 의원)
    mask = np.zeros((len(df), len(CATEGORIES)), dtype=bool)
    for i, (_, _, level, name) in enumerate(CATEGORIES):
        col = "상권업종중분류명" if level == "중" else "상권업종소분류명"
        mask[:, i] = (df[col] == name).to_numpy()
    keep = mask.any(axis=1)
    shops = df.loc[keep, ["lat", "lng"]].reset_index(drop=True)
    shops.attrs["mask"] = mask[keep]
    return shops


def count_near(b_lat, b_lng, shops: pd.DataFrame, radius_m: float) -> np.ndarray:
    """건물마다 반경 안 업종별 가게 수 → (건물 수, 업종 수) 배열. 반경 크기 격자로 후보를 먼저 고른다."""
    lat0 = np.radians(np.mean(b_lat))
    cy, cx = radius_m / 111_320.0, radius_m / (111_320.0 * np.cos(lat0))
    s_lat, s_lng, s_mask = shops.lat.to_numpy(), shops.lng.to_numpy(), shops.attrs["mask"]
    cells = defaultdict(list)
    for j, key in enumerate(zip((s_lat // cy).astype(int), (s_lng // cx).astype(int))):
        cells[key].append(j)
    cells = {k: np.array(v) for k, v in cells.items()}
    out = np.zeros((len(b_lat), len(CATEGORIES)), dtype=np.int32)
    for i, (la, lo) in enumerate(zip((b_lat // cy).astype(int), (b_lng // cx).astype(int))):
        cand = [cells[k] for k in ((la + dy, lo + dx) for dy in (-1, 0, 1) for dx in (-1, 0, 1)) if k in cells]
        if not cand:
            continue
        cand = np.concatenate(cand)
        p1, p2 = np.radians(b_lat[i]), np.radians(s_lat[cand])
        h = np.sin((p2 - p1) / 2) ** 2 + np.cos(p1) * np.cos(p2) * np.sin(np.radians(s_lng[cand] - b_lng[i]) / 2) ** 2
        near = cand[2 * 6_371_000 * np.arcsin(np.sqrt(h)) <= radius_m]
        out[i] = s_mask[near].sum(axis=0)
        if (i + 1) % 10000 == 0:
            print(f"    {i + 1}/{len(b_lat)} 건물 계산")
    return out


def nearest_m(b_lat, b_lng, shops: pd.DataFrame) -> np.ndarray:
    """건물마다 업종별 가장 가까운 가게까지 직선거리(m) → (건물 수, 업종 수) 배열 (R15).
    ★ 위경도를 평균 위도 기준 미터 좌표로 펴고(수도권 범위라 오차 1% 미만) 업종마다 cKDTree 를 만들어
      '가장 가까운 점 1개'를 찾는다. 건물 13.7만 × 업종 18종도 몇 초면 끝난다 (걷기 계산의 snap 과 같은 도구).
      그 업종 가게가 한 곳도 없으면 -1."""
    from scipy.spatial import cKDTree
    lat0 = np.radians(np.mean(b_lat))
    to_xy = lambda la, lo: np.column_stack([lo * 111_320.0 * np.cos(lat0), la * 111_320.0])
    bxy = to_xy(np.asarray(b_lat), np.asarray(b_lng))
    sxy = to_xy(shops.lat.to_numpy(), shops.lng.to_numpy())
    mask = shops.attrs["mask"]
    out = np.full((len(bxy), len(CATEGORIES)), -1, dtype=np.int32)
    for j in range(len(CATEGORIES)):
        pts = sxy[mask[:, j]]
        if len(pts):
            d, _ = cKDTree(pts).query(bxy, k=1)
            out[:, j] = np.rint(d).astype(np.int32)
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()

    shops = read_shops()
    print(f"[상가 정보] {', '.join(REGIONS)} 가게 중 업종 표에 해당하는 {len(shops)}곳")
    counts = shops.attrs["mask"].sum(axis=0)
    for i, (key, ko, _, _) in enumerate(CATEGORIES):
        print(f"  {ko:12s} {PROP[key]:24s} {counts[i]:>7}곳")
    if args.dry_run:
        return

    from neo4j import GraphDatabase
    from app.core.config import settings
    driver = GraphDatabase.driver(settings.NEO4J_URI, auth=(settings.NEO4J_USER, settings.NEO4J_PASSWORD))
    try:
        with driver.session() as s:
            bld = [dict(r) for r in s.run("MATCH (b:Building) RETURN b.building_key AS k, b.lat AS lat, b.lng AS lng")]
            if not bld:
                raise SystemExit("Building이 없습니다. load_buildings_neo4j.py를 먼저 실행하세요.")
            print(f"[계산] 건물 {len(bld)}개 × 반경 {POI_RADIUS_M}m")
            b_lat, b_lng = np.array([b["lat"] for b in bld]), np.array([b["lng"] for b in bld])
            arr = count_near(b_lat, b_lng, shops, POI_RADIUS_M)
            near = nearest_m(b_lat, b_lng, shops)          # R15 업종별 가장 가까운 가게까지 직선거리
            rows = [{"k": b["k"], "props": {**{PROP[key]: int(arr[i, j]) for j, (key, *_) in enumerate(CATEGORIES)},
                                            **{POI_NEAR_PROPS[key]: int(near[i, j]) for j, (key, *_) in enumerate(CATEGORIES)}}}
                    for i, b in enumerate(bld)]
            for i in range(0, len(rows), BATCH):
                s.run("UNWIND $rows AS r MATCH (b:Building {building_key: r.k}) SET b += r.props", rows=rows[i:i + BATCH])
            print("[저장 완료] 예시:", rows[0])
            r = s.run(f"MATCH (b:Building) RETURN count(b) AS n, "
                      f"count(CASE WHEN b.{PROP['cafe']} = 0 THEN 1 END) AS no_cafe, "
                      f"max(b.{PROP['cafe']}) AS max_cafe").single()
            print(f"  건물 {r['n']} / 500m 안 카페 0곳인 건물 {r['no_cafe']} / 카페 가장 많은 건물 {r['max_cafe']}곳")
            # 가장 가까운 거리 점검: 업종별 중간 건물의 거리 (데이터 점검용 출력, 서비스에는 안 씀)
            for j, (key, ko, *_) in enumerate(CATEGORIES):
                col = near[:, j][near[:, j] >= 0]
                print(f"  {ko:12s} 가장 가까운 가게: 건물 절반이 {int(np.median(col)):>5}m 안, 가장 먼 건물 {int(col.max()):>6}m")
    finally:
        driver.close()


if __name__ == "__main__":
    main()
