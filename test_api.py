def test_scene_description(token, scene_id):
    url = f"{BACKEND_URL}/api/v1/data/scene/description/sceneId/{scene_id}"
    headers = {"Authorization": f"Bearer {token}"} if token else {}
    print(f"Testing Scene Description for {scene_id}: {url}")
    try:
        response = requests.get(url, headers=headers, timeout=5)
        print(f"Status: {response.status_code}")
        if response.status_code == 200:
            res_json = response.json()
            save_result(f"scene_{scene_id}.json", res_json)
            return res_json
        else:
            print(f"Failed: {response.text}")
    except Exception as e:
        print(f"Error: {e}")
    return None

def test_tiler_stats():
    # Attempt to call statistics on a root URL if possible, or just probe endpoints
    endpoints = ["/statistics", "/cog/statistics", "/docs", "/openapi.json"]
    results = {}
    for ep in endpoints:
        url = f"{TILER_URL}{ep}"
        print(f"Probing Tiler Endpoint: {url}")
        try:
            response = requests.get(url, timeout=5)
            results[ep] = response.status_code
            print(f"  Result: {response.status_code}")
        except Exception as e:
            results[ep] = str(e)
            print(f"  Error: {e}")
    save_result("tiler_probes.json", results)

if __name__ == "__main__":
    token = get_token()
    if token:
        # Test discovered IDs
        ids_to_test = ["SC153032082", "SC607111488", "SC155541969"]
        for sid in ids_to_test:
            test_scene_description(token, sid)
    else:
        print("Could not get token, skipping authenticated tests.")
    test_tiler_stats()
