import mysql.connector
import json
import os

def get_valid_data():
    db_config = {
        "host": "223.2.47.202",
        "user": "root",
        "password": "123456",
        "database": "satellite"
    }
    
    print(f"Connecting to MySQL: {db_config['host']}")
    try:
        conn = mysql.connector.connect(**db_config)
        cursor = conn.cursor(dictionary=True)
        
        # Query some valid scenes
        cursor.execute("SELECT scene_id, sensor_id, product_id, scene_time, bucket, cloud_path FROM scene_table LIMIT 5")
        scenes = cursor.fetchall()
        
        result = {
            "scenes": scenes
        }
        
        result_dir = "api_test_results"
        if not os.path.exists(result_dir):
            os.makedirs(result_dir)
            
        with open(os.path.join(result_dir, "db_discovery.json"), "w", encoding="utf-8") as f:
            json.dump(result, f, ensure_ascii=False, indent=2, default=str)
            
        print(f"Discovery results saved to {os.path.join(result_dir, 'db_discovery.json')}")
        
    except Exception as e:
        print(f"Database Error: {e}")
    finally:
        if 'conn' in locals() and conn.is_connected():
            conn.close()

if __name__ == "__main__":
    get_valid_data()
