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

if __name__ == "__main__":
    token = login("lingkai.shi@nnu.edu.cn", "123456")
    if not token:
        print("Login failed")
        exit()
    
    headers = {"Authorization": f"Bearer {token}"}
    payload = {
        "startTime": "2020-01-01T00:00:00",
        "endTime": "2025-12-31T23:59:59",
        "regionId": 370102,
        "cloud": 100,
        "resolution": 10
    }
    
    # SceneControllerV2 query
    url = f"{BACKEND_URL}/api/v2/data/scene/time/cloud/region"
    try:
        response = requests.post(url, json=payload, headers=headers)
        res_json = response.json()
        print(f"Found {len(res_json)} scenes in V2 query.")
        if res_json:
            for scene in res_json[:5]:
                print(f"SceneId: {scene.get('sceneId')}, ProductId: {scene.get('productId')}, Time: {scene.get('sceneTime')}")
    except Exception as e:
        print(f"Error: {e}")
