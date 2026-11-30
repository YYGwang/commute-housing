"""
DEM(.img) 파일 기본 정보 확인용 스크립트.
관악구 프로젝트 backend/.venv에서 실행:

    cd commute-housing/backend
    source .venv/bin/activate
    pip install rasterio
    python3 ../../check_dem.py   # 또는 파일을 옮긴 위치에 맞게 경로 수정

(rasterio 설치가 안 되면: pip install gdal 로 대체하거나, QGIS를 설치해서
 그냥 파일을 열어 눈으로 확인하는 방법도 있음)
"""
import rasterio

path = "../한반도90m_GRS80.img"  # 실제 파일 위치에 맞게 수정

with rasterio.open(path) as src:
    print("driver:", src.driver)
    print("crs:", src.crs)
    print("width, height:", src.width, src.height)
    print("bounds:", src.bounds)
    print("resolution (x, y):", src.res)
    print("dtypes:", src.dtypes)
    print("nodata:", src.nodata)
    print("band count:", src.count)
    print("\ncrs가 EPSG:4326(위경도)이 아니라 투영좌표계(TM 등)일 가능성이 높음.")
    print("실제 좌표 조회는 crs 확인 후 다음 단계에서 진행.")
