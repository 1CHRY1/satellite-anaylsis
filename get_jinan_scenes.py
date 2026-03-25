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
    
    # Get Lixia window
    url_window = f"{BACKEND_URL}/api/v1/data/region/window/region/370102"
    window = requests.get(url_window, headers=headers).json()
    print(f"Lixia Window: {window}")
    
    # Construct BBox geometry from window
    # ViewWindowVO structure? Let's assume it has minX, minY, maxX, maxY
    # Actually let's just use the window directly if it's a GeoJSON or something.
    # Looking at the code: return ResponseEntity.ok(regionDataService.getRegionWindowById(regionId));
    
    # Let's just use a broad bbox for Jinan if window fails: [116.8, 36.5, 117.3, 36.8]
    bbox_geom = {
        "type": "Polygon",
        "coordinates": [[[116.8, 36.5], [117.3, 36.5], [117.3, 36.8], [116.8, 36.8], [116.8, 36.5]]]
    }
    
    url_v1 = f"{BACKEND_URL}/api/v1/data/scene/sensorId/productId/time/area"
    payload_v1 = {
        "startTime": "2020-01-01T00:00:00",
        "endTime": "2025-12-31T23:59:59",
        "geometry": bbox_geom
    }
    res_v1 = requests.post(url_v1, json=payload_v1, headers=headers).json()
    features = res_v1.get("features", [])
    print(f"Found {len(features)} scenes in Jinan area.")
    if features:
        for feat in features[:5]:
            props = feat.get("properties", {})
            geom = feat.get("geometry", {})
            print(f"SceneId: {props.get('sceneId')}, ProductId: {props.get('productId')}, Time: {props.get('sceneTime')}, Center: {geom.get('coordinates')}")
