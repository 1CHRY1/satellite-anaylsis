import io
import numpy as np
import rasterio
from rasterio.vrt import WarpedVRT
from rasterio.enums import Resampling
from rasterio.warp import calculate_default_transform
from PIL import Image
import psycopg2



def convert_to_uint8(data, original_dtype):
    if original_dtype == np.uint8:
        return data.astype(np.uint8)
    elif original_dtype == np.uint16:
        # return (data / 65535.0 * 255.0).astype(np.uint8)
        return (data / 20000.0 * 255.0).astype(np.uint8)

    else:
        return np.uint8(np.floor(data.clip(0, 255)))

def generate_and_store_webp_pyramid(scene_id: str, DB_CONFIG, BAND_CONFIG):
    DB_CONN_STR = f"dbname={DB_CONFIG["PG_RESOURCE_DB"]} user={DB_CONFIG["PG_USER"]} password={DB_CONFIG["PG_PWD"]} host={DB_CONFIG["PG_HOST"]} port={DB_CONFIG["PG_RESOURCE_PORT"]}"
    MINIO_BASE_URL = f"http://{DB_CONFIG["MINIO_IP"]}:{DB_CONFIG["MINIO_PORT"]}"
    
    conn = psycopg2.connect(DB_CONN_STR)
    cursor = conn.cursor()

    try:
        cursor.execute("""
            SELECT st.sensor_name 
            FROM ard_satellite.scene_table s
            JOIN ard_satellite.sensor_table st ON s.sensor_id = st.sensor_id
            WHERE s.scene_id = %s
            LIMIT 1
        """, (scene_id,))
        sensor_name_row = cursor.fetchone()
        if not sensor_name_row:
            print(f"[{scene_id}] 未找到对应的传感器信息，跳过。")
            return False, f"[{scene_id}] 未找到对应的传感器信息，跳过。"
        sensor_name = sensor_name_row[0]

        # 从BAND_CONFIG中获取该传感器对应的RGB波段号
        if sensor_name not in BAND_CONFIG:
            print(f"[{scene_id}] 传感器{sensor_name}无对应的波段配置，跳过。")
            return False, f"[{scene_id}] 传感器{sensor_name}无对应的波段配置，跳过。"
        band_config = BAND_CONFIG[sensor_name]
        red_band = band_config["Red"]
        green_band = band_config["Green"]
        blue_band = band_config["Blue"]

        sql = f"""
            SELECT s.scene_time, s.no_data,
                   MAX(CASE WHEN i.band = '{red_band}' THEN i.bucket || '/' || ltrim(i.tif_path, '/') END) as r_path,
                   MAX(CASE WHEN i.band = '{green_band}' THEN i.bucket || '/' || ltrim(i.tif_path, '/') END) as g_path,
                   MAX(CASE WHEN i.band = '{blue_band}' THEN i.bucket || '/' || ltrim(i.tif_path, '/') END) as b_path
            FROM ard_satellite.scene_table s
            JOIN ard_satellite.image_table i ON s.scene_id = i.scene_id
            WHERE s.scene_id = %s
            GROUP BY s.scene_id, s.scene_time, s.no_data
        """
        
        cursor.execute(sql, (scene_id,))
        
        row = cursor.fetchone()
        if not row or not row[2] or not row[3] or not row[4]:
            print(f"[{scene_id}] 缺少完整 RGB 波段（R:{red_band},G:{green_band},B:{blue_band}），跳过。")
            return False, f"[{scene_id}] 缺少完整 RGB 波段（R:{red_band},G:{green_band},B:{blue_band}），跳过。"
            
        scene_time, db_nodata_val, r_path, g_path, b_path = row
        
        # 使用 /vsicurl/ 虚拟文件系统直接请求 Public HTTP URL
        vsi_r = f"/vsicurl/{MINIO_BASE_URL}/{r_path}"
        vsi_g = f"/vsicurl/{MINIO_BASE_URL}/{g_path}"
        vsi_b = f"/vsicurl/{MINIO_BASE_URL}/{b_path}"

        # 直接 open，不需要 Env
        with rasterio.open(vsi_r) as src_r, rasterio.open(vsi_g) as src_g, rasterio.open(vsi_b) as src_b:
            
            actual_nodata = src_r.nodata
            nodata_val = actual_nodata if actual_nodata is not None else db_nodata_val
            
            orig_dtype = src_r.dtypes[0]
            np_orig_dtype = np.dtype(orig_dtype).type 

            dst_crs = 'EPSG:3857'
            transform, width, height = calculate_default_transform(
                src_r.crs, dst_crs, src_r.width, src_r.height, *src_r.bounds)
            
            with WarpedVRT(src_r, crs=dst_crs, transform=transform, width=width, height=height) as vrt_r, \
                 WarpedVRT(src_g, crs=dst_crs, transform=transform, width=width, height=height) as vrt_g, \
                 WarpedVRT(src_b, crs=dst_crs, transform=transform, width=width, height=height) as vrt_b:
                 
                 out_shape = (512, int(512 * (height/width))) if width > height else (int(512 * (width/height)), 512)
                 
                 arr_r = vrt_r.read(1, out_shape=out_shape, resampling=Resampling.bilinear)
                 arr_g = vrt_g.read(1, out_shape=out_shape, resampling=Resampling.bilinear)
                 arr_b = vrt_b.read(1, out_shape=out_shape, resampling=Resampling.bilinear)
                 
                 bounds_3857 = vrt_r.bounds
                 xmin, ymin, xmax, ymax = bounds_3857.left, bounds_3857.bottom, bounds_3857.right, bounds_3857.top
                 width_meters = xmax - xmin

        if nodata_val is not None:
            alpha = np.where((arr_r == nodata_val) | (arr_g == nodata_val) | (arr_b == nodata_val), 0, 255).astype(np.uint8)
        else:
            alpha = np.full(arr_r.shape, 255, dtype=np.uint8)

        arr_r_8bit = convert_to_uint8(arr_r, np_orig_dtype)
        arr_g_8bit = convert_to_uint8(arr_g, np_orig_dtype)
        arr_b_8bit = convert_to_uint8(arr_b, np_orig_dtype)

        arr_rgba = np.dstack((arr_r_8bit, arr_g_8bit, arr_b_8bit, alpha))
        base_img = Image.fromarray(arr_rgba, 'RGBA')

        cursor.execute("""
            INSERT INTO ard_satellite.vis_spatial_index 
            (scene_id, scene_time, width_meters, x_min, y_min, x_max, y_max, geom_3857)
            VALUES (%s, %s, %s, %s, %s, %s, %s, ST_MakeEnvelope(%s, %s, %s, %s, 3857))
            ON CONFLICT (scene_id) DO UPDATE SET 
            scene_time = EXCLUDED.scene_time, geom_3857 = EXCLUDED.geom_3857;
        """, (scene_id, scene_time, width_meters, xmin, ymin, xmax, ymax, xmin, ymin, xmax, ymax))

        lod_levels = [256, 128, 64, 32, 16, 8, 4, 2, 1]
        
        for lod in lod_levels:
            img_resized = base_img.copy()
            img_resized.thumbnail((lod, lod), Image.Resampling.LANCZOS)
            
            img_byte_arr = io.BytesIO()
            img_resized.save(img_byte_arr, format='WEBP', quality=80, method=6)
            webp_binary = img_byte_arr.getvalue()

            cursor.execute("""
                INSERT INTO ard_satellite.vis_webp_pyramid (scene_id, lod_size, webp_data)
                VALUES (%s, %s, %s)
                ON CONFLICT (scene_id, lod_size) DO UPDATE SET webp_data = EXCLUDED.webp_data;
            """, (scene_id, lod, psycopg2.Binary(webp_binary)))

        conn.commit()
        print(f"[{scene_id}] 处理完毕！")
        return True, ""

    except Exception as e:
        conn.rollback()
        print(f"Error processing {scene_id}: {str(e)}")
        return False, f"Error processing {scene_id}: {str(e)}"
    finally:
        cursor.close()
        conn.close()
