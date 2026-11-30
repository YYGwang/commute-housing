"""
R5(r5py) 비교용: 우리가 뽑아 둔 수도권 GTFS(data/gtfs/capital_202503/*.csv.gz)를 표준 GTFS zip 한 개로 묶는다.

- R5 는 GTFS 를 zip 으로 받는다. 우리 추출본엔 agency/calendar 가 없어서 원본 KTDB zip 에서 가져온다.
- KTDB 의 route_type 은 국제 표준과 번호가 다르다 (KTDB 0 = 시내버스, 표준 0 = 트램).
  → 표준 값(route_type_std: 1 지하철, 3 버스)으로 바꿔 넣는다. 안 바꾸면 R5 가 버스를 트램으로 안다.
- 같은 데이터로 우리 엔진과 R5 를 비교해야 차이가 "알고리즘·규칙 차이"로만 남는다.

실행 (backend 디렉토리에서, 아무 가상환경이나 — pandas 만 있으면 됨):
    python scripts/build_r5_gtfs_zip.py
출력: commute-housing/data/r5/capital_202503_gtfs.zip  (git 에 안 올림)
"""
import io
import os
import zipfile

import pandas as pd

DATA = os.path.join(os.path.dirname(__file__), "../../data")
SRC = os.path.join(DATA, "gtfs", "capital_202503")
KTDB_ZIP = os.path.join(DATA, "대중교통GTFS(2025년 기준).zip")
OUT_DIR = os.path.join(DATA, "r5")
OUT = os.path.join(OUT_DIR, "capital_202503_gtfs.zip")


def ktdb_member(z: zipfile.ZipFile, suffix: str) -> bytes:
    for info in z.infolist():
        name = info.filename if info.flag_bits & 0x800 else info.filename.encode("cp437").decode("cp949")
        if name.endswith(suffix):
            return z.read(info)
    raise FileNotFoundError(suffix)


def main():
    os.makedirs(OUT_DIR, exist_ok=True)
    with zipfile.ZipFile(KTDB_ZIP) as z:
        agency = ktdb_member(z, "agency.txt")
        calendar = ktdb_member(z, "calendar.txt")

    routes = pd.read_csv(os.path.join(SRC, "routes.csv.gz"), dtype=str)
    routes["route_type"] = routes["route_type_std"]
    routes = routes[["route_id", "agency_id", "route_short_name", "route_long_name", "route_type"]]

    with zipfile.ZipFile(OUT, "w", compression=zipfile.ZIP_DEFLATED) as out:
        out.writestr("agency.txt", agency)
        out.writestr("calendar.txt", calendar)
        out.writestr("routes.txt", routes.to_csv(index=False))
        for name in ["stops", "trips", "transfers"]:
            out.writestr(f"{name}.txt", pd.read_csv(os.path.join(SRC, f"{name}.csv.gz"), dtype=str).to_csv(index=False))
            print(f"  {name}.txt")
        # stop_times 는 커서(약 1천만 줄) 조금씩 읽어서 쓴다
        with out.open("stop_times.txt", "w") as f:
            for i, chunk in enumerate(pd.read_csv(os.path.join(SRC, "stop_times.csv.gz"), dtype=str, chunksize=1_000_000)):
                f.write(chunk.to_csv(index=False, header=(i == 0)).encode())
                print(f"  stop_times.txt {(i + 1) * 1_000_000:,}줄...")
    print(f"완료: {OUT} ({os.path.getsize(OUT) / 1e6:.0f}MB)")


if __name__ == "__main__":
    main()
