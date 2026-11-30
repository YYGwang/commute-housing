"""
비교에서 차이가 큰 출발점의 우리 엔진 경로를 구간별로 보여준다 (compare_r5.py 와 같은 출발점).

    WALK_MODE=network python show_route.py o23 o24
    python show_route.py o23 o24                     # 직선 걷기로
"""
import sys

import compare_r5 as c
from compare_r5 import transit_router as t

DEST = (37.498103, 127.028079)

ids = sys.argv[1:] or ["o23", "o24"]
o = c.sample_origins(*DEST, 100, 20, 42).set_index("id")
res = t.latest_departures(*DEST, 9 * 3600)
print(f"걷기: {res['walk']}")
for i in ids:
    r = t.route_from(res, o.loc[i, "lat"], o.loc[i, "lng"])
    print(f"\n{i} {o.loc[i, 'near_stop']} ({o.loc[i, 'lat']:.6f}, {o.loc[i, 'lng']:.6f}) → {r['소요_분']}분, {r['출발']} 출발")
    for leg in r["경로"]:
        print("   ", leg["수단"], leg.get("내용") or leg.get("노선"), leg.get("걸린_시간") or leg.get("탑승_시간"),
              f"기다림 {leg['기다림']}" if "기다림" in leg else "", leg.get("탑승", ""))
