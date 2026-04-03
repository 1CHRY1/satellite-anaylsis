"""
Cloud-free mosaic task (server-side, Ray-distributed).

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
import os, time, json, math, re, gc
import numpy as np
import rasterio
from rasterio.io import MemoryFile
from rasterio.transform import from_bounds as transform_from_bounds
from rio_tiler.io import COGReader
from scipy.ndimage import label, sum_labels, distance_transform_edt
from shapely.geometry import shape, box
import ray
import requests

from dataProcessing.Utils.inPgStacDB import ingest_to_pgstac
from dataProcessing.Utils.osUtils import uploadLocalFile, uploadMemFile
from dataProcessing.Utils.gridUtil import GridHelper
from dataProcessing.model.task import Task
from dataProcessing.config import current_config as CONFIG

MINIO_ENDPOINT = f"http://{CONFIG.MINIO_IP}:{CONFIG.MINIO_PORT}"


class calc_no_cloud(Task):

    def __init__(self, task_id, *args, **kwargs):
        super().__init__(task_id, *args, **kwargs)
        self.tiles = self.args[0].get('tiles', [])
        self.resolution = self.args[0].get('resolution', 1)
        self.cloud = self.args[0].get('cloud', 10)
        self.scenes = self.args[0].get('scenes', [])
        self.bandList = self.args[0].get('bandList', ['Red', 'Green', 'Blue'])

    def run(self):
        print("NoCloudGraphTask run", flush=True)
        print('start time ', time.time())

        ## Step 1 : Input Args
        grids = self.tiles
        gridResolution = self.resolution
        scenes = self.scenes
        bandList = self.bandList

        # New algorithm parameters (from request or defaults)
        preferred_sensor = self.args[0].get('preferredSensor', None)
        cloud_erosion_pixels = self.args[0].get('cloudErosionPx', 3)
        edge_erosion_pixels = self.args[0].get('edgeErosionPx', 5)
        small_cloud_threshold = self.args[0].get('smallCloudThreshold', 100)

        ## Step 2 : Adaptive grid subdivision
        grid_helper = GridHelper(gridResolution)

        all_grid_bboxes = []
        for g in grids:
            grid_x, grid_y = g
            original_bbox = grid_helper._get_grid_polygon(grid_x, grid_y).bounds
            sub_grids = subdivide_grid_if_needed(original_bbox, gridResolution)
            for sub_bbox, sub_label in sub_grids:
                grid_label = f"{grid_x}_{grid_y}_{sub_label}"
                all_grid_bboxes.append((sub_bbox, grid_label))

        print(f"Original grids: {len(grids)}, subdivided: {len(all_grid_bboxes)}", flush=True)

        scene_band_paths = {}
        for scene in scenes:
            mapper = scene['bandMapper']
            bands = {band: None for band in bandList}
            for img in scene['images']:
                for band in bandList:
                    if str(img['band']) == str(mapper[band]):
                        bands[band] = img['tifPath']
            scene_band_paths[scene['sceneId']] = bands

        scenes_ref = ray.put(scenes)
        bandPaths_ref = ray.put(scene_band_paths)
        print('start time ', time.time(), flush=True)

        MAX_NUM_WORKS = 1000
        results = []
        in_flight = []
        all_task_refs = []
        for grid_bbox, grid_label in all_grid_bboxes:
            ref = process_grid.remote(
                grid_bbox=grid_bbox,
                grid_label=grid_label,
                scenes=scenes_ref,
                scene_band_paths=bandPaths_ref,
                minio_endpoint=MINIO_ENDPOINT,
                task_id=self.task_id,
                preferred_sensor=preferred_sensor,
                cloud_erosion_pixels=cloud_erosion_pixels,
                edge_erosion_pixels=edge_erosion_pixels,
                small_cloud_threshold=small_cloud_threshold,
            )
            all_task_refs.append(ref)
            in_flight.append(ref)
            if len(in_flight) >= MAX_NUM_WORKS:
                done, in_flight = ray.wait(in_flight, num_returns=1)
                results.extend(ray.get(done))

        if in_flight:
            results.extend(ray.get(in_flight))

        # Set refs for task cancellation
        from dataProcessing.model.scheduler import init_scheduler
        scheduler = init_scheduler()
        scheduler.set_task_refs(self.task_id, all_task_refs)

        upload_results = [r for r in results if r is not None]
        upload_results.sort(key=lambda x: x["gridLabel"])

        ## Step 4 : Generate MosaicJSON (strict)
        if not upload_results:
            raise RuntimeError("[NoCloud] No upload results generated from grids.")

        try:
            response = requests.post(
                CONFIG.MOSAIC_CREATE_URL,
                json={
                    "files": [
                        f"http://{CONFIG.MINIO_IP}:{CONFIG.MINIO_PORT}/{item['bucket']}/{item['tifPath']}"
                        for item in upload_results
                    ],
                    "minzoom": 7,
                    "maxzoom": 20,
                    "max_threads": 20
                },
                headers={"Content-Type": "application/json"},
                timeout=60,
            )
        except Exception as e:
            raise RuntimeError(f"[NoCloud] Mosaic create request failed: {e}") from e

        response_text_preview = (response.text or "")[:500]
        print(
            f"[NoCloud] Mosaic create status={response.status_code}, content-type={response.headers.get('Content-Type')}",
            flush=True,
        )

        if response.status_code >= 400:
            raise RuntimeError(
                f"[NoCloud] Mosaic create bad status={response.status_code}, body={response_text_preview}"
            )

        try:
            result_data = response.json()
        except Exception as e:
            raise RuntimeError(
                f"[NoCloud] Mosaic create non-JSON response, status={response.status_code}, body={response_text_preview}, err={e}"
            ) from e

        result_data["task_id"] = self.task_id
        ingest_to_pgstac(self.task_id, upload_results)

        print('=============No Cloud Task Has Finally Finished=================', flush=True)
        print('end time ', time.time())
        return result_data


# =============================================================================
# Ray remote: process single grid
# =============================================================================

@ray.remote(num_cpus=1, memory=CONFIG.RAY_MEMORY_PER_TASK, scheduling_strategy="SPREAD")
def process_grid(grid_bbox, grid_label, scenes, scene_band_paths, minio_endpoint, task_id,
                 preferred_sensor=None, cloud_erosion_pixels=3,
                 edge_erosion_pixels=5, small_cloud_threshold=100):
    """Process a single grid tile for cloud-free compositing."""
    try:
        target_bands = 3

        # Step 1: Filter scenes that intersect this grid
        grid_scenes = [s for s in scenes if is_grid_intersected(s, grid_bbox)]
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

        # Step 3: Sort
        sorted_scenes = sort_scenes(grid_scenes)

        # Step 4: Split by preferred sensor
        preferred_list, fallback_list = split_by_preferred_sensor(sorted_scenes, preferred_sensor)

        # Step 5: Initialize canvas
        canvas_dtype = np.uint8
        canvas = np.zeros((target_bands, target_height, target_width), dtype=canvas_dtype)
        is_filled = np.zeros((target_height, target_width), dtype=bool)
        total_used = 0

        # Step 6: Round 1
        r1_label = f"R1-{preferred_sensor}" if preferred_sensor else "R1"
        if preferred_list:
            total_used += greedy_fill(
                canvas, is_filled, preferred_list, scene_band_paths, grid_bbox,
                target_height, target_width, target_bands, minio_endpoint,
                cloud_erosion_pixels, edge_erosion_pixels, small_cloud_threshold,
                round_label=r1_label,
            )

        # Step 7: Round 2 — fallback
        if fallback_list and not np.all(is_filled):
            total_used += greedy_fill(
                canvas, is_filled, fallback_list, scene_band_paths, grid_bbox,
                target_height, target_width, target_bands, minio_endpoint,
                cloud_erosion_pixels, edge_erosion_pixels, small_cloud_threshold,
                round_label="R2-fallback",
            )

        gc.collect()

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
                BLOCKSIZE=512,
                COMPRESS="ZSTD",
                OVERVIEWS="AUTO",
                OVERVIEW_RESAMPLING="NEAREST",
            ) as dst:
                dst.write(canvas)

            memfile.seek(0)
            minio_key = f"{task_id}/{grid_label}.tif"
            uploadMemFile(memfile, CONFIG.MINIO_TEMP_FILES_BUCKET, minio_key)

            return {
                "gridLabel": grid_label,
                "bucket": CONFIG.MINIO_TEMP_FILES_BUCKET,
                "tifPath": minio_key,
                "bbox": [minx, miny, maxx, maxy],
                "geometry": {
                    "type": "Polygon",
                    "coordinates": [[
                        [minx, miny],
                        [maxx, miny],
                        [maxx, maxy],
                        [minx, maxy],
                        [minx, miny],
                    ]],
                },
            }

    except Exception as e:
        print(f"ERROR: {e}", flush=True)
        return None


# =============================================================================
# Sorting
# =============================================================================

def extract_date_from_scene(scene):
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


def sort_scenes(scenes):
    """Four-level sort: cloud_cover -> resolution -> date (newest first) -> sensor."""
    def sort_key(s):
        cloud = float(s.get("cloud", 100))
        res = float(s["resolution"].replace("m", ""))
        try:
            date_val = int(extract_date_from_scene(s))
        except (ValueError, TypeError):
            date_val = 0
        sensor = s.get("sensorName", "")
        return (cloud, res, -date_val, sensor)
    return sorted(scenes, key=sort_key)


def split_by_preferred_sensor(sorted_scenes, preferred_sensor):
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

def is_grid_intersected(scene, grid_bbox):
    scene_geom = scene.get('bbox').get('geometry')
    polygon = shape(scene_geom)
    bbox_polygon = box(*grid_bbox)
    return polygon.intersects(bbox_polygon)


# =============================================================================
# Cloud mask
# =============================================================================

def normalize_cloud_mask(cloud_data, sensor_name, nodata_mask):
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


def build_valid_mask(cloud_mask, cloud_erosion_pixels=3, edge_erosion_pixels=5,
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

    if cloud_erosion_pixels > 0 and np.any(valid_mask):
        dist = distance_transform_edt(valid_mask)
        valid_mask = dist > cloud_erosion_pixels

    if edge_erosion_pixels > 0 and np.any(valid_mask):
        dist_from_edge = distance_transform_edt(raw_valid)
        edge_zone = dist_from_edge <= edge_erosion_pixels
        valid_mask = valid_mask & (~edge_zone)

    return valid_mask


# =============================================================================
# Band reading
# =============================================================================

def read_band(band_path, scene_bucket, grid_bbox, target_H, target_W):
    """Read a single band from MinIO COG with bilinear resampling, convert to uint8."""
    full_path = f"http://{CONFIG.MINIO_IP}:{CONFIG.MINIO_PORT}/{scene_bucket}/{band_path}"
    with COGReader(full_path, options={"nodata": 0}) as reader:
        data_part = reader.part(
            bbox=grid_bbox, indexes=[1],
            height=target_H, width=target_W,
            resampling_method="bilinear",
        )
        arr = data_part.data[0]
        dtype = arr.dtype

        if dtype == np.uint8:
            return arr
        if dtype == np.uint16:
            f_arr = arr.astype(np.float32)
            np.multiply(f_arr, 0.00389099, out=f_arr)  # 255/65535
            return f_arr.astype(np.uint8)
        if np.issubdtype(dtype, np.floating):
            d_min, d_max = np.min(arr), np.max(arr)
            if d_min >= 0 and d_max <= 255:
                return arr.astype(np.uint8)
            if d_min >= 0 and d_max <= 65535:
                np.multiply(arr, 0.00389099, out=arr)
                return arr.astype(np.uint8)
            if d_max > d_min:
                scale = 255.0 / (d_max - d_min)
                np.subtract(arr, d_min, out=arr)
                np.multiply(arr, scale, out=arr)
                return arr.astype(np.uint8)
            return np.zeros_like(arr, dtype=np.uint8)

        return arr.astype(np.uint8)


# =============================================================================
# Greedy fill loop
# =============================================================================

def greedy_fill(canvas, is_filled, scene_list, scene_band_paths, grid_bbox,
                target_H, target_W, target_bands, minio_endpoint,
                cloud_erosion_pixels, edge_erosion_pixels, small_cloud_threshold,
                round_label):
    """Greedy best-first fill for a sorted list of scenes. Returns scenes used count."""
    scenes_used = 0

    for i, scene in enumerate(scene_list):
        if np.all(is_filled):
            break

        scene_id = scene["sceneId"]
        sensor_name = scene.get("sensorName", "")

        if not is_grid_intersected(scene, grid_bbox):
            continue

        cloud_band_path = scene.get("cloudPath")
        paths = scene_band_paths.get(scene_id)
        if not paths:
            continue

        nodata = scene.get('noData', 0)
        binary_mask = None

        # Step 1: Prefer cloud mask; fallback to nodata mask when unavailable
        if cloud_band_path:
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
                binary_mask = normalize_cloud_mask(cloud_data, sensor_name, nodata_mask)
            except Exception as e:
                print(
                    f"[NoCloud] Failed to read cloud mask for {scene_id}: {e}; fallback to nodata mask.",
                    flush=True,
                )
        else:
            print(f"[NoCloud] Scene {scene_id} has no cloudPath; fallback to nodata mask.", flush=True)

        if binary_mask is None:
            fallback_band_path = next((p for p in paths.values() if p), None)
            if not fallback_band_path:
                print(f"[NoCloud] No fallback band for {scene_id}.", flush=True)
                continue
            fallback_full_path = f"{minio_endpoint}/{scene['bucket']}/{fallback_band_path}"
            try:
                with COGReader(fallback_full_path, options={"nodata": int(nodata)}) as reader:
                    fallback_part = reader.part(
                        bbox=grid_bbox, indexes=[1],
                        height=target_H, width=target_W,
                        resampling_method="nearest",
                    )
                    fallback_data = fallback_part.data[0]
                    fallback_mask = fallback_part.mask.astype(np.bool_, copy=False)
                np.not_equal(fallback_data, 0, out=fallback_mask, where=fallback_mask)
                binary_mask = fallback_mask.astype(np.uint8, copy=False)
            except Exception as e:
                print(f"[NoCloud] Failed fallback mask read for {scene_id}: {e}", flush=True)
                continue

        if not np.any(binary_mask == 1):
            continue

        # Step 2: Three-layer mask post-processing
        valid_mask = build_valid_mask(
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
        band_paths_list = list(paths.values())
        actual_bands = min(len(band_paths_list), target_bands)
        for b in range(actual_bands):
            bp = band_paths_list[b]
            if bp is None:
                continue
            try:
                band_data = read_band(bp, scene["bucket"], grid_bbox, target_H, target_W)
                canvas[b][new_pixels] = band_data[new_pixels]
                del band_data
            except Exception as e:
                print(f"[NoCloud] Failed to read band {b} for {scene_id}: {e}", flush=True)

        is_filled |= new_pixels
        scenes_used += 1

    return scenes_used


# =============================================================================
# Grid subdivision
# =============================================================================

def subdivide_grid_if_needed(grid_bbox, resolution_km, target_max_km=5):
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
