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

def get_regions_by_level(level, token):
    url = f"{BACKEND_URL}/api/v1/data/region/level/{level}"
    headers = {"Authorization": f"Bearer {token}"}
    response = requests.get(url, headers=headers)
    return response.json()

def get_regions_by_parent(parent_id, token):
    url = f"{BACKEND_URL}/api/v1/data/region/parent/{parent_id}"
    headers = {"Authorization": f"Bearer {token}"}
    response = requests.get(url, headers=headers)
    return response.json()

def query_scenes_v3(token, region_id):
    url = f"{BACKEND_URL}/api/v3/data/scene/time/region"
    headers = {"Authorization": f"Bearer {token}"}
    payload = {
        "startTime": "2024-01-01T00:00:00",
        "endTime": "2024-12-31T23:59:59",
        "regionId": region_id,
        "resolution": 10
    }
    response = requests.post(url, json=payload, headers=headers)
    return response.json()

if __name__ == "__main__":
    token = login("lingkai.shi@nnu.edu.cn", "123456")
    if not token:
        print("Login failed")
        exit()
    
    # 1. Find 山东省
    provinces = get_regions_by_level("province", token)
    shandong = next((p for p in provinces if "山东" in p["regionName"]), None)
    if not shandong:
        print(f"Shandong not found in {provinces}")
        exit()
    print(f"Shandong: {shandong}")
    
    # 2. Find 济南市
    cities = get_regions_by_parent(shandong["adcode"], token)
    jinan = next((c for c in cities if "济南" in c["regionName"]), None)
    if not jinan:
        print(f"Jinan not found in {cities}")
        exit()
    print(f"Jinan: {jinan}")
    
    # 3. Find 历下区
    districts = get_regions_by_parent(jinan["adcode"], token)
    lixia = next((d for d in districts if "历下" in d["regionName"]), None)
    if not lixia:
        print(f"Lixia not found in {districts}")
        exit()
    print(f"Lixia: {lixia}")
    
    # 4. Test query
    result = query_scenes_v3(token, lixia["adcode"])
    print("Query Result Summary:")
    print(json.dumps(result, indent=2, ensure_ascii=False))
