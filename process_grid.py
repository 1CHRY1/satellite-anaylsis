# -*- coding: utf-8 -*-
"""
process_grid.py — 云原生单Grid无云合成函数（v3）

v3核心修正：
  将影像COG和云掩膜COG作为成对输入，云掩膜真正参与有效性判断。
  v2仅靠nodata判断有效性，等于完全忽略了云——这是致命缺陷。
  一个被云覆盖的像素DN值通常是高亮的白色（如uint16的8000-60000），
  完全不是nodata，v2会把它当作有效像素写入画布。

输入数据模型：
  scenes 参数改为 list[tuple[str, str]]，每个元素是 (影像COG路径, 云掩膜COG路径)。
  这与MinIO中的存储结构一致：每景影像对应一个云掩膜文件。

掩膜约定：
  云掩膜COG：单波段，1=有效(无云), 0=无效(云/阴影/水体等)。
  这与process_mosaics_library中的掩膜约定一致。

## 设计决策：贪心最优占位（Greedy Best-First Fill）
  - 预排序：按(纯净度→分辨率→时效性→传感器)四级排序
  - 逐景占位：高优先级影像的有效像素先写入画布，后续只填空洞
  - 提前终止：画布100%填满即停
  - 传感器优先：指定preferred_sensor时两轮贪心（优选先填→其余补洞）
"""

import re
import numpy as np
import rasterio
import rasterio.windows
from rasterio.windows import from_bounds
from rasterio.transform import from_bounds as transform_from_bounds
from pathlib import Path
from dataclasses import dataclass
from typing import Optional
from concurrent.futures import ThreadPoolExecutor, as_completed
from scipy.ndimage import label, sum_labels, distance_transform_edt


# =============================================================================
# 1. 数据结构
# =============================================================================

@dataclass
class SceneMeta:
    """一景影像+云掩膜的成对元数据（从COG文件头提取，不读像素）"""
    image_path: str        # 影像COG路径
    mask_path: str         # 云掩膜COG路径
    bounds: tuple          # (left, bottom, right, top)
    crs: object
    res_x: float
    res_y: float
    band_count: int
    dtype: str
    nodata: Optional[float]
    # 以下字段实际生产中应从STAC Item元数据获取
    cloud_cover: float = 100.0
    acquisition_date: str = ""
    sensor: str = ""


# =============================================================================
# 2. 元数据快速采集（并行读取文件头 + 动态计算云量）
# =============================================================================

def _collect_one_scene_meta(pair: tuple[str, str]) -> SceneMeta | None:
    """
    采集单景的元数据。供线程池并发调用。

    1) 读影像COG文件头 → bounds/crs/res/dtype
    2) 读云掩膜COG的最低分辨率overview → 快速计算整景有效覆盖率（cloud_cover）

    cloud_cover计算原理：
      COG文件内置overview金字塔（如 2/4/8/16/32 倍降采样）。
      读取最低层overview（如32倍降采样），一景30km影像在overview中
      仅约 500×500 像素（≈1MB），读取开销极小。
      在overview上统计 (掩膜==1 的像素数) / 总像素数 即为有效覆盖率。
      cloud_cover = 100 - 有效覆盖率（%）。
    """
    image_path, mask_path = pair
    try:
        # ── 读影像文件头 ──
        with rasterio.open(image_path) as src:
            meta = SceneMeta(
                image_path=image_path,
                mask_path=mask_path,
                bounds=tuple(src.bounds),
                crs=src.crs,
                res_x=abs(src.res[0]),
                res_y=abs(src.res[1]),
                band_count=src.count,
                dtype=str(src.dtypes[0]),
                nodata=src.nodata,
            )

        fname = Path(image_path).stem.upper()
        meta.sensor = _extract_sensor(fname)
        meta.acquisition_date = _extract_date(fname)

        # ── 读云掩膜overview → 快速计算云量 ──
        meta.cloud_cover = _estimate_cloud_cover_from_mask(mask_path)

        return meta
    except Exception as e:
        print(f"[WARN] 元数据采集失败 {Path(image_path).name}: {e}")
        return None


def _estimate_cloud_cover_from_mask(mask_path: str) -> float:
    """
    从云掩膜COG快速估算整景云量百分比。

    策略：读取COG内置的最低分辨率overview（降采样倍数最高的那一层）。
    - 掩膜约定：1=有效无云, 0=云/无效
    - 用最近邻重采样读取overview → 统计有效像素占比
    - cloud_cover = 100 - valid_percent

    开销：一个overview通常只有几百×几百像素，I/O极小。
    如果COG没有overview，回退到用out_shape缩略读取。
    """
    try:
        with rasterio.open(mask_path) as msk:
            overviews = msk.overviews(1)  # 第1波段的overview列表

            if overviews:
                # 取最大降采样因子的overview（最小的缩略图）
                max_factor = max(overviews)
                ovr_h = max(1, msk.height // max_factor)
                ovr_w = max(1, msk.width // max_factor)
            else:
                # 没有overview，用固定缩略尺寸（最长边512px）
                scale = 512.0 / max(msk.height, msk.width)
                ovr_h = max(1, int(msk.height * scale))
                ovr_w = max(1, int(msk.width * scale))

            # 读取缩略图（最近邻，保持掩膜二值性）
            thumbnail = msk.read(
                1,
                out_shape=(ovr_h, ovr_w),
                resampling=rasterio.enums.Resampling.nearest,
            )

            total_pixels = thumbnail.size
            valid_pixels = np.count_nonzero(thumbnail == 1)

            if total_pixels == 0:
                return 100.0

            valid_percent = (valid_pixels / total_pixels) * 100.0
            cloud_cover = 100.0 - valid_percent
            return round(cloud_cover, 2)

    except Exception as e:
        print(f"[WARN] 云量估算失败 {Path(mask_path).name}: {e}")
        return 100.0  # 失败时返回最差值，排到最后


def collect_scene_metadata(
    scene_pairs: list[tuple[str, str]],
    max_workers: int = 8,
) -> list[SceneMeta]:
    """
    并行采集所有影像的元数据。

    每景需要：
      1) 读影像COG文件头（bounds/crs/res/dtype）
      2) 读云掩膜COG的overview缩略图，计算整景云量

    使用ThreadPoolExecutor并行化，因为瓶颈是I/O（文件头读取+overview读取），
    不是CPU。线程池默认8个worker，对于本地COG足够；
    如果切换到远程S3/MinIO COG，可适当增大。
    """
    metas = []
    with ThreadPoolExecutor(max_workers=max_workers) as executor:
        futures = {
            executor.submit(_collect_one_scene_meta, pair): pair
            for pair in scene_pairs
        }
        for future in as_completed(futures):
            result = future.result()
            if result is not None:
                metas.append(result)
    return metas


def _extract_sensor(fname: str) -> str:
    """从文件名提取传感器标识（前缀匹配）。"""
    match = re.search(r'(GF[0-9][A-Z]?|ZY[0-9]+|HJ[0-9]+|CB04)', fname)
    return match.group(1) if match else "UNKNOWN"


def _extract_date(fname: str) -> str:
    """从文件名提取8位日期。"""
    match = re.search(r'(\d{8})', fname)
    return match.group(1) if match else "19700101"


# =============================================================================
# 3. 空间过滤
# =============================================================================

def filter_scenes_by_grid(
    metas: list[SceneMeta],
    grid_bbox: tuple,
) -> list[SceneMeta]:
    """用bbox矩形相交判断快速过滤（零I/O）。"""
    gminx, gminy, gmaxx, gmaxy = grid_bbox
    filtered = []
    for m in metas:
        sminx, sminy, smaxx, smaxy = m.bounds
        if not (smaxx <= gminx or sminx >= gmaxx or smaxy <= gminy or sminy >= gmaxy):
            filtered.append(m)
    return filtered


# =============================================================================
# 4. 排序引擎
# =============================================================================

def sort_scenes_by_priority(metas: list[SceneMeta]) -> list[SceneMeta]:
    """
    四级排序键：纯净度→分辨率→时效性→传感器ID。
    """
    def sort_key(m: SceneMeta):
        try:
            date_val = int(m.acquisition_date)
        except (ValueError, TypeError):
            date_val = 0
        return (m.cloud_cover, m.res_x, -date_val, m.sensor)
    return sorted(metas, key=sort_key)


# =============================================================================
# 5. 传感器分组
# =============================================================================

def split_by_preferred_sensor(
    sorted_metas: list[SceneMeta],
    preferred_sensor: Optional[str],
) -> tuple[list[SceneMeta], list[SceneMeta]]:
    """
    按传感器优先筛选分为两组（前缀匹配）。
    preferred_sensor=None 时全部归入preferred组。
    """
    if not preferred_sensor:
        return sorted_metas, []
    prefix = preferred_sensor.upper()
    preferred = [m for m in sorted_metas if m.sensor.upper().startswith(prefix)]
    fallback = [m for m in sorted_metas if not m.sensor.upper().startswith(prefix)]
    return preferred, fallback


# =============================================================================
# 6. 单景COG局部读取（影像+云掩膜成对读取）
# =============================================================================

def read_scene_for_grid(
    scene_meta: SceneMeta,
    grid_bbox: tuple,
    target_height: int,
    target_width: int,
    target_bands: int = 3,
) -> tuple[np.ndarray | None, np.ndarray | None]:
    """
    从一对COG（影像+云掩膜）中，仅读取grid_bbox覆盖区域的像素。

    关键设计：
    - 先读云掩膜，判断该景在此grid内是否有有效数据
    - 如果掩膜全为0（全云/全在影像外），直接跳过，不读影像像素
    - 这避免了为一景"完全被云覆盖的grid区域"浪费影像I/O

    Returns:
        (image_data, cloud_mask) 或 (None, None)
        - image_data: shape=(bands, H, W)
        - cloud_mask: shape=(H, W), 1=有效无云, 0=云/影像外/无效
    """
    try:
        # ── 第一步：先读云掩膜（轻量，单波段） ──
        # 云掩膜精确表达了"哪些像素是有效无云数据"，
        # 包括：影像外区域=0, 云区=0, 阴影=0, 有效无云=1
        # 因此掩膜=1的区域就是全部可用数据，无需额外的nodata判断
        with rasterio.open(scene_meta.mask_path) as msk_src:
            mask_window = from_bounds(*grid_bbox, transform=msk_src.transform)

            # 快速检查空间相交
            msk_extent = rasterio.windows.Window(0, 0, msk_src.width, msk_src.height)
            try:
                clipped = rasterio.windows.intersection(mask_window, msk_extent)
            except rasterio.errors.WindowError:
                return None, None
            if clipped.width <= 0 or clipped.height <= 0:
                return None, None

            cloud_mask = msk_src.read(
                1,
                window=mask_window,
                out_shape=(target_height, target_width),
                boundless=True,
                fill_value=0,     # 越界=无效
                resampling=rasterio.enums.Resampling.nearest,  # 掩膜必须最近邻！
            )

        # 如果掩膜在此grid内全为0，这景影像对此grid完全无贡献
        # 直接跳过，省去读取影像多波段数据的I/O开销
        if not np.any(cloud_mask == 1):
            return None, None

        # ── 第二步：读取影像（仅在掩膜确认有有效数据时） ──
        with rasterio.open(scene_meta.image_path) as img_src:
            window = from_bounds(*grid_bbox, transform=img_src.transform)
            read_count = min(img_src.count, target_bands)
            bands_to_read = list(range(1, read_count + 1))

            img_data = img_src.read(
                indexes=bands_to_read,
                window=window,
                out_shape=(read_count, target_height, target_width),
                boundless=True,
                fill_value=0,
                resampling=rasterio.enums.Resampling.bilinear,
            )

            if read_count < target_bands:
                img_data = np.concatenate(
                    [img_data] * target_bands, axis=0
                )[:target_bands]

        return img_data, cloud_mask

    except Exception as e:
        print(f"[WARN] 读取 {scene_meta.image_path} 或其掩膜失败: {e}")
        return None, None


# =============================================================================
# 7. 掩膜处理流水线（四层防护）
# =============================================================================

def build_valid_mask(
    cloud_mask: np.ndarray,
    cloud_erosion_pixels: int = 3,
    edge_erosion_pixels: int = 5,
    small_cloud_area_threshold: int = 100,
) -> np.ndarray:
    """
    仅基于云掩膜构建最终的布尔有效掩膜。

    设计原则：
      云掩膜与影像严格对应，且精确表达了像素级的有效性。
      掩膜=1 的区域 = 有影像数据 + 无云 + 无阴影 + 在影像幅面内。
      掩膜=0 的区域 = 云 / 阴影 / 影像外 / nodata。
      因此不需要额外的nodata判断，一切以掩膜为准。

    三层处理：
    Layer 1: 小无效区清理 — 小面积的无效孤岛（掩膜噪声/小云斑）填为有效
    Layer 2: 云边腐蚀 — 缩小有效区边界，去除云检测遗漏的半透明过渡带
    Layer 3: 影像边缘腐蚀 — 缩小有效区边界，去除传感器成像边缘畸变带

    Layer 2 和 Layer 3 虽然都是"向内腐蚀有效区"，但针对的边界不同：
    - Layer 2 针对的是"有效区内部的云洞边界"（云检测不准导致的过渡带）
    - Layer 3 针对的是"有效区的外边界"（影像物理幅面的成像边缘）
    Layer 2 先执行，缩小了有效区后，Layer 3 再在原始掩膜边界上做距离变换，
    两者不会互相干扰。

    Args:
        cloud_mask: shape=(H, W), 1=有效, 0=无效
        cloud_erosion_pixels: 云边腐蚀像素数
        edge_erosion_pixels: 影像边缘腐蚀像素数
        small_cloud_area_threshold: 小无效区清理面积阈值

    Returns:
        bool ndarray, shape=(H, W), True=最终可用像素
    """
    # 起点：掩膜=1 即为有效
    valid_mask = (cloud_mask == 1)

    if not np.any(valid_mask):
        return valid_mask

    # 保存原始有效区域，供Layer 3使用
    raw_valid = valid_mask.copy()

    # ── Layer 1: 小无效区清理 ──
    # 掩膜中可能存在小面积的无效孤岛（云检测噪声、零星小云斑）
    # 连通组件分析：面积小于阈值的无效区被填为有效
    if small_cloud_area_threshold > 0:
        invalid_region = ~valid_mask
        labeled, num_features = label(invalid_region)
        if num_features > 0:
            areas = sum_labels(
                invalid_region, labeled, range(num_features + 1)
            )
            # label 0 是背景（有效区域），必须排除
            small_labels = np.where(
                (areas < small_cloud_area_threshold)
                & (np.arange(len(areas)) > 0)
            )[0]
            if len(small_labels) > 0:
                to_fill = np.isin(labeled, small_labels)
                valid_mask = valid_mask.copy()
                valid_mask[to_fill] = True

    # ── Layer 2: 云边腐蚀 ──
    # 在当前valid_mask上做距离变换：每个有效像素到最近无效像素的距离
    # 距离 <= N 的有效像素被剔除 → 缩小无云区边界，去除半透明过渡带
    if cloud_erosion_pixels > 0 and np.any(valid_mask):
        dist = distance_transform_edt(valid_mask)
        valid_mask = dist > cloud_erosion_pixels

    # ── Layer 3: 影像边缘腐蚀 ──
    # 在原始有效区(raw_valid)上做距离变换：每个有效像素到影像物理边缘的距离
    # 距离 <= N 的像素处于传感器成像边缘，存在MTF衰减/辐射退化/几何畸变
    #
    # 为什么用raw_valid而非Layer 2处理后的valid_mask？
    #   因为我们关心的是"影像的物理幅面边界"——掩膜中有效区(=1)与
    #   影像外区域(=0)的交界线。这个边界在Layer 1/2处理后不会改变
    #   （Layer 1/2只影响有效区内部的云洞边界，不影响外轮廓）。
    #   但为了语义清晰，显式使用原始掩膜做距离变换更为严谨。
    if edge_erosion_pixels > 0 and np.any(valid_mask):
        dist_from_edge = distance_transform_edt(raw_valid)
        edge_zone = dist_from_edge <= edge_erosion_pixels
        valid_mask = valid_mask & (~edge_zone)

    return valid_mask


# =============================================================================
# 8. 贪心占位循环
# =============================================================================

def _greedy_fill(
    canvas: np.ndarray,
    is_filled: np.ndarray,
    scene_list: list[SceneMeta],
    grid_bbox: tuple,
    target_height: int,
    target_width: int,
    target_bands: int,
    cloud_erosion_pixels: int,
    edge_erosion_pixels: int,
    small_cloud_threshold: int,
    round_label: str,
) -> int:
    """对一组已排序的影像执行贪心占位填充。返回使用的影像数。"""
    scenes_used = 0

    for i, meta in enumerate(scene_list):
        if np.all(is_filled):
            print(f"[INFO] [{round_label}] 画布已100%填满，提前终止。")
            break

        fill_pct = np.count_nonzero(is_filled) / is_filled.size
        print(f"[INFO] [{round_label}] 第{i+1}/{len(scene_list)}景: "
              f"{Path(meta.image_path).name} | {meta.sensor} | "
              f"云量={meta.cloud_cover:.0f}% | 填充率={fill_pct:.1%}")

        # 成对读取：先读掩膜判断有效性，有效才读影像
        img_data, cloud_mask = read_scene_for_grid(
            meta, grid_bbox, target_height, target_width, target_bands,
        )

        if img_data is None:
            print(f"[INFO]   ↳ 跳过（不覆盖此grid或全为云）")
            continue

        # 三层掩膜处理（纯基于云掩膜）
        valid_mask = build_valid_mask(
            cloud_mask=cloud_mask,
            cloud_erosion_pixels=cloud_erosion_pixels,
            edge_erosion_pixels=edge_erosion_pixels,
            small_cloud_area_threshold=small_cloud_threshold,
        )

        # 可贡献的新像素：有效 且 尚未被占位
        new_pixels = valid_mask & (~is_filled)
        new_count = np.count_nonzero(new_pixels)

        if new_count == 0:
            print(f"[INFO]   ↳ 跳过（无新增有效像素）")
            continue

        actual_bands = min(img_data.shape[0], target_bands)
        for b in range(actual_bands):
            canvas[b][new_pixels] = img_data[b][new_pixels]

        is_filled |= new_pixels
        scenes_used += 1

        print(f"[INFO]   ↳ +{new_count} 像素 "
              f"(+{new_count / is_filled.size:.1%})")

    return scenes_used


# =============================================================================
# 9. 核心函数：process_grid
# =============================================================================

def process_grid(
    grid: tuple,
    scenes: list[tuple[str, str]],
    output_path: str = "output_grid.tif",
    target_bands: int = 3,
    preferred_sensor: Optional[str] = None,
    cloud_erosion_pixels: int = 3,
    edge_erosion_pixels: int = 5,
    small_cloud_threshold: int = 100,
) -> str:
    """
    基于一个月的所有影像，生成一个grid的一张无云合成图。

    Args:
        grid: (minx, miny, maxx, maxy) — 10km×10km格网的WGS84坐标
        scenes: [(影像COG路径, 云掩膜COG路径), ...] — 成对的数据
        output_path: 输出TIFF路径
        target_bands: 输出波段数（默认3=RGB）
        preferred_sensor: 优先使用的传感器前缀（如"GF2"），None=不筛选
        cloud_erosion_pixels: 云掩膜腐蚀像素数
        edge_erosion_pixels: 影像边缘腐蚀像素数
        small_cloud_threshold: 小云区清理面积阈值
    """

    print(f"[INFO] ══════════════════════════════════════════")
    print(f"[INFO] process_grid v3")
    print(f"[INFO] Grid: {grid}")
    print(f"[INFO] 输入: {len(scenes)} 对 (影像+掩膜)")
    if preferred_sensor:
        print(f"[INFO] 优先传感器: {preferred_sensor}")
    print(f"[INFO] 云边腐蚀={cloud_erosion_pixels}px, "
          f"影像边缘腐蚀={edge_erosion_pixels}px")
    print(f"[INFO] ──────────────────────────────────────────")

    # Step 1: 元数据采集
    all_metas = collect_scene_metadata(scenes)
    print(f"[INFO] 元数据采集: {len(all_metas)} 景")

    # Step 2: 空间过滤
    grid_metas = filter_scenes_by_grid(all_metas, grid)
    print(f"[INFO] 与grid相交: {len(grid_metas)} 景 "
          f"(过滤 {len(all_metas) - len(grid_metas)} 景)")

    if not grid_metas:
        print("[WARN] 无影像覆盖此grid")
        _write_empty_grid_tiff(grid, output_path, target_bands)
        return output_path

    # Step 3: 输出规格
    best_res = min(m.res_x for m in grid_metas)
    best_dtype = _get_highest_precision_dtype([m.dtype for m in grid_metas])
    minx, miny, maxx, maxy = grid
    target_width = max(1, min(int(np.ceil((maxx - minx) / best_res)), 20000))
    target_height = max(1, min(int(np.ceil((maxy - miny) / best_res)), 20000))
    print(f"[INFO] 输出: {target_width}×{target_height}px, "
          f"res={best_res:.8f}, dtype={best_dtype}")

    # Step 4: 排序
    sorted_metas = sort_scenes_by_priority(grid_metas)
    top = sorted_metas[0]
    print(f"[INFO] 排序完成。第一优先: {Path(top.image_path).name} | "
          f"云量={top.cloud_cover:.1f}% | res={top.res_x} | {top.sensor}")

    # Step 5: 传感器分组
    preferred_list, fallback_list = split_by_preferred_sensor(
        sorted_metas, preferred_sensor
    )
    if preferred_sensor:
        print(f"[INFO] 分组: {preferred_sensor}优先={len(preferred_list)}, "
              f"备选={len(fallback_list)}")

    # Step 6: 初始化画布
    canvas = np.full(
        (target_bands, target_height, target_width), 0, dtype=best_dtype,
    )
    is_filled = np.zeros((target_height, target_width), dtype=bool)
    total_used = 0

    # Step 7: 第一轮贪心
    label_r1 = f"R1-{preferred_sensor}" if preferred_sensor else "R1"
    if preferred_list:
        total_used += _greedy_fill(
            canvas, is_filled, preferred_list,
            grid, target_height, target_width, target_bands,
            cloud_erosion_pixels, edge_erosion_pixels, small_cloud_threshold,
            round_label=label_r1,
        )

    # Step 8: 第二轮补洞
    if fallback_list and not np.all(is_filled):
        gap = 1.0 - np.count_nonzero(is_filled) / is_filled.size
        print(f"[INFO] ──────────────────────────────────────────")
        print(f"[INFO] 第一轮后空洞 {gap:.1%}，启动第二轮补洞")
        total_used += _greedy_fill(
            canvas, is_filled, fallback_list,
            grid, target_height, target_width, target_bands,
            cloud_erosion_pixels, edge_erosion_pixels, small_cloud_threshold,
            round_label="R2-补洞",
        )

    # Step 9: 输出
    final_fill = np.count_nonzero(is_filled) / is_filled.size
    print(f"[INFO] ──────────────────────────────────────────")
    print(f"[INFO] 最终填充率: {final_fill:.1%} | 使用: {total_used} 景")

    out_transform = transform_from_bounds(
        minx, miny, maxx, maxy, target_width, target_height,
    )
    profile = {
        'driver': 'GTiff', 'dtype': best_dtype, 'nodata': 0,
        'width': target_width, 'height': target_height, 'count': target_bands,
        'crs': 'EPSG:4326', 'transform': out_transform,
        'compress': 'LZW', 'tiled': True, 'blockxsize': 256, 'blockysize': 256,
    }
    with rasterio.open(output_path, 'w', **profile) as dst:
        dst.write(canvas)

    print(f"[INFO] 输出: {output_path}")
    print(f"[INFO] ══════════════════════════════════════════")
    return output_path


# =============================================================================
# 辅助函数
# =============================================================================

def _get_highest_precision_dtype(dtypes: list[str]) -> str:
    priority = {
        'uint8': 1, 'int8': 2, 'uint16': 3, 'int16': 4,
        'uint32': 5, 'int32': 6, 'float32': 7, 'float64': 8,
    }
    return max(dtypes, key=lambda d: priority.get(d, 0))


def _write_empty_grid_tiff(grid_bbox, output_path, bands=3):
    minx, miny, maxx, maxy = grid_bbox
    default_res = 0.00002
    w = max(1, min(int(np.ceil((maxx - minx) / default_res)), 10000))
    h = max(1, min(int(np.ceil((maxy - miny) / default_res)), 10000))
    transform = transform_from_bounds(minx, miny, maxx, maxy, w, h)
    profile = {
        'driver': 'GTiff', 'dtype': 'uint16', 'nodata': 0,
        'width': w, 'height': h, 'count': bands,
        'crs': 'EPSG:4326', 'transform': transform,
        'compress': 'LZW', 'tiled': True,
    }
    with rasterio.open(output_path, 'w', **profile) as dst:
        dst.write(np.zeros((bands, h, w), dtype='uint16'))


# =============================================================================
# 使用示例
# =============================================================================

if __name__ == "__main__":
    grid_bbox = (120.4, 36.1, 120.5, 36.2)

    # 每个元素是 (影像COG, 云掩膜COG) 成对路径
    scene_pairs = [
        ("/data/cog/GF2_PMS1_20260301_B123.tif",
         "/data/cog/GF2_PMS1_20260301_B123_mask.tif"),

        ("/data/cog/GF1B_WFV_20260305_B1234.tif",
         "/data/cog/GF1B_WFV_20260305_B1234_mask.tif"),

        ("/data/cog/GF6_WFV_20260310_B1234.tif",
         "/data/cog/GF6_WFV_20260310_B1234_mask.tif"),

        ("/data/cog/GF2_PMS2_20260312_B123.tif",
         "/data/cog/GF2_PMS2_20260312_B123_mask.tif"),

        ("/data/cog/GF7_BWD_20260320_B123.tif",
         "/data/cog/GF7_BWD_20260320_B123_mask.tif"),
    ]

    # 优先用GF2，填不满再用其他传感器
    output = process_grid(
        grid=grid_bbox,
        scenes=scene_pairs,
        output_path="/tmp/grid_composite.tif",
        target_bands=3,
        preferred_sensor="GF2",
        cloud_erosion_pixels=3,
        edge_erosion_pixels=5,
        small_cloud_threshold=100,
    )
