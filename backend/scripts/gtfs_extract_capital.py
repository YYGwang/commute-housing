"""
KTDB 전국 대중교통 GTFS(2025년 기준 = 2025년 3월 평일 1일)에서 수도권만 골라내는 스크립트.

수도권 판단 기준 (route세부정보.xlsx의 노선별 관할지역):
  - 도시철도/경전철(KTDB route_type 1) 중 관할지역 '수도권'
  - 시내·마을버스(KTDB route_type 0)와 공항리무진(5) 중 관할지역이 서울·인천·경기 31개 시군
  - 시외버스(3), 일반철도(4), 고속철도(6), 항공(7), 해운(2)은 제외

KTDB의 route_type은 국제 표준과 다르다 (설명서 3)routes). 표준 값을 route_type_std에 같이 남긴다.
  KTDB 0(시내·마을버스) → 표준 3(버스), KTDB 1(도시철도) → 표준 1(지하철), KTDB 5(공항리무진) → 표준 3(버스)

출력 (commute-housing/data/gtfs/capital_202503/, gzip CSV):
  stops, routes, trips, stop_times, transfers

실행 (backend 디렉토리에서):
    python3 scripts/gtfs_extract_capital.py
"""
import io
import os
import zipfile

import pandas as pd

DATA_DIR = os.path.join(os.path.dirname(__file__), "../../data")
ZIP_PATH = os.path.join(DATA_DIR, "대중교통GTFS(2025년 기준).zip")
OUT_DIR = os.path.join(DATA_DIR, "gtfs", "capital_202503")

GYEONGGI = [
    "수원", "성남", "의정부", "안양", "부천", "광명", "평택", "동두천", "안산", "고양", "과천",
    "구리", "남양주", "오산", "시흥", "군포", "의왕", "하남", "용인", "파주", "이천", "안성",
    "김포", "화성", "광주(경기)", "양주", "포천", "여주", "연천", "가평", "양평", "경기",
]
BUS_REGIONS = set(["서울", "인천"] + GYEONGGI)
KTDB_TO_STD_ROUTE_TYPE = {0: 3, 1: 1, 5: 3}


def zip_member(z: zipfile.ZipFile, suffix: str) -> zipfile.ZipInfo:
    for info in z.infolist():
        name = info.filename if info.flag_bits & 0x800 else info.filename.encode("cp437").decode("cp949")
        if name.endswith(suffix):
            return info
    raise FileNotFoundError(suffix)


def read_csv(z, suffix, **kw):
    with z.open(zip_member(z, suffix)) as f:
        return pd.read_csv(io.TextIOWrapper(f, "utf-8-sig"), dtype=str, **kw)


def main():
    os.makedirs(OUT_DIR, exist_ok=True)
    z = zipfile.ZipFile(ZIP_PATH)

    # 1) 노선 선택 (관할지역은 세부정보 엑셀에만 있음. 8번째 줄이 헤더)
    with z.open(zip_member(z, "route세부정보.xlsx")) as f:
        detail = pd.read_excel(io.BytesIO(f.read()), sheet_name=0, header=7, dtype=str)
    detail.columns = ["route_id", "agency_id", "route_short_name", "route_long_name",
                      "route_type", "region_name", "route_cate"]
    detail["route_type"] = detail["route_type"].astype(int)
    is_rail = (detail["route_type"] == 1) & (detail["region_name"] == "수도권")
    is_bus = detail["route_type"].isin([0, 5]) & detail["region_name"].isin(BUS_REGIONS)
    routes = detail[is_rail | is_bus].copy()
    routes["route_type_std"] = routes["route_type"].map(KTDB_TO_STD_ROUTE_TYPE)
    route_ids = set(routes["route_id"])

    # 2) 운행 회차
    trips = read_csv(z, "trips.txt")
    trips = trips[trips["route_id"].isin(route_ids)]
    trip_ids = set(trips["trip_id"])

    # 3) 시각표 (1.4GB라 나눠 읽으며 거른다)
    out_st = os.path.join(OUT_DIR, "stop_times.csv.gz")
    n_rows, first, used_stops = 0, True, set()
    with z.open(zip_member(z, "stop_times.txt")) as f:
        for chunk in pd.read_csv(io.TextIOWrapper(f, "utf-8-sig"), dtype=str, chunksize=2_000_000):
            part = chunk[chunk["trip_id"].isin(trip_ids)]
            part.to_csv(out_st, index=False, mode="w" if first else "a", header=first, compression="gzip")
            n_rows += len(part)
            first = False
            used_stops |= set(part["stop_id"])

    # 4) 정류장·환승
    stops = read_csv(z, "stops.txt")
    stops = stops[stops["stop_id"].isin(used_stops)]
    transfers = read_csv(z, "transfers.txt")
    transfers = transfers[transfers["from_stop_id"].isin(used_stops) & transfers["to_stop_id"].isin(used_stops)]

    routes.to_csv(os.path.join(OUT_DIR, "routes.csv.gz"), index=False, compression="gzip")
    trips.to_csv(os.path.join(OUT_DIR, "trips.csv.gz"), index=False, compression="gzip")
    stops.to_csv(os.path.join(OUT_DIR, "stops.csv.gz"), index=False, compression="gzip")
    transfers.to_csv(os.path.join(OUT_DIR, "transfers.csv.gz"), index=False, compression="gzip")

    print(f"[노선] {len(routes)} (철도 {int(is_rail.sum())}, 버스 {int(is_bus.sum())})")
    print("[버스 관할지역 상위]", routes[routes['route_type'] != 1]['region_name'].value_counts().head(8).to_dict())
    print(f"[운행 회차] {len(trips)}")
    print(f"[시각표 행] {n_rows}")
    print(f"[정류장·역] {len(stops)} (버스 {stops['stop_id'].str.startswith('BS').sum()}, "
          f"철도 {stops['stop_id'].str.startswith('RS').sum()})")
    print(f"[철도 환승] {len(transfers)}")
    print(f"[저장 위치] {os.path.abspath(OUT_DIR)}")


if __name__ == "__main__":
    main()
