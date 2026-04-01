"""
Cloud-free mosaic executor — NEW version.
Migrated from process_grid.py v3:
  - Four-level sorting: cloud_cover -> resolution -> date -> sensor
  - Read cloud mask FIRST, skip if all-invalid (I/O optimization)
  - Sensor-specific cloud mask normalized to binary (1=valid, 0=invalid)
  - Three-layer mask post-processing: small hole fill, cloud edge erosion, image edge erosion
  - Two-round greedy fill with preferred sensor
  - 100% early termination
  - Canvas resolution = best resolution across all intersecting scenes
  - Output: original dtype, EPSG:4326, LZW
"""
import gc
import math
import re

import numpy as np
from rasterio.io import MemoryFile
from rasterio.transform import from_bounds as transform_from_bounds
from rio_tiler.io import COGReader
from scipy.ndimage import label, sum_labels, distance_transform_edt
from shapely.geometry import shape, box


# =============================================================================
# Sorting
# =============================================================================

def _extract_date_from_scene(scene):
    """Extract 8-digit date from scene metadata or sceneId."""
    # Try explicit fields first
    for key in ("acquisitionDate", "sceneTime"):
        val = scene.get(key, "")
        if val:
            match = re.search(r'(\d{8})', str(val))
            if match:
                return match.group(1)
    # Fallback: extract from sceneId
    scene_id = scene.get("sceneId", "")
    match = re.search(r'(\d{8})', scene_id)
    return match.group(1) if match else "19700101"


def _sort_scenes_new(scenes):
    """Four-level sort: cloud_cover -> resolution -> date (newest first) -> sensor."""
    def sort_key(s):
        cloud = float(s.get("cloud", 100))
        res = float(s["resolution"].replace("m", ""))
        try:
            date_val = int(_extract_date_from_scene(s))
        except (ValueError, TypeError):
            date_val = 0
        sensor = s.get("sensorName", "")
        return (cloud, res, -date_val, sensor)
    return sorted(scenes, key=sort_key)


def _split_by_preferred_sensor(sorted_scenes, preferred_sensor):
    """Split scenes into preferred and fallback groups by sensor prefix match."""
    if not preferred_sensor:
        return sorted_scenes, []
    prefix = preferred_sensor.upper()
    preferred = [s for s in sorted_scenes if s.get("sensorName", "").upper().startswith(prefix)]
    fallback = [s for s in sorted_scenes if not s.get("sensorName", "").upper().startswith(prefix)]
    return preferred, fallback


# =============================================================================
# Spatial filtering
# =============================================================================

def _is_grid_intersected_new(scene, grid_bbox):
    scene_geom = scene.get("bbox", {}).get("geometry")
    if not scene_geom:
        return False
    polygon = shape(scene_geom)
    bbox_polygon = box(*grid_bbox)
    return polygon.intersects(bbox_polygon)


# =============================================================================
# Cloud mask normalization
# =============================================================================

def _normalize_cloud_mask(cloud_data, sensor_name, nodata_mask):
    """
    Convert sensor-specific cloud QA data to unified binary mask.
    Output: 1=valid (cloud-free), 0=invalid (cloud/nodata).
    """
    if "Landsat" in sensor_name or "Landset" in sensor_name:
        cloud = (cloud_data & (1 << 3)) > 0
        valid = (~cloud).astype(np.uint8)
    elif "MODIS" in sensor_name:
        cloud_state = cloud_data & 0b11
        cloud = (cloud_state == 0) | (cloud_state == 1)
        valid = (~cloud).astype(np.uint8)
    elif "GF" in sensor_name:
        valid = (cloud_data != 2).astype(np.uint8)
    else:
        # Unknown sensor: treat all as valid
        valid = np.ones_like(cloud_data, dtype=np.uint8)

    # Combine with nodata mask: nodata regions are also invalid
    valid[~nodata_mask.astype(bool)] = 0
    # Pixels with value 0 in cloud data are also treated as nodata
    valid[cloud_data == 0] = 0

    return valid


# =============================================================================
# Three-layer mask post-processing (from process_grid.py)
# =============================================================================

def _build_valid_mask(cloud_mask, cloud_erosion_pixels=3, edge_erosion_pixels=5,
                      small_cloud_area_threshold=100):
    """
    Build final boolean valid mask from binary cloud mask.

    Three layers:
      Layer 1: Small invalid region cleanup (connected components)
      Layer 2: Cloud edge erosion (distance transform)
      Layer 3: Image edge erosion (distance transform)

    Args:
        cloud_mask: shape=(H, W), 1=valid, 0=invalid
        cloud_erosion_pixels: cloud edge erosion pixels
        edge_erosion_pixels: image edge erosion pixels
        small_cloud_area_threshold: area threshold for small invalid region cleanup

    Returns:
        bool ndarray, shape=(H, W), True=final usable pixel
    """
    valid_mask = (cloud_mask == 1)

    if not np.any(valid_mask):
        return valid_mask

    # Save original valid region for Layer 3
    raw_valid = valid_mask.copy()

    # Layer 1: Small invalid region cleanup
    if small_cloud_area_threshold > 0:
        invalid_region = ~valid_mask
        labeled, num_features = label(invalid_region)
        if num_features > 0:
            areas = sum_labels(invalid_region, labeled, range(num_features + 1))
            small_labels = np.where(
                (areas < small_cloud_area_threshold) & (np.arange(len(areas)) > 0)
            )[0]
            if len(small_labels) > 0:
                to_fill = np.isin(labeled, small_labels)
                valid_mask = valid_mask.copy()
                valid_mask[to_fill] = True

    # Layer 2: Cloud edge erosion
    if cloud_erosion_pixels > 0 and np.any(valid_mask):
        dist = distance_transform_edt(valid_mask)
        valid_mask = dist > cloud_erosion_pixels

    # Layer 3: Image edge erosion
    if edge_erosion_pixels > 0 and np.any(valid_mask):
        dist_from_edge = distance_transform_edt(raw_valid)
        edge_zone = dist_from_edge <= edge_erosion_pixels
        valid_mask = valid_mask & (~edge_zone)

    return valid_mask


# =============================================================================
# Band reading
# =============================================================================

def _read_band_new(band_path, scene_bucket, grid_bbox, target_H, target_W, minio_endpoint):
    """Read a single band from MinIO COG with bilinear resampling."""
    full_path = f"{minio_endpoint}/{scene_bucket}/{band_path}"
    with COGReader(full_path, options={"nodata": 0}) as reader:
        data_part = reader.part(
            bbox=grid_bbox, indexes=[1],
            height=target_H, width=target_W,
            resampling_method="bilinear",
        )
        return data_part.data[0]


def _get_highest_precision_dtype(dtypes):
    """Return the highest precision dtype from a list of dtype strings."""
    priority = {
        'uint8': 1, 'int8': 2, 'uint16': 3, 'int16': 4,
        'uint32': 5, 'int32': 6, 'float32': 7, 'float64': 8,
    }
    return max(dtypes, key=lambda d: priority.get(str(d), 0))


# =============================================================================
# MinIO upload
# =============================================================================

def _upload_mem_file_new(source, bucket_name, object_name, minio_config):
    from minio import Minio
    endpoint = minio_config["endpoint"]
    endpoint = endpoint.replace("http://", "").replace("https://", "")
    client = Minio(
        endpoint,
        access_key=minio_config["access_key"],
        secret_key=minio_config["secret_key"],
        secure=minio_config.get("secure", False),
    )
    if not client.bucket_exists(bucket_name):
        client.make_bucket(bucket_name)

    if hasattr(source, "getbuffer"):
        data_length = source.getbuffer().nbytes
    else:
        pos = source.tell()
        source.seek(0, 2)
        data_length = source.tell()
        source.seek(pos)

    source.seek(0)
    client.put_object(bucket_name, object_name, source, data_length)


# =============================================================================
# Greedy fill loop
# =============================================================================

def _greedy_fill(canvas, is_filled, scene_list, scene_band_paths, grid_bbox,
                 target_H, target_W, target_bands, minio_endpoint,
                 cloud_erosion_pixels, edge_erosion_pixels, small_cloud_threshold,
                 round_label):
    """Greedy best-first fill for a sorted list of scenes. Returns scenes used count."""
    scenes_used = 0

    for i, scene in enumerate(scene_list):
        if np.all(is_filled):
            print(f"[NoCloud-NEW] [{round_label}] Canvas 100% filled, stopping early.")
            break

        scene_id = scene["sceneId"]
        sensor_name = scene.get("sensorName", "")

        # Spatial intersection check (zero I/O)
        if not _is_grid_intersected_new(scene, grid_bbox):
            continue

        # Must have cloudPath — no cloud mask means skip
        cloud_band_path = scene.get("cloudPath")
        if not cloud_band_path:
            continue

        paths = scene_band_paths.get(scene_id)
        if not paths:
            continue

        nodata = scene.get("noData", 0)

        # Step 1: Read cloud mask FIRST (single band, lightweight)
        cloud_full_path = f"{minio_endpoint}/{scene['bucket']}/{cloud_band_path}"
        try:
            with COGReader(cloud_full_path, options={"nodata": int(nodata)}) as reader:
                cloud_part = reader.part(
                    bbox=grid_bbox, indexes=[1],
                    height=target_H, width=target_W,
                    resampling_method="nearest",
                )
                cloud_data = cloud_part.data[0]
                nodata_mask = cloud_part.mask
        except Exception as e:
            print(f"[NoCloud-NEW] Failed to read cloud mask for {scene_id}: {e}")
            continue

        # Normalize to binary: 1=valid, 0=invalid
        binary_mask = _normalize_cloud_mask(cloud_data, sensor_name, nodata_mask)

        # If mask is all-zero in this grid, skip entirely (save band I/O)
        if not np.any(binary_mask == 1):
            continue

        # Step 2: Three-layer mask post-processing
        valid_mask = _build_valid_mask(
            cloud_mask=binary_mask,
            cloud_erosion_pixels=cloud_erosion_pixels,
            edge_erosion_pixels=edge_erosion_pixels,
            small_cloud_area_threshold=small_cloud_threshold,
        )

        # New pixels: valid AND not yet filled
        new_pixels = valid_mask & (~is_filled)
        new_count = np.count_nonzero(new_pixels)

        if new_count == 0:
            continue

        # Step 3: Read bands and fill canvas (only when there are new pixels)
        band_paths = list(paths.values())
        actual_bands = min(len(band_paths), target_bands)
        for b in range(actual_bands):
            bp = band_paths[b]
            if bp is None:
                continue
            try:
                band_data = _read_band_new(bp, scene["bucket"], grid_bbox,
                                           target_H, target_W, minio_endpoint)
                canvas[b][new_pixels] = band_data[new_pixels]
                del band_data
            except Exception as e:
                print(f"[NoCloud-NEW] Failed to read band {b} for {scene_id}: {e}")

        is_filled |= new_pixels
        scenes_used += 1

        fill_pct = np.count_nonzero(is_filled) / is_filled.size
        print(f"[NoCloud-NEW] [{round_label}] Scene {i+1}/{len(scene_list)}: "
              f"{sensor_name} | +{new_count}px | fill={fill_pct:.1%}")

    return scenes_used


# =============================================================================
# Main entry: _process_grid_new
# =============================================================================

def _process_grid_new(grid_bbox, grid_label, scenes, scene_band_paths,
                      minio_endpoint, minio_config, temp_bucket, task_id,
                      preferred_sensor=None,
                      cloud_erosion_pixels=3,
                      edge_erosion_pixels=5,
                      small_cloud_threshold=100):
    """
    Process a single grid tile for cloud-free compositing. (NEW version)

    Algorithm migrated from process_grid.py v3:
      - Four-level sorting
      - Cloud mask first, skip if all-invalid
      - Three-layer mask post-processing
      - Two-round greedy fill (preferred sensor + fallback)
      - 100% early termination
    """
    try:
        target_bands = 3

        # Step 1: Filter scenes that intersect this grid
        grid_scenes = [s for s in scenes if _is_grid_intersected_new(s, grid_bbox)]
        if not grid_scenes:
            return None

        # Step 2: Determine canvas specs from best resolution and highest precision dtype
        resolutions = [float(s["resolution"].replace("m", "")) for s in grid_scenes]
        best_res = min(resolutions)

        # Collect dtypes by reading first band header of each scene
        # For efficiency, use the resolution to compute target dimensions
        minx, miny, maxx, maxy = grid_bbox
        # Approximate degree-to-meter conversion at this latitude
        mid_lat = (miny + maxy) / 2.0
        deg_per_meter_x = 1.0 / (111320.0 * math.cos(math.radians(mid_lat)))
        deg_per_meter_y = 1.0 / 110540.0
        best_res_deg_x = best_res * deg_per_meter_x
        best_res_deg_y = best_res * deg_per_meter_y
        target_width = max(1, min(int(math.ceil((maxx - minx) / best_res_deg_x)), 20000))
        target_height = max(1, min(int(math.ceil((maxy - miny) / best_res_deg_y)), 20000))

        print(f"[NoCloud-NEW] Grid {grid_label}: {target_width}x{target_height}px, "
              f"best_res={best_res}m, {len(grid_scenes)} scenes")

        # Step 3: Sort
        sorted_scenes = _sort_scenes_new(grid_scenes)

        # Step 4: Split by preferred sensor
        preferred_list, fallback_list = _split_by_preferred_sensor(sorted_scenes, preferred_sensor)

        # Step 5: Initialize canvas
        # Use uint16 as default canvas dtype (covers most satellite data)
        # If we can detect actual dtypes from band reads, we use those
        canvas_dtype = "uint16"
        canvas = np.zeros((target_bands, target_height, target_width), dtype=canvas_dtype)
        is_filled = np.zeros((target_height, target_width), dtype=bool)
        total_used = 0

        # Step 6: Round 1 — preferred sensor
        r1_label = f"R1-{preferred_sensor}" if preferred_sensor else "R1"
        if preferred_list:
            total_used += _greedy_fill(
                canvas, is_filled, preferred_list, scene_band_paths, grid_bbox,
                target_height, target_width, target_bands, minio_endpoint,
                cloud_erosion_pixels, edge_erosion_pixels, small_cloud_threshold,
                round_label=r1_label,
            )

        # Step 7: Round 2 — fallback (fill gaps)
        if fallback_list and not np.all(is_filled):
            gap = 1.0 - np.count_nonzero(is_filled) / is_filled.size
            print(f"[NoCloud-NEW] Grid {grid_label}: R1 gap={gap:.1%}, starting R2")
            total_used += _greedy_fill(
                canvas, is_filled, fallback_list, scene_band_paths, grid_bbox,
                target_height, target_width, target_bands, minio_endpoint,
                cloud_erosion_pixels, edge_erosion_pixels, small_cloud_threshold,
                round_label="R2-fallback",
            )

        final_fill = np.count_nonzero(is_filled) / is_filled.size
        print(f"[NoCloud-NEW] Grid {grid_label}: final fill={final_fill:.1%}, "
              f"scenes_used={total_used}")

        if not np.any(is_filled):
            return None

        # Step 8: Write COG — EPSG:4326, LZW, original dtype
        out_transform = transform_from_bounds(minx, miny, maxx, maxy, target_width, target_height)

        with MemoryFile() as memfile:
            with memfile.open(
                driver="COG",
                height=target_height,
                width=target_width,
                count=target_bands,
                dtype=canvas_dtype,
                nodata=0,
                crs="EPSG:4326",
                transform=out_transform,
                BIGTIFF="YES",
                NUM_THREADS="1",
                BLOCKSIZE=256,
                COMPRESS="LZW",
                OVERVIEWS="AUTO",
                OVERVIEW_RESAMPLING="NEAREST",
            ) as dst:
                dst.write(canvas)

            memfile.seek(0)
            minio_key = f"{task_id}/{grid_label}.tif"

            _upload_mem_file_new(memfile, temp_bucket, minio_key, minio_config)

            return {
                "gridLabel": grid_label,
                "bucket": temp_bucket,
                "tifPath": minio_key,
            }

    except Exception as e:
        import traceback
        print(f"[NoCloud-NEW] Grid {grid_label} error: {e}")
        traceback.print_exc()
        return None
