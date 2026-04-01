"""
Cloud-free mosaic executor for local agent.

Algorithm migrated from process_grid.py v3:
  - Four-level sorting: cloud_cover -> resolution -> date -> sensor
  - Read cloud mask FIRST, skip if all-invalid (I/O optimization)
  - Sensor-specific cloud mask normalized to binary (1=valid, 0=invalid)
  - Three-layer mask post-processing: small hole fill, cloud edge erosion, image edge erosion
  - Two-round greedy fill with preferred sensor
  - 100% early termination
  - Canvas resolution = best resolution across all intersecting scenes
  - Output: EPSG:4326, LZW
"""
import asyncio
import gc
import math
import os
import re
import time
import traceback
from concurrent.futures import ProcessPoolExecutor, as_completed

import numpy as np
import requests
from rasterio.io import MemoryFile
from rasterio.transform import from_bounds as transform_from_bounds
from rio_tiler.io import COGReader
from scipy.ndimage import label, sum_labels, distance_transform_edt
from shapely.geometry import shape, box


class NoCloudExecutor:
    def __init__(self, config, send_func):
        self.config = config
        self._send = send_func
        self._executors = {}  # taskId -> executor

    def _send_sync(self, msg: dict):
        loop = asyncio.new_event_loop()
        loop.run_until_complete(self._send(msg))
        loop.close()

    def execute(self, msg: dict):
        task_id = msg.get("taskId")
        params = msg.get("params", {})
        minio_config = msg.get("minioConfig", {})
        titiler_endpoint = msg.get("titilerEndpoint", "")

        preferred_sensor = params.get("preferredSensor", None)
        cloud_erosion_pixels = params.get("cloudErosionPx", 3)
        edge_erosion_pixels = params.get("edgeErosionPx", 5)
        small_cloud_threshold = params.get("smallCloudThreshold", 100)

        print(f"[NoCloud] Starting task {task_id}")

        try:
            tiles = params.get("tiles", [])
            resolution = params.get("resolution", 1)
            scenes = params.get("scenes", [])
            band_list = params.get("bandList", ["Red", "Green", "Blue"])

            endpoint = minio_config['endpoint']
            minio_endpoint = endpoint if endpoint.startswith("http") else f"http://{endpoint}"
            temp_bucket = "temp-files"

            # Build band path cache
            scene_band_paths = {}
            for scene in scenes:
                mapper = scene["bandMapper"]
                bands = {band: None for band in band_list}
                for img in scene["images"]:
                    for band in band_list:
                        if str(img["band"]) == str(mapper.get(band)):
                            bands[band] = img["tifPath"]
                scene_band_paths[scene["sceneId"]] = bands

            # Adaptive grid subdivision
            grid_helper = _GridHelper(resolution)
            all_grid_bboxes = []
            for g in tiles:
                grid_x, grid_y = g
                original_bbox = grid_helper.get_grid_polygon(grid_x, grid_y).bounds
                sub_grids = _subdivide_grid_if_needed(original_bbox, resolution)
                for sub_bbox, sub_label in sub_grids:
                    grid_label = f"{grid_x}_{grid_y}_{sub_label}"
                    all_grid_bboxes.append((sub_bbox, grid_label))

            total_grids = len(all_grid_bboxes)
            print(f"[NoCloud] Total grids to process: {total_grids}")

            # Process grids with ProcessPoolExecutor
            max_workers = min(os.cpu_count() or 4, 8)
            completed = 0
            results = []

            executor = ProcessPoolExecutor(max_workers=max_workers)
            self._executors[task_id] = executor

            futures = {}
            for grid_bbox, grid_label in all_grid_bboxes:
                future = executor.submit(
                    _process_grid,
                    grid_bbox=grid_bbox,
                    grid_label=grid_label,
                    scenes=scenes,
                    scene_band_paths=scene_band_paths,
                    minio_endpoint=minio_endpoint,
                    minio_config=minio_config,
                    temp_bucket=temp_bucket,
                    task_id=task_id,
                    preferred_sensor=preferred_sensor,
                    cloud_erosion_pixels=cloud_erosion_pixels,
                    edge_erosion_pixels=edge_erosion_pixels,
                    small_cloud_threshold=small_cloud_threshold,
                )
                futures[future] = grid_label

            for future in as_completed(futures):
                grid_label = futures[future]
                try:
                    result = future.result()
                    if result is not None:
                        results.append(result)
                except Exception as e:
                    print(f"[NoCloud] Grid {grid_label} failed: {e}")

                completed += 1
                if completed % max(1, total_grids // 20) == 0 or completed == total_grids:
                    progress = completed / total_grids
                    self._send_sync({
                        "type": "nocloud_status",
                        "taskId": task_id,
                        "status": "RUNNING",
                        "progress": round(progress, 3),
                    })

            executor.shutdown(wait=False)
            self._executors.pop(task_id, None)

            results.sort(key=lambda x: x["gridLabel"])

            # Generate MosaicJSON via TiTiler
            mosaic_create_url = f"{titiler_endpoint}/mosaic/create"
            file_urls = [
                f"{minio_endpoint}/{item['bucket']}/{item['tifPath']}"
                for item in results
            ]
            mosaic_body = {
                "files": file_urls,
                "minzoom": 7,
                "maxzoom": 20,
                "max_threads": 20,
            }
            print(f"[NoCloud] {len(results)} grids processed, {len(file_urls)} result files")
            print(f"[NoCloud] Sample file URL: {file_urls[0] if file_urls else 'NONE'}")
            mosaic_response = requests.post(mosaic_create_url, json=mosaic_body,
                                            headers={"Content-Type": "application/json"})

            print(f"[NoCloud] MosaicJSON request: {mosaic_create_url}, status: {mosaic_response.status_code}")
            if mosaic_response.status_code != 200:
                print(f"[NoCloud] MosaicJSON response body: {mosaic_response.text[:500]}")
            result_json = mosaic_response.json()
            print(f"[NoCloud] Task {task_id} completed. {len(results)} grids processed.")

            self._send_sync({
                "type": "nocloud_complete",
                "taskId": task_id,
                "result": result_json,
            })

        except Exception as e:
            traceback.print_exc()
            self._executors.pop(task_id, None)
            self._send_sync({
                "type": "nocloud_error",
                "taskId": task_id,
                "error": str(e),
            })

    def cancel(self, task_id: str):
        executor = self._executors.pop(task_id, None)
        if executor:
            print(f"[NoCloud] Cancelling task {task_id}")
            executor.shutdown(wait=False, cancel_futures=True)


# =============================================================================
# Standalone functions (must be picklable for ProcessPoolExecutor)
# =============================================================================

# ---- Sorting ----

def _extract_date_from_scene(scene):
    """Extract 8-digit date from scene metadata or sceneId."""
    for key in ("acquisitionDate", "sceneTime"):
        val = scene.get(key, "")
        if val:
            match = re.search(r'(\d{8})', str(val))
            if match:
                return match.group(1)
    scene_id = scene.get("sceneId", "")
    match = re.search(r'(\d{8})', scene_id)
    return match.group(1) if match else "19700101"


def _sort_scenes(scenes):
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


# ---- Spatial filtering ----

def _is_grid_intersected(scene, grid_bbox):
    scene_geom = scene.get("bbox", {}).get("geometry")
    if not scene_geom:
        return False
    polygon = shape(scene_geom)
    bbox_polygon = box(*grid_bbox)
    return polygon.intersects(bbox_polygon)


# ---- Cloud mask ----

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
        valid = np.ones_like(cloud_data, dtype=np.uint8)

    valid[~nodata_mask.astype(bool)] = 0
    valid[cloud_data == 0] = 0
    return valid


def _build_valid_mask(cloud_mask, cloud_erosion_pixels=3, edge_erosion_pixels=5,
                      small_cloud_area_threshold=100):
    """
    Build final boolean valid mask from binary cloud mask.
    Layer 1: Small invalid region cleanup (connected components)
    Layer 2: Cloud edge erosion (distance transform)
    Layer 3: Image edge erosion (distance transform)
    """
    valid_mask = (cloud_mask == 1)

    if not np.any(valid_mask):
        return valid_mask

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


# ---- Band reading ----

def _read_band(band_path, scene_bucket, grid_bbox, target_H, target_W, minio_endpoint):
    """Read a single band from MinIO COG with bilinear resampling."""
    full_path = f"{minio_endpoint}/{scene_bucket}/{band_path}"
    with COGReader(full_path, options={"nodata": 0}) as reader:
        data_part = reader.part(
            bbox=grid_bbox, indexes=[1],
            height=target_H, width=target_W,
            resampling_method="bilinear",
        )
        return data_part.data[0]


# ---- MinIO upload ----

def _upload_mem_file(source, bucket_name, object_name, minio_config):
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


# ---- Greedy fill loop ----

def _greedy_fill(canvas, is_filled, scene_list, scene_band_paths, grid_bbox,
                 target_H, target_W, target_bands, minio_endpoint,
                 cloud_erosion_pixels, edge_erosion_pixels, small_cloud_threshold,
                 round_label):
    """Greedy best-first fill for a sorted list of scenes. Returns scenes used count."""
    scenes_used = 0

    for i, scene in enumerate(scene_list):
        if np.all(is_filled):
            print(f"[NoCloud] [{round_label}] Canvas 100% filled, stopping early.")
            break

        scene_id = scene["sceneId"]
        sensor_name = scene.get("sensorName", "")

        if not _is_grid_intersected(scene, grid_bbox):
            continue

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
            print(f"[NoCloud] Failed to read cloud mask for {scene_id}: {e}")
            continue

        binary_mask = _normalize_cloud_mask(cloud_data, sensor_name, nodata_mask)

        if not np.any(binary_mask == 1):
            continue

        # Step 2: Three-layer mask post-processing
        valid_mask = _build_valid_mask(
            cloud_mask=binary_mask,
            cloud_erosion_pixels=cloud_erosion_pixels,
            edge_erosion_pixels=edge_erosion_pixels,
            small_cloud_area_threshold=small_cloud_threshold,
        )

        new_pixels = valid_mask & (~is_filled)
        new_count = np.count_nonzero(new_pixels)

        if new_count == 0:
            continue

        # Step 3: Read bands and fill canvas
        band_paths = list(paths.values())
        actual_bands = min(len(band_paths), target_bands)
        for b in range(actual_bands):
            bp = band_paths[b]
            if bp is None:
                continue
            try:
                band_data = _read_band(bp, scene["bucket"], grid_bbox,
                                       target_H, target_W, minio_endpoint)
                canvas[b][new_pixels] = band_data[new_pixels]
                del band_data
            except Exception as e:
                print(f"[NoCloud] Failed to read band {b} for {scene_id}: {e}")

        is_filled |= new_pixels
        scenes_used += 1

        fill_pct = np.count_nonzero(is_filled) / is_filled.size
        print(f"[NoCloud] [{round_label}] Scene {i+1}/{len(scene_list)}: "
              f"{sensor_name} | +{new_count}px | fill={fill_pct:.1%}")

    return scenes_used


# ---- Main grid processing ----

def _process_grid(grid_bbox, grid_label, scenes, scene_band_paths,
                  minio_endpoint, minio_config, temp_bucket, task_id,
                  preferred_sensor=None,
                  cloud_erosion_pixels=3,
                  edge_erosion_pixels=5,
                  small_cloud_threshold=100):
    """
    Process a single grid tile for cloud-free compositing.

    Algorithm (from process_grid.py v3):
      - Four-level sorting: cloud_cover -> resolution -> date -> sensor
      - Cloud mask first, skip if all-invalid
      - Three-layer mask post-processing
      - Two-round greedy fill (preferred sensor + fallback)
      - 100% early termination
    """
    try:
        target_bands = 3

        # Step 1: Filter scenes that intersect this grid
        grid_scenes = [s for s in scenes if _is_grid_intersected(s, grid_bbox)]
        if not grid_scenes:
            return None

        # Step 2: Canvas dimensions from best resolution
        resolutions = [float(s["resolution"].replace("m", "")) for s in grid_scenes]
        best_res = min(resolutions)

        minx, miny, maxx, maxy = grid_bbox
        mid_lat = (miny + maxy) / 2.0
        deg_per_meter_x = 1.0 / (111320.0 * math.cos(math.radians(mid_lat)))
        deg_per_meter_y = 1.0 / 110540.0
        best_res_deg_x = best_res * deg_per_meter_x
        best_res_deg_y = best_res * deg_per_meter_y
        target_width = max(1, min(int(math.ceil((maxx - minx) / best_res_deg_x)), 20000))
        target_height = max(1, min(int(math.ceil((maxy - miny) / best_res_deg_y)), 20000))

        print(f"[NoCloud] Grid {grid_label}: {target_width}x{target_height}px, "
              f"best_res={best_res}m, {len(grid_scenes)} scenes")

        # Step 3: Sort
        sorted_scenes = _sort_scenes(grid_scenes)

        # Step 4: Split by preferred sensor
        preferred_list, fallback_list = _split_by_preferred_sensor(sorted_scenes, preferred_sensor)

        # Step 5: Initialize canvas
        canvas_dtype = "uint16"
        canvas = np.zeros((target_bands, target_height, target_width), dtype=canvas_dtype)
        is_filled = np.zeros((target_height, target_width), dtype=bool)
        total_used = 0

        # Step 6: Round 1
        r1_label = f"R1-{preferred_sensor}" if preferred_sensor else "R1"
        if preferred_list:
            total_used += _greedy_fill(
                canvas, is_filled, preferred_list, scene_band_paths, grid_bbox,
                target_height, target_width, target_bands, minio_endpoint,
                cloud_erosion_pixels, edge_erosion_pixels, small_cloud_threshold,
                round_label=r1_label,
            )

        # Step 7: Round 2 — fallback
        if fallback_list and not np.all(is_filled):
            gap = 1.0 - np.count_nonzero(is_filled) / is_filled.size
            print(f"[NoCloud] Grid {grid_label}: R1 gap={gap:.1%}, starting R2")
            total_used += _greedy_fill(
                canvas, is_filled, fallback_list, scene_band_paths, grid_bbox,
                target_height, target_width, target_bands, minio_endpoint,
                cloud_erosion_pixels, edge_erosion_pixels, small_cloud_threshold,
                round_label="R2-fallback",
            )

        final_fill = np.count_nonzero(is_filled) / is_filled.size
        print(f"[NoCloud] Grid {grid_label}: final fill={final_fill:.1%}, "
              f"scenes_used={total_used}")

        if not np.any(is_filled):
            return None

        # Step 8: Write COG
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
            _upload_mem_file(memfile, temp_bucket, minio_key, minio_config)

            return {
                "gridLabel": grid_label,
                "bucket": temp_bucket,
                "tifPath": minio_key,
            }

    except Exception as e:
        print(f"[NoCloud] Grid {grid_label} error: {e}")
        traceback.print_exc()
        return None


# ---- Grid subdivision ----

def _subdivide_grid_if_needed(grid_bbox, resolution_km, target_max_km=5):
    min_lng, min_lat, max_lng, max_lat = grid_bbox
    if resolution_km <= 5:
        return [(grid_bbox, "0_0")]

    subdivide_factor = math.ceil(resolution_km / target_max_km)
    grid_width = (max_lng - min_lng) / subdivide_factor
    grid_height = (max_lat - min_lat) / subdivide_factor

    sub_grids = []
    for i in range(subdivide_factor):
        for j in range(subdivide_factor):
            sub_bbox = (
                min_lng + i * grid_width,
                min_lat + j * grid_height,
                min_lng + (i + 1) * grid_width,
                min_lat + (j + 1) * grid_height,
            )
            sub_grids.append((sub_bbox, f"{i}_{j}"))
    return sub_grids


class _GridHelper:
    """Simplified GridHelper for grid polygon computation."""
    EARTH_CIRCUMFERENCE_EQUATOR = 40075.0
    EARTH_CIRCUMFERENCE_MERIDIAN = 40008.0

    def __init__(self, resolution_km):
        self.degreePerGridX = (360.0 * resolution_km) / self.EARTH_CIRCUMFERENCE_EQUATOR
        self.degreePerGridY = (180.0 * resolution_km) / self.EARTH_CIRCUMFERENCE_MERIDIAN * 2.0
        self.grid_num_x = int(math.ceil(360.0 / self.degreePerGridX))
        self.grid_num_y = int(math.ceil(180.0 / self.degreePerGridY))

    def get_grid_polygon(self, grid_x, grid_y):
        left_lng = (grid_x / self.grid_num_x) * 360.0 - 180.0
        top_lat = 90.0 - (grid_y / self.grid_num_y) * 180.0
        right_lng = ((grid_x + 1) / self.grid_num_x) * 360.0 - 180.0
        bottom_lat = 90.0 - ((grid_y + 1) / self.grid_num_y) * 180.0
        return box(left_lng, bottom_lat, right_lng, top_lat)
