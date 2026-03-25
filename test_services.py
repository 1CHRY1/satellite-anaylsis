import requests
import json
import os

BACKEND_URL = "http://223.2.34.8:31584"
MODEL_SERVER_URL = "http://223.2.34.8:30500"
TILER_URL = "http://223.2.34.8:31800"

# Target log directory
LOG_DIR = "api_test_results"
if not os.path.exists(LOG_DIR):
    os.makedirs(LOG_DIR)

def save_result(filename, data):
    with open(os.path.join(LOG_DIR, filename), 'w', encoding='utf-8') as f:
        json.dump(data, f, ensure_ascii=False, indent=2)

def login_robust(login_input, password):
    url = f"{BACKEND_URL}/api/v1/user/login"
    
    # Try 1: Send as email
    print(f"Attempt 1: Sending as 'email'...")
    payload = {"email": login_input, "password": password}
    try:
        response = requests.post(url, json=payload, timeout=10)
        if response.status_code == 200:
            res_json = response.json()
            if res_json.get("status") == 1:
                print("Login Success (as email)")
                return res_json.get("data", {}).get("accessToken")
    except Exception: pass

    # Try 2: Send as userName
    print(f"Attempt 2: Sending as 'userName'...")
    payload = {"userName": login_input, "password": password}
    try:
        response = requests.post(url, json=payload, timeout=10)
        if response.status_code == 200:
            res_json = response.json()
            if res_json.get("status") == 1:
                print("Login Success (as userName)")
                return res_json.get("data", {}).get("accessToken")
    except Exception: pass

    return None

def test_sensor_list(token):
    url = f"{BACKEND_URL}/api/v1/data/sensor"
    headers = {"Authorization": f"Bearer {token}"}
    print(f"Fetching sensor list from {url}...")
    try:
        response = requests.get(url, headers=headers, timeout=10)
        if response.status_code == 200:
            res_json = response.json()
            save_result("sensor_list.json", res_json)
            return res_json
    except Exception as e:
        print(f"Error fetching sensors: {e}")
    return None

def test_products(token, sensor_id):
    url = f"{BACKEND_URL}/api/v1/data/product/sensorId/{sensor_id}"
    headers = {"Authorization": f"Bearer {token}"}
    print(f"Fetching products for sensor {sensor_id}...")
    try:
        response = requests.get(url, headers=headers, timeout=10)
        if response.status_code == 200:
            res_json = response.json()
            save_result(f"products_{sensor_id}.json", res_json)
            return res_json
    except Exception as e:
        print(f"Error: {e}")
    return None

def test_tiler_version():
    url = f"{TILER_URL}/openapi.json"
    print(f"Checking Tiler status at {url}...")
    try:
        response = requests.get(url, timeout=10)
        if response.status_code == 200:
            save_result("tiler_version.json", response.json())
            print("Tiler is up and running.")
    except Exception as e:
        print(f"Error: {e}")

if __name__ == "__main__":
    username = "lingkai.shi@nnu.edu.cn"
    password = "123456"
    
    token = login_robust(username, password)
    
    if token:
        print("Final Login Successful!")
        sensors = test_sensor_list(token)
        if sensors:
            # Test first few sensors for products
            for s in sensors[:5]:
                sid = s.get("sensorId")
                if sid:
                    test_products(token, sid)
    else:
        print("All login attempts failed.")
            
    test_tiler_version()
