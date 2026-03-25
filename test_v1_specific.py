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
    
    # Specific IDs found in V3
    sensorId = "SE77476"
    productId = "P77476176"
    
    # Lixia bbox (broader)
    bbox_geom = {
        "type": "Polygon",
        "coordinates": [[[116.8, 36.5], [117.3, 36.5], [117.3, 36.8], [116.8, 36.8], [116.8, 36.5]]]
    }
    
    url_v1 = f"{BACKEND_URL}/api/v1/data/scene/sensorId/productId/time/area"
    payload_v1 = {
        "sensorId": sensorId,
        "productId": productId,
        "startTime": "2020-01-01T00:00:00",
        "endTime": "2025-12-31T23:59:59",
        "geometry": bbox_geom
    }
    try:
        res_v1 = requests.post(url_v1, json=payload_v1, headers=headers).json()
        features = res_v1.get("features", [])
        print(f"Found {len(features)} scenes for {sensorId}/{productId} in Jinan area.")
        if features:
            for feat in features[:3]:
                props = feat.get("properties", {})
                print(f"SceneId: {props.get('sceneId')}, Time: {props.get('sceneTime')}")
    except Exception as e:
        print(f"V1 Error: {e}")
