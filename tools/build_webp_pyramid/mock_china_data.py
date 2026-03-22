import psycopg2
from psycopg2.extras import execute_batch
import random
from datetime import datetime, timedelta
import math

DB_CONN_STR = "dbname=ard_satellite user=postgres password=123456 host=223.2.34.8 port=31543"

def generate_mock_china_data(template_scene_id: str):
    conn = psycopg2.connect(DB_CONN_STR)
    cursor = conn.cursor()

    try:
        # 1. 获取“印章”的基础空间信息
        print(f"正在提取模板影像 [{template_scene_id}] 的空间信息...")
        cursor.execute("""
            SELECT width_meters, (x_max - x_min), (y_max - y_min) 
            FROM ard_satellite.vis_spatial_index 
            WHERE scene_id = %s
        """, (template_scene_id,))
        row = cursor.fetchone()
        if not row:
            print(f"错误: 找不到模板影像 {template_scene_id}，请确认它是否已成功入库！")
            return
            
        width_meters, dx, dy = row
        print(f"模板影像物理跨度: {width_meters:.2f} 米, X轴跨度: {dx:.2f}, Y轴跨度: {dy:.2f}")

        # 2. 提取“印章”的所有层级 WebP 数据（缓存在内存里）
        print(f"正在提取模板影像的 WebP 金字塔数据...")
        cursor.execute("""
            SELECT lod_size, webp_data 
            FROM ard_satellite.vis_webp_pyramid 
            WHERE scene_id = %s
        """, (template_scene_id,))
        webp_templates = cursor.fetchall() # 列表: [(256, <memory>), (128, <memory>), ...]
        
        if not webp_templates:
            print("错误: 找不到模板的 WebP 数据！")
            return

        # 3. 定义中国范围的 EPSG:3857 粗略包围盒
        # 经度约 73° 到 135°，纬度约 18° 到 54°
        CHINA_X_MIN = 8126322.0
        CHINA_X_MAX = 15028131.0
        CHINA_Y_MIN = 2031320.0
        CHINA_Y_MAX = 7173004.0

        # 计算行列数 (稍微给 5% 的重叠度，模拟真实卫星轨道的重叠)
        step_x = dx * 0.95
        step_y = dy * 0.95
        
        cols = int((CHINA_X_MAX - CHINA_X_MIN) / step_x)
        rows = int((CHINA_Y_MAX - CHINA_Y_MIN) / step_y)
        
        total_mock_scenes = cols * rows
        print(f"计算完毕！预计将生成 {cols} 列 x {rows} 行，共计 {total_mock_scenes} 景假数据覆盖全国。")
        
        # 准备批量插入的容器
        spatial_insert_data = []
        webp_insert_data = []
        
        base_time = datetime(2023, 1, 1)

        print("正在生成网格数据矩阵...")
        scene_count = 0
        for i in range(cols):
            for j in range(rows):
                scene_count += 1
                # 生成假 ID
                fake_scene_id = f"FAKE_CN_{i:04d}_{j:04d}"
                
                # 给一个随机的拍摄时间，用于测试 Go 引擎的图层压盖排序
                fake_time = base_time + timedelta(days=random.randint(0, 365), hours=random.randint(0, 23))
                
                # 计算平移后的新坐标边界
                cur_xmin = CHINA_X_MIN + i * step_x
                cur_xmax = cur_xmin + dx
                cur_ymin = CHINA_Y_MIN + j * step_y
                cur_ymax = cur_ymin + dy
                
                spatial_insert_data.append((
                    fake_scene_id, fake_time, width_meters, 
                    cur_xmin, cur_ymin, cur_xmax, cur_ymax,
                    cur_xmin, cur_ymin, cur_xmax, cur_ymax # 后4个给 ST_MakeEnvelope 用
                ))
                
                # 把内存里的 WebP 模板直接挂载给这个新 ID
                for lod_size, webp_binary in webp_templates:
                    webp_insert_data.append((fake_scene_id, lod_size, webp_binary))

        # 4. 执行极速批量插入 (Batch Insert)
        print("开始向数据库灌入空间索引数据...")
        sql_spatial = """
            INSERT INTO ard_satellite.vis_spatial_index 
            (scene_id, scene_time, width_meters, x_min, y_min, x_max, y_max, geom_3857)
            VALUES (%s, %s, %s, %s, %s, %s, %s, ST_MakeEnvelope(%s, %s, %s, %s, 3857))
            ON CONFLICT (scene_id) DO NOTHING;
        """
        # page_size=1000 控制每次发往 PG 的数据量，防止内存炸裂
        execute_batch(cursor, sql_spatial, spatial_insert_data, page_size=1000)

        print("开始向数据库灌入 WebP 金字塔载荷 (这步数据量大，可能需要几分钟)...")
        sql_webp = """
            INSERT INTO ard_satellite.vis_webp_pyramid (scene_id, lod_size, webp_data)
            VALUES (%s, %s, %s)
            ON CONFLICT (scene_id, lod_size) DO NOTHING;
        """
        execute_batch(cursor, sql_webp, webp_insert_data, page_size=1000)

        conn.commit()
        print(f"🎉 成功铺满全国！共插入 {total_mock_scenes} 景空间记录，{len(webp_insert_data)} 条 WebP 切片记录。")

    except Exception as e:
        conn.rollback()
        print(f"生成假数据时发生错误: {str(e)}")
    finally:
        cursor.close()
        conn.close()

# 启动铺砖！
generate_mock_china_data('SC21805mdgs')