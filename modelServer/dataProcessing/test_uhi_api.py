import requests
import json
import time

# Local testing URL (common for modelServer)
BASE_URL = "http://localhost:5000/api/v0"

# User provided sample data
bbox_wgs84 = [118.56287425149702, 31.796407185628745, 118.92215568862275, 32.15568862275449]

b4_path = "Landsat8_OLI/L2SP/tif/LC08_L2SP_120038_20211004_02_T1/Band_4.tif"
b5_path = "Landsat8_OLI/L2SP/tif/LC08_L2SP_120038_20211004_02_T1/Band_5.tif"
t10_path = "Landsat8_OLI/L2SP/tif/LC08_L2SP_120038_20211004_02_T1/Band_10.tif"
bucket = "test-images"

# Construct paths suitable for the new API (which also accepts relative paths with bucket if prepended by MinIO EP or we can just send the relative path and let the script format it)
data_payload = {
    "b4_path": f"{bucket}/{b4_path}",
    "b5_path": f"{bucket}/{b5_path}",
    "t10_path": f"{bucket}/{t10_path}",
    "bounding_box": bbox_wgs84
}

endpoints = {
    "NDVI": "/tif/calc_uhi_ndvi",
    "LST": "/tif/calc_uhi_lst",
    "UHI Binary": "/tif/calc_uhi_binary"
}

def test_endpoint(name, endpoint):
    print(f"\n--- Testing {name} Endpoint ---")
    url = f"{BASE_URL}{endpoint}"
    
    # 1. Start Task
    print(f"POST {url}")
    print(f"Payload: {json.dumps(data_payload, indent=2)}")
    try:
        response = requests.post(url, json=data_payload, timeout=5)
        response.raise_for_status()
        res_json = response.json()
        print("Response:", res_json)
        
        task_id = res_json.get("data", {}).get("taskId")
        if not task_id:
            print("Failed to get taskId")
            return
            
        print(f"Task started. ID: {task_id}")
        
    except Exception as e:
        print(f"Request failed: {e}")
        return

    # 2. Poll Status
    status_url = f"{BASE_URL}/task/status"
    result_url = f"{BASE_URL}/task/result"
    
    max_retries = 30
    for i in range(max_retries):
        try:
            status_res = requests.get(status_url, params={"id": task_id})
            status_data = status_res.json()
            status = status_data.get("data", {}).get("status")
            print(f"Attempt {i+1}: Status = {status}")
            
            if status == "COMPLETE":
                # 3. Get Result
                res = requests.get(result_url, params={"id": task_id})
                print("Final Result:", json.dumps(res.json(), indent=2))
                break
            elif status == "ERROR":
                print("Task Failed:", status_data.get("message"))
                break
                
            time.sleep(2)
        except Exception as e:
            print(f"Polling failed: {e}")
            break

if __name__ == "__main__":
    # Test just NDVI first to be safe
    test_endpoint("NDVI", endpoints["NDVI"])
    # test_endpoint("LST", endpoints["LST"])
    # test_endpoint("UHI Binary", endpoints["UHI Binary"])
