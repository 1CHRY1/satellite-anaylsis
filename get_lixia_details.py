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
    
    adcode = 370102  # 历下区
    headers = {"Authorization": f"Bearer {token}"}
    
    # Get Region Info for center
    url_info = f"{BACKEND_URL}/api/v1/data/region/level/district"
    res_info = requests.get(url_info, headers=headers).json()
    lixia_info = next((d for d in res_info if d["adcode"] == adcode), None)
    print(f"Lixia Info: {lixia_info}")
    
    # Get Boundary
    url_boundary = f"{BACKEND_URL}/api/v1/data/region/boundary/{adcode}"
    res_boundary = requests.get(url_boundary, headers=headers).json()
    print(f"Lixia Boundary: {json.dumps(res_boundary, ensure_ascii=False)}")
