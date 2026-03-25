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
        "resolution": 10
    }
    # SceneControllerV3 query
    url = f"{BACKEND_URL}/api/v3/data/scene/time/region"
    try:
        # Note: SceneControllerV3 returns a report with cached results.
        # To get the actual scene list, we might need another call or check the full report.
        # But wait, SceneControllerV3.getScenesCoverageReportByTimeAndRegion returns CoverageReportVO.
        # CoverageReportVO has dataset which has dataList.
        response = requests.post(url, json=payload, headers=headers)
        res_json = response.json()
        print("Query Results (Summary):")
        for key, item in res_json.get("dataset", {}).items():
            if item.get("total", 0) > 0:
                print(f"Category: {key}")
                # The dataList seems to contain sensorInfo, but does it have sceneId?
                # Let's check SceneDataServiceV3.buildCoverageReport
                # It maps to {sensorName, platformName, sensorId, productId}
                # It doesn't seem to have sceneId in the dataList of the report.
                # However, the user might want to query scenes in V1 style to get sceneIds.
                print(f"DataList sample: {item.get('dataList')[0]}")
    except Exception as e:
        print(f"Error: {e}")

    # Let's try V1 query for Lixia with a point/bbox to get actual sceneIds
    # Center of Lixia approx 117.07, 36.65
    url_v1 = f"http://223.2.47.44:8999/api/v1/data/scene/sensorId/productId/time/area"
    payload_v1 = {
        "startTime": "2020-01-01T00:00:00",
        "endTime": "2025-12-31T23:59:59",
        "geometry": {"type":"Point","coordinates":[117.07, 36.65]}
    }
    try:
        res_v1 = requests.post(url_v1, json=payload_v1, headers=headers).json()
        print(f"V1 Query Result (first few features):")
        features = res_v1.get("features", [])
        if features:
            for feat in features[:3]:
                props = feat.get("properties", {})
                print(f"  SceneId: {props.get('sceneId')}, ProductId: {props.get('productId')}, Time: {props.get('sceneTime')}")
    except Exception as e:
        print(f"V1 Error: {e}")
