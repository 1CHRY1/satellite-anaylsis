import requests
import json

BACKEND_URL = "http://223.2.47.44:8999"

def login(username, password):
    url = f"{BACKEND_URL}/api/v1/user/login"
    payload = {"email": username, "password": password}
    try:
        response = requests.post(url, json=payload, timeout=10)
        if response.status_code == 200:
            res = response.json()
            if res.get("status") == 1:
                return res["data"]["accessToken"]
    except Exception as e:
        print(f"Login error: {e}")
    return None

def query_scenes_v3(token, region_id, startTime, endTime, resolution):
    url = f"{BACKEND_URL}/api/v3/data/scene/time/region"
    headers = {"Authorization": f"Bearer {token}"}
    payload = {
        "startTime": startTime,
        "endTime": endTime,
        "regionId": region_id,
        "resolution": resolution
    }
    response = requests.post(url, json=payload, headers=headers)
    return response.json()

if __name__ == "__main__":
    token = login("lingkai.shi@nnu.edu.cn", "123456")
    if not token:
        print("Login failed")
        exit()
    
    region_id = 370102  # 历下区
    
    ranges = [
        ("2020-01-01T00:00:00", "2025-12-31T23:59:59", 10),
        ("2020-01-01T00:00:00", "2025-12-31T23:59:59", 2),
        ("2020-01-01T00:00:00", "2025-12-31T23:59:59", 30),
        ("2010-01-01T00:00:00", "2025-12-31T23:59:59", 10)
    ]
    
    for start, end, res in ranges:
        print(f"Testing Range: {start} to {end} with Resolution {res}...")
        result = query_scenes_v3(token, region_id, start, end, res)
        total = result.get("total", 0)
        print(f"Total found: {total}")
        if total > 0:
            dataset = result.get("dataset", {})
            for key, val in dataset.items():
                if val.get("total", 0) > 0:
                    print(f"  Category {key} has {val['total']} items. Example: {val['dataList'][0]}")
            break
