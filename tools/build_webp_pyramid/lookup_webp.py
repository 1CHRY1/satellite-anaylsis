import psycopg2
import io
from PIL import Image

# 保持你刚才成功的数据库连接配置
DB_CONN_STR = "dbname=ard_satellite user=postgres password=123456 host=223.2.34.8 port=31543"

def fetch_and_view_pyramid(scene_id: str):
    conn = psycopg2.connect(DB_CONN_STR)
    cursor = conn.cursor()

    try:
        # 1. 查看空间属性
        cursor.execute("""
            SELECT width_meters, x_min, y_min, x_max, y_max 
            FROM ard_satellite.vis_spatial_index 
            WHERE scene_id = %s
        """, (scene_id,))
        spatial_info = cursor.fetchone()
        if spatial_info:
            print(f"[{scene_id}] 空间信息:")
            print(f" - 物理宽度: {spatial_info[0]:.2f} 米")
            print(f" - 3857 BBox: [{spatial_info[1]:.2f}, {spatial_info[2]:.2f}, {spatial_info[3]:.2f}, {spatial_info[4]:.2f}]")
        
        print("-" * 30)

        # 2. 提取并保存 WebP 图片
        cursor.execute("""
            SELECT lod_size, webp_data 
            FROM ard_satellite.vis_webp_pyramid 
            WHERE scene_id = %s 
            ORDER BY lod_size DESC
        """, (scene_id,))
        
        rows = cursor.fetchall()
        if not rows:
            print("库中没有找到该景影像的 WebP 金字塔。")
            return

        print(f"开始提取 [{scene_id}] 的金字塔图片...")
        for lod_size, webp_data in rows:
            # 将 bytea 数据转换为内存流
            img_stream = io.BytesIO(webp_data)
            # 使用 PIL 打开
            img = Image.open(img_stream)
            
            # 生成本地文件名，存为 PNG 方便大多数自带看图软件查看
            filename = f"verify_{scene_id}_LOD_{lod_size}.png"
            img.save(filename)
            
            print(f" -> 成功导出: {filename} (尺寸: {img.size[0]}x{img.size[1]})")

    except Exception as e:
        print(f"查询出错: {str(e)}")
    finally:
        cursor.close()
        conn.close()

# 填入你刚才入库的 scene_id
fetch_and_view_pyramid('SC21805mdgs')