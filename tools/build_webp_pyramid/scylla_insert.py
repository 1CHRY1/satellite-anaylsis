import io
import json
import logging
import numpy as np
import rasterio
from rasterio.vrt import WarpedVRT
from rasterio.enums import Resampling
from rasterio.env import Env
from PIL import Image
import psycopg2
from cassandra.cluster import Cluster
from urllib.parse import quote
import concurrent.futures
import multiprocessing
import os
import time
from functools import wraps

# ================= 配置区域 =================
PG_CONN_STR = "dbname=ard_satellite user=postgres password=123456 host=223.2.34.8 port=31543"
SCYLLA_HOSTS = ['127.0.0.1'] 
MINIO_BASE_URL = "http://223.2.34.8:30900"
BAND_CONFIG_PATH = "band_config.json"
TARGET_SENSOR_NAME = "Landsat8-9_OLI"

logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(processName)s - %(levelname)s - %(message)s')

with open(BAND_CONFIG_PATH, 'r', encoding='utf-8') as f:
    BAND_CONFIG = json.load(f)

# ==== 进程级全局变量 ====
worker_pg_conn = None
worker_scylla_session = None
worker_insert_stmt = None

# ================= 重试装饰器 =================
def retry(max_retries=3, delay=2, backoff=2, exceptions=(Exception,)):
    """
    通用指数退避重试装饰器
    :param max_retries: 最大重试次数
    :param delay: 初始延迟秒数
    :param backoff: 延迟时间的退避倍数 (例如2代表下次等待时间翻倍)
    """
    def decorator(func):
        @wraps(func)
        def wrapper(*args, **kwargs):
            _delay = delay
            for attempt in range(max_retries + 1):
                try:
                    return func(*args, **kwargs)
                except exceptions as e:
                    if attempt == max_retries:
                        logging.error(f"[{func.__name__}] 重试 {max_retries} 次后最终失败: {e}")
                        raise
                    logging.warning(f"[{func.__name__}] 发生错误: {e}。等待 {_delay} 秒后进行第 {attempt + 1} 次重试...")
                    time.sleep(_delay)
                    _delay *= backoff
        return wrapper
    return decorator


def init_worker():
    """每个进程启动时初始化各自的数据库连接"""
    global worker_pg_conn, worker_scylla_session, worker_insert_stmt
    
    worker_pg_conn = psycopg2.connect(PG_CONN_STR)
    
    cluster = Cluster(SCYLLA_HOSTS)
    worker_scylla_session = cluster.connect('ard_satellite')
    
    insert_cql = """
        INSERT INTO vis_scene_pyramid 
        (scene_id, lod_size, width_meters, x_min, y_min, x_max, y_max, is_raw, raw_color, webp_data)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
    """
    worker_insert_stmt = worker_scylla_session.prepare(insert_cql)

def convert_to_uint8(data, original_dtype):
    if original_dtype == np.uint8 or original_dtype == 'uint8':
        return data.astype(np.uint8)
    elif original_dtype == np.uint16 or original_dtype == 'uint16':
        return (data / 20000.0 * 255.0).astype(np.uint8)
    else:
        return np.uint8(np.floor(data.clip(0, 255)))

def get_raw_color(pil_img):
    arr = np.array(pil_img) 
    pixels = arr.reshape(-1, 4)
    valid_pixels = pixels[pixels[:, 3] > 0]
    if len(valid_pixels) == 0:
        return "0,0,0,0" 
    avg_color = valid_pixels.mean(axis=0).astype(int)
    return f"{avg_color[0]},{avg_color[1]},{avg_color[2]},{avg_color[3]}"


# ================= 数据库操作封装 (带重试) =================
@retry(max_retries=3, delay=1, backoff=2)
def fetch_image_records(scene_id, r_band_id, g_band_id, b_band_id):
    """带重试的 PG 数据库查询"""
    with worker_pg_conn.cursor() as pg_cursor:
        pg_cursor.execute("""
            SELECT band, bucket, tif_path
            FROM ard_satellite.image_table
            WHERE scene_id = %s AND band IN (%s, %s, %s)
        """, (scene_id, r_band_id, g_band_id, b_band_id))
        return pg_cursor.fetchall()

@retry(max_retries=3, delay=1, backoff=2)
def sync_insert_to_scylla_with_retry(params):
    """用于异步插入失败时的同步兜底重试"""
    worker_scylla_session.execute(worker_insert_stmt, params)


def process_scene(scene_data):
    """独立的核心处理逻辑"""
    scene_id, db_nodata, sensor_name = scene_data
    
    try:
        logging.info(f"开始处理 Scene: {scene_id} (Sensor: {sensor_name})")

        config_sensor_key = sensor_name
        if config_sensor_key not in BAND_CONFIG:
            for key in BAND_CONFIG.keys():
                if key.startswith(sensor_name[:8]): 
                    config_sensor_key = key
                    break
        
        if config_sensor_key not in BAND_CONFIG:
            logging.warning(f"未能在 band_config.json 中找到 {sensor_name} 的配置，跳过。")
            return

        bands_req = BAND_CONFIG[config_sensor_key]
        r_band_id, g_band_id, b_band_id = bands_req["Red"], bands_req["Green"], bands_req["Blue"]

        # 1. 获取 PG 记录（使用带重试的函数）
        image_records = fetch_image_records(scene_id, r_band_id, g_band_id, b_band_id)

        if len(image_records) < 3:
            logging.warning(f"Scene {scene_id} RGB 波段文件不全，跳过。")
            return

        band_urls = {}
        for band, bucket, tif_path in image_records:
            safe_bucket = quote(bucket)
            safe_tif_path = quote(tif_path, safe='/')
            band_urls[band] = f"/vsicurl/{MINIO_BASE_URL}/{safe_bucket}/{safe_tif_path}"

        rgb_arrays = []
        alpha_mask = None
        width_meters, x_min, y_min, x_max, y_max = 0, 0, 0, 0, 0

        # 2. 开启 GDAL VSI 性能优化及【原生 HTTP 重试】环境变量
        gdal_env = Env(
            GDAL_DISABLE_READDIR_ON_OPEN='EMPTY_DIR', 
            CPL_VSIL_CURL_ALLOWED_EXTENSIONS='.tif', 
            VSI_CACHE=True,
            GDAL_HTTP_MAX_RETRY='4',         # 遇到 500/502/503 等错误时，GDAL 在底层最多重试 4 次
            GDAL_HTTP_RETRY_DELAY='2'        # 每次重试的初始间隔（秒），GDAL 也会自动使用退避策略
        )
        
        with gdal_env:
            for band_idx in [r_band_id, g_band_id, b_band_id]:
                url = band_urls[band_idx]
                with rasterio.open(url) as src:
                    nodata_val = src.nodata if src.nodata is not None else float(db_nodata) if db_nodata else 0.0
                    
                    with WarpedVRT(src, crs='EPSG:3857', resampling=Resampling.bilinear, nodata=nodata_val) as vrt:
                        if band_idx == r_band_id:
                            bounds = vrt.bounds
                            x_min, y_min, x_max, y_max = bounds.left, bounds.bottom, bounds.right, bounds.top
                            width_meters = x_max - x_min
                            v_w, v_h = vrt.width, vrt.height
                            if v_w > v_h:
                                out_shape = (int(512 * (v_h / v_w)), 512)
                            else:
                                out_shape = (512, int(512 * (v_w / v_h)))
                        
                        arr = vrt.read(1, out_shape=out_shape, resampling=Resampling.bilinear)
                        
                        if alpha_mask is None:
                            alpha_mask = (arr != nodata_val)
                        else:
                            alpha_mask = alpha_mask & (arr != nodata_val)
                            
                        arr_8bit = convert_to_uint8(arr, src.dtypes[0])
                        rgb_arrays.append(arr_8bit)

        arr_rgba = np.dstack((
            rgb_arrays[0], 
            rgb_arrays[1], 
            rgb_arrays[2], 
            np.where(alpha_mask, 255, 0).astype(np.uint8)
        ))
        base_img = Image.fromarray(arr_rgba, 'RGBA')

        lod_levels = [256, 128, 64, 32, 16, 8, 4, 2, 1]
        
        # 记录 future 和对应的参数，方便失败时兜底
        scylla_tasks = []

        for lod in lod_levels:
            img_resized = base_img.copy()
            if lod < 256:
                img_resized.thumbnail((lod, lod), Image.Resampling.LANCZOS)
            
            is_raw = False
            raw_color = None
            webp_binary = None

            if lod < 4:
                is_raw = True
                raw_color = get_raw_color(img_resized)
            else:
                img_byte_arr = io.BytesIO()
                img_resized.save(img_byte_arr, format='WEBP', quality=80, method=6)
                webp_binary = img_byte_arr.getvalue()

            params = (
                scene_id, lod, 
                width_meters, x_min, y_min, x_max, y_max, 
                is_raw, raw_color, webp_binary
            )
            future = worker_scylla_session.execute_async(worker_insert_stmt, params)
            scylla_tasks.append((future, params))

        # 3. 检查异步执行结果，若失败则触发兜底的【同步+重试】机制
        for future, params in scylla_tasks:
            try:
                future.result() 
            except Exception as e:
                lod = params[1]
                logging.warning(f"Scene {scene_id} LOD-{lod} 异步写入失败: {e}。转入同步重试机制...")
                sync_insert_to_scylla_with_retry(params)

        logging.info(f"Scene {scene_id} 处理完毕并成功存入 ScyllaDB。")

    except Exception as e:
        # 这里捕获的是即使经过所有重试后依然失败的严重错误
        logging.error(f"❌ 彻底放弃处理 Scene {scene_id}，最终错误: {e}")


def main():
    pg_conn = psycopg2.connect(PG_CONN_STR)
    pg_cursor = pg_conn.cursor()

    pg_cursor.execute("""
        SELECT s.scene_id, s.no_data, st.sensor_name
        FROM ard_satellite.scene_table s
        JOIN ard_satellite.sensor_table st ON s.sensor_id = st.sensor_id
        WHERE st.sensor_name = %s
    """, (TARGET_SENSOR_NAME,))
    scenes = pg_cursor.fetchall()
    
    pg_cursor.close()
    pg_conn.close()

    total_scenes = len(scenes)
    logging.info(f"共获取到 {total_scenes} 个需要处理的 Scene。准备起飞...")

    max_workers = max(1, multiprocessing.cpu_count() - 2)
    logging.info(f"将使用 {max_workers} 个 Worker 进程进行极速狂飙！")

    with concurrent.futures.ProcessPoolExecutor(max_workers=max_workers, initializer=init_worker) as executor:
        list(executor.map(process_scene, scenes))

    logging.info("🎉 所有并发任务已全部执行完毕！")

if __name__ == "__main__":
    multiprocessing.freeze_support()
    main()