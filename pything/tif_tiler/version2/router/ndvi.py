import numpy as np
import json
import math
from fastapi import APIRouter, Query, Response
from typing import Literal
from rio_tiler.profiles import img_profiles
from rio_tiler.io import COGReader
from rio_tiler.colormap import cmap
from rio_tiler.utils import render

# 注意：请确保 config 里的变量在你的项目中真实存在并能正常导入
from config import minio_config, TRANSPARENT_CONTENT 

# ==========================================
# 辅助函数定义
# ==========================================

def normalize(arr, min_val=-1.0, max_val=1.0):
    """
    将输入数组拉伸到 0-255 的 uint8 格式。
    默认 min_val=-1.0, max_val=1.0 是因为 NDVI 的理论范围即为 [-1, 1]。
    """
    arr = np.nan_to_num(arr)
    arr = np.clip((arr - min_val) / (max_val - min_val), 0, 1)
    return (arr * 255).astype("uint8")

def tile_bounds(x, y, z):
    """ Calculate the bounds of a tile in degrees """
    Z2 = math.pow(2, z)

    ul_lon_deg = x / Z2 * 360.0 - 180.0
    ul_lat_rad = math.atan(math.sinh(math.pi * (1 - 2 * y / Z2)))
    ul_lat_deg = math.degrees(ul_lat_rad)

    lr_lon_deg = (x + 1) / Z2 * 360.0 - 180.0
    lr_lat_rad = math.atan(math.sinh(math.pi * (1 - 2 * (y + 1) / Z2)))
    lr_lat_deg = math.degrees(lr_lat_rad)

    result = {
        "west": ul_lon_deg,
        "east": lr_lon_deg,
        "south": lr_lat_deg,
        "north": ul_lat_deg,
    }
    
    return result

# ==========================================
# 路由与接口定义
# ==========================================

router = APIRouter()

@router.get("/box/{z}/{x}/{y}.png")
def ndvi_box_tile(
    z: int, x: int, y: int,
    bbox: str = Query(..., description="Bounding box (WGS84): minx,miny,maxx,maxy"),
    url_red: str = Query(...), # 对应前端的 redPath (Red波段)
    url_nir: str = Query(...), # 对应前端的 nirPath (NIR波段)
    # 使用 alias 保持接口对外参数名为 min/max，但内部使用 min_val/max_val 避免覆盖内置函数
    min_val: float = Query(-1.0, alias="min", description="NDVI最小值"),
    max_val: float = Query(1.0, alias="max", description="NDVI最大值"),
    nodata: float = Query(0.0, description="No data value"),
    colormap_name: str = Query("rdylgn", description="色带名称，默认红黄绿植被色带"), 
    cloud_mask_url: str = Query(None, description="云掩膜URL，像素0=有云，1=无云"),
):
    try: 
        '''Get the box NDVI tile'''
        # Step 1: Parse the bbox
        try:
            bbox_minx, bbox_miny, bbox_maxx, bbox_maxy = map(float, bbox.split(","))
        except Exception:
            return Response(status_code=400, content=b"Invalid bbox format")
        
        # Step 2: Calculate the intersection of the tile and the bbox
        tile_wgs_bounds: dict = tile_bounds(x, y, z)

        intersection_minx = max(tile_wgs_bounds["west"], bbox_minx)
        intersection_miny = max(tile_wgs_bounds["south"], bbox_miny)
        intersection_maxx = min(tile_wgs_bounds["east"], bbox_maxx)
        intersection_maxy = min(tile_wgs_bounds["north"], bbox_maxy)
        
        if intersection_minx >= intersection_maxx or intersection_miny >= intersection_maxy:
            return Response(content=TRANSPARENT_CONTENT, media_type="image/png")
            
        # Step 3: Read the two bands (Red and NIR)
        with COGReader(url_red, options={"nodata": nodata}) as cog_red:
            if cog_red.tile_exists(x, y, z):
                res = cog_red.tile(x, y, z)
                tile_red, _ = res
                # 取出 mask 时顺手降维，保证为 2D (H, W)
                mask = res.mask.squeeze()
            else:
                return Response(content=TRANSPARENT_CONTENT, media_type="image/png")
                
        with COGReader(url_nir, options={"nodata": nodata}) as cog_nir:
            tile_nir, _ = cog_nir.tile(x, y, z)

        # Step 4: Generate the bbox mask (pixel level) and Combine masks
        H, W = tile_red.squeeze().shape
        xs = np.linspace(tile_wgs_bounds['west'], tile_wgs_bounds['east'], W)
        ys = np.linspace(tile_wgs_bounds['north'], tile_wgs_bounds['south'], H)
        lon, lat = np.meshgrid(xs, ys)
        
        bbox_mask = (lon >= bbox_minx) & (lon <= bbox_maxx) & \
                    (lat >= bbox_miny) & (lat <= bbox_maxy)

        final_mask = np.logical_and(mask == 255, bbox_mask)

        # Step 4.5: 处理云掩膜
        if cloud_mask_url:
            try:
                with COGReader(cloud_mask_url) as cog_cloud:
                    if cog_cloud.tile_exists(x, y, z):
                        cloud_tile, _ = cog_cloud.tile(x, y, z)
                        cloud_mask_2d = cloud_tile.squeeze()
                        cloud_free_mask = cloud_mask_2d == 1
                        final_mask = np.logical_and(final_mask, cloud_free_mask)
            except Exception as cloud_err:
                print(f"Cloud mask error: {cloud_err}")

        final_mask_uint8 = final_mask.astype("uint8") * 255

        # Step 5: NDVI Calculation -> (NIR - RED) / (NIR + RED)
        # 转为 float32 防止溢出或异常
        red_f = tile_red.squeeze().astype(np.float32)
        nir_f = tile_nir.squeeze().astype(np.float32)
        
        # 忽略除零警告，使用 np.where 安全计算
        with np.errstate(divide='ignore', invalid='ignore'):
            denominator = nir_f + red_f
            ndvi_raw = np.where(denominator == 0, 0, (nir_f - red_f) / denominator)
            # 处理运算过程中可能产生的 NaN
            ndvi_raw = np.nan_to_num(ndvi_raw, nan=0.0)

        # Step 6: 拉伸与映射
        # 基于 min_val 和 max_val 做线性拉伸
        ndvi_stretched = normalize(ndvi_raw, min_val, max_val)
        
        # 增加一维以符合 render 的 (bands, H, W) 形状要求
        ndvi_band = np.stack([ndvi_stretched])

        # 获取预定义的植被色带
        color_map = cmap.get(colormap_name)

        # Step 7: Render the PNG
        content = render(
            ndvi_band, 
            mask=final_mask_uint8.squeeze(), 
            img_format="png", 
            colormap=color_map, 
            **img_profiles.get("png", {})
        )

        return Response(content, media_type="image/png")
    
    except Exception as e:
        print(f"NDVI rendering error: {e}")
        return Response(content=TRANSPARENT_CONTENT, media_type="image/png")