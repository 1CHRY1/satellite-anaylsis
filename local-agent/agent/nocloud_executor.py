"""
Cloud-free mosaic executor for local agent.
Adapted from modelServer/dataProcessing/model/cloud/calc_no_cloud.py
with Ray replaced by concurrent.futures.ProcessPoolExecutor.
"""
import asyncio
import gc
import json
import math
import os
import time
import traceback
from concurrent.futures import ProcessPoolExecutor, as_completed

import numpy as np
import requests
import rasterio
from minio import Minio
from rasterio.io import MemoryFile
from rasterio.transform import from_bounds
from rasterio.warp import transform_bounds
from rio_tiler.io import COGReader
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

        print(f"[NoCloud] Starting task {task_id}")

        try:
            tiles = params.get("tiles", [])
            resolution = params.get("resolution", 1)
            scenes = params.get("scenes", [])
            band_list = params.get("bandList", ["Red", "Green", "Blue"])

            # Ensure endpoint has scheme but avoid double http://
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

            # Generate MosaicJSON via customized TiTiler (has /mosaic/create route)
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


# ---- Standalone functions for ProcessPoolExecutor (must be picklable) ----

def _process_grid(grid_bbox, grid_label, scenes, scene_band_paths,
                  minio_endpoint, minio_config, temp_bucket, task_id):
    """Process a single grid tile for cloud-free compositing."""
    try:
        target_H = None
        target_W = None
        img = None
        need_fill_mask = None
        first_shape_set = False
        filled_ratio = 0.0

        sorted_scenes = sorted(
            scenes,
            key=lambda s: float(s["resolution"].replace("m", "")),
            reverse=False,
        )

        for scene in sorted_scenes:
            nodata = scene.get("noData", 0)
            if not _is_grid_intersected(scene, grid_bbox):
                continue

            cloud_band_path = scene.get("cloudPath")
            scene_id = scene["sceneId"]
            paths = scene_band_paths.get(scene_id)
            if not paths:
                continue

            first_band_path = next(iter(paths.values()))
            full_path = f"{minio_endpoint}/{scene['bucket']}/{first_band_path}"

            if not cloud_band_path:
                # No cloud mask — assume all valid, only check nodata
                with COGReader(full_path, options={"nodata": int(nodata)}) as reader:
                    if not first_shape_set:
                        temp = reader.part(bbox=grid_bbox, dst_crs="EPSG:3857", indexes=[1])
                        target_H, target_W = temp.data[0].shape
                        img = np.zeros((3, target_H, target_W), dtype=np.uint8)
                        need_fill_mask = np.ones((target_H, target_W), dtype=bool)
                        first_shape_set = True

                    current = reader.part(bbox=grid_bbox, dst_crs="EPSG:3857",
                                         indexes=[1], height=target_H, width=target_W)
                    current_data = current.data[0]
                    nodata_mask = current.mask

                valid_mask = nodata_mask.astype(np.bool_, copy=False)
                np.not_equal(current_data, 0, out=valid_mask, where=valid_mask)
            else:
                # Has cloud mask — apply sensor-specific cloud detection
                with COGReader(full_path, options={"nodata": int(nodata)}) as ctx:
                    if not first_shape_set:
                        temp = ctx.part(bbox=grid_bbox, dst_crs="EPSG:3857", indexes=[1])
                        target_H, target_W = temp.data[0].shape
                        img = np.zeros((3, target_H, target_W), dtype=np.uint8)
                        need_fill_mask = np.ones((target_H, target_W), dtype=bool)
                        first_shape_set = True

                    img_data = ctx.part(bbox=grid_bbox, dst_crs="EPSG:3857",
                                       indexes=[1], height=target_H, width=target_W)
                    image_data = img_data.data[0]
                    nodata_mask = img_data.mask

                sensor_name = scene.get("sensorName", "")
                if "Landsat" in sensor_name or "Landset" in sensor_name:
                    cloud_mask = (image_data & (1 << 3)) > 0
                elif "MODIS" in sensor_name:
                    cloud_state = image_data & 0b11
                    cloud_mask = (cloud_state == 0) | (cloud_state == 1)
                elif "GF" in sensor_name:
                    cloud_mask = image_data == 2
                else:
                    continue

                valid_mask = nodata_mask.astype(np.bool_, copy=False)
                valid_mask &= ~cloud_mask
                np.not_equal(image_data, 0, out=valid_mask, where=valid_mask)

            fill_mask = valid_mask
            fill_mask &= need_fill_mask

            if np.any(fill_mask):
                band_paths = list(paths.values())
                for i, bp in enumerate(band_paths[:3]):
                    band_temp = _read_band(bp, scene["bucket"], grid_bbox,
                                           target_H, target_W, minio_endpoint)
                    np.copyto(img[i], band_temp, where=fill_mask)
                    del band_temp

                np.putmask(need_fill_mask, fill_mask, False)
                filled_ratio = 1.0 - (np.count_nonzero(need_fill_mask) / need_fill_mask.size)

            if not np.any(need_fill_mask) or filled_ratio > 0.995:
                break

        gc.collect()

        if img is None:
            return None

        # Write COG to MinIO
        grid_bbox_3857 = transform_bounds("EPSG:4326", "EPSG:3857", *grid_bbox)
        transform = from_bounds(*grid_bbox_3857, img.shape[2], img.shape[1])

        with MemoryFile() as memfile:
            with memfile.open(
                driver="COG",
                height=img.shape[1],
                width=img.shape[2],
                count=3,
                dtype=np.uint8,
                nodata=0,
                crs="EPSG:3857",
                transform=transform,
                BIGTIFF="YES",
                NUM_THREADS="1",
                BLOCKSIZE=512,
                COMPRESS="ZSTD",
                OVERVIEWS="AUTO",
                OVERVIEW_RESAMPLING="NEAREST",
            ) as dst:
                dst.write(img)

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
        return None


def _is_grid_intersected(scene, grid_bbox):
    scene_geom = scene.get("bbox", {}).get("geometry")
    if not scene_geom:
        return False
    polygon = shape(scene_geom)
    bbox_polygon = box(*grid_bbox)
    return polygon.intersects(bbox_polygon)


def _read_band(band_path, scene_bucket, grid_bbox, target_H, target_W, minio_endpoint):
    full_path = f"{minio_endpoint}/{scene_bucket}/{band_path}"
    with COGReader(full_path, options={"nodata": 0}) as reader:
        data_part = reader.part(bbox=grid_bbox, indexes=[1], height=target_H, width=target_W)
        arr = data_part.data[0]
        dtype = arr.dtype

        if dtype == np.uint8:
            return arr
        if dtype == np.uint16:
            f_arr = arr.astype(np.float32)
            np.multiply(f_arr, 0.00389099, out=f_arr)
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


def _upload_mem_file(source, bucket_name, object_name, minio_config):
    # Minio client expects host:port without scheme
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
