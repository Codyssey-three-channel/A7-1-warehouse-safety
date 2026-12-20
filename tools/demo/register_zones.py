"""gen-01-ais 사진을 재생하는 서버에 기준 사진을 잡고 구역 다섯 개(통로, 대차 자리, 통 1–3)를 등록한다.

서버를 띄운 뒤 저장소 폴더에서: uv run python tools/demo/register_zones.py http://127.0.0.1:<포트>
구역 좌표는 gen-01-ais 사진(2720×1530) 기준이다. 지정석은 모두 일반 구역이고 기준 사진에 물건이 놓인 자리로 등록한다. 통로만 중요 구역이다.
"""
import json, sys, time, urllib.request
B = sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8770"
def call(path, body=None, method=None):
    data = None if body is None else json.dumps(body, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(B + path, data=data, method=method or ("POST" if data is not None else "GET"),
                                 headers={"Content-Type": "application/json; charset=utf-8"})
    with urllib.request.urlopen(req) as r:
        return json.loads(r.read().decode("utf-8"))
for _ in range(60):
    try:
        if call("/api/state")["loop"]["latest_photo"]:
            break
    except Exception:
        pass
    time.sleep(0.5)
print("baseline", call("/api/baseline/from-latest", {"memo": ""}).get("id"))
zones = [
    ("통로", "keep_clear", "high", [[264,239],[477,216],[1040,1530],[422,1530]], None),
    ("대차 자리", "home", "normal", [[1040,731],[1463,644],[1932,1040],[1410,1257]], "대차"),
    ("통 1", "home", "normal", [[1533,428],[1795,404],[2006,499],[1740,551]], "통"),
    ("통 2", "home", "normal", [[1740,551],[2006,499],[2249,641],[1996,729]], "통"),
    ("통 3", "home", "normal", [[1996,729],[2249,641],[2614,832],[2313,963]], "통"),
]
for name, kind, imp, poly, item in zones:
    body = {"name": name, "kind": kind, "importance": imp, "polygon": poly}
    if kind == "home":
        body |= {"baseline_occupied": True, "expected": {"item": item, "min_count": 1, "max_count": 1}}
    print(call("/api/zones", body)["id"], name)
