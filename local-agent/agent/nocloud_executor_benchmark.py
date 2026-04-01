"""
Benchmark executor: runs OLD and NEW cloud-free mosaic algorithms on the same
input and compares timing.

Usage: in ws_client.py, import NoCloudBenchmarkExecutor from this file instead
of NoCloudExecutor from nocloud_executor.py when you want to run benchmarks.

OLD results are discarded; NEW results are uploaded and used for MosaicJSON.
"""
import asyncio
import math
import os
import time
import traceback

import requests
from shapely.geometry import box

from nocloud_executor_old import _process_grid_old
from nocloud_executor_new import _process_grid_new


class NoCloudBenchmarkExecutor:
    def __init__(self, config, send_func):
        self.config = config
        self._send = send_func

    def _send_sync(self, msg: dict):
        loop = asyncio.new_event_loop()
        loop.run_until_complete(self._send(msg))
        loop.close()

    def execute(self, msg: dict):
        task_id = msg.get("taskId")
        params = msg.get("params", {})
        minio_config = msg.get("minioConfig", {})
        titiler_endpoint = msg.get("titilerEndpoint", "")

        # New algorithm parameters
        preferred_sensor = params.get("preferredSensor", None)
        cloud_erosion_pixels = params.get("cloudErosionPx", 3)
        edge_erosion_pixels = params.get("edgeErosionPx", 5)
        small_cloud_threshold = params.get("smallCloudThreshold", 100)

        print(f"[Benchmark] Starting task {task_id}")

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

            # Sequential benchmark: run OLD then NEW on each grid for fair comparison
            results_new = []
            benchmark_report = []
            total_time_old = 0.0
            total_time_new = 0.0

            print(f"[Benchmark] ══════════════════════════════════════════")
            print(f"[Benchmark] {total_grids} grids, {len(scenes)} scenes")
            print(f"[Benchmark] ══════════════════════════════════════════")

            for idx, (grid_bbox, grid_label) in enumerate(all_grid_bboxes):
                print(f"[Benchmark] Grid {idx+1}/{total_grids}: {grid_label}")

                # Alternate execution order to neutralize I/O cache bias:
                # odd grids: OLD first, even grids: NEW first
                old_first = (idx % 2 == 0)
                order_tag = "OLD->NEW" if old_first else "NEW->OLD"

                if old_first:
                    # --- OLD first ---
                    t0 = time.time()
                    result_old = _process_grid_old(
                        grid_bbox=grid_bbox,
                        grid_label=grid_label,
                        scenes=scenes,
                        scene_band_paths=scene_band_paths,
                        minio_endpoint=minio_endpoint,
                        minio_config=minio_config,
                        temp_bucket=temp_bucket,
                        task_id=f"{task_id}_benchmark_old",
                    )
                    elapsed_old = time.time() - t0

                    # --- NEW second ---
                    t0 = time.time()
                    result_new = _process_grid_new(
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
                    elapsed_new = time.time() - t0
                else:
                    # --- NEW first ---
                    t0 = time.time()
                    result_new = _process_grid_new(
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
                    elapsed_new = time.time() - t0

                    # --- OLD second ---
                    t0 = time.time()
                    result_old = _process_grid_old(
                        grid_bbox=grid_bbox,
                        grid_label=grid_label,
                        scenes=scenes,
                        scene_band_paths=scene_band_paths,
                        minio_endpoint=minio_endpoint,
                        minio_config=minio_config,
                        temp_bucket=temp_bucket,
                        task_id=f"{task_id}_benchmark_old",
                    )
                    elapsed_old = time.time() - t0

                total_time_old += elapsed_old
                total_time_new += elapsed_new
                speedup = elapsed_old / elapsed_new if elapsed_new > 0 else float('inf')

                entry = {
                    "grid": grid_label,
                    "order": order_tag,
                    "old_sec": round(elapsed_old, 3),
                    "new_sec": round(elapsed_new, 3),
                    "speedup": round(speedup, 2),
                    "old_ok": result_old is not None,
                    "new_ok": result_new is not None,
                }
                benchmark_report.append(entry)
                print(f"[Benchmark]   ({order_tag}) OLD={elapsed_old:.3f}s  "
                      f"NEW={elapsed_new:.3f}s  speedup={speedup:.2f}x")

                if result_new is not None:
                    results_new.append(result_new)

                # Progress
                self._send_sync({
                    "type": "nocloud_status",
                    "taskId": task_id,
                    "status": "RUNNING",
                    "progress": round((idx + 1) / total_grids, 3),
                })

            # Summary
            avg_speedup = total_time_old / total_time_new if total_time_new > 0 else float('inf')
            print(f"[Benchmark] ══════════════════════════════════════════")
            print(f"[Benchmark] SUMMARY")
            print(f"[Benchmark]   Total OLD:    {total_time_old:.3f}s")
            print(f"[Benchmark]   Total NEW:    {total_time_new:.3f}s")
            print(f"[Benchmark]   Avg speedup:  {avg_speedup:.2f}x")
            print(f"[Benchmark]   Grids:        {total_grids}")
            print(f"[Benchmark] ══════════════════════════════════════════")

            # Send benchmark report via WebSocket
            self._send_sync({
                "type": "nocloud_benchmark",
                "taskId": task_id,
                "report": {
                    "total_old_sec": round(total_time_old, 3),
                    "total_new_sec": round(total_time_new, 3),
                    "avg_speedup": round(avg_speedup, 2),
                    "grids": benchmark_report,
                },
            })

            # Use NEW results for MosaicJSON
            results_new.sort(key=lambda x: x["gridLabel"])

            mosaic_create_url = f"{titiler_endpoint}/mosaic/create"
            file_urls = [
                f"{minio_endpoint}/{item['bucket']}/{item['tifPath']}"
                for item in results_new
            ]
            mosaic_body = {
                "files": file_urls,
                "minzoom": 7,
                "maxzoom": 20,
                "max_threads": 20,
            }
            mosaic_response = requests.post(mosaic_create_url, json=mosaic_body,
                                            headers={"Content-Type": "application/json"})

            if mosaic_response.status_code != 200:
                print(f"[Benchmark] MosaicJSON error: {mosaic_response.text[:500]}")
            result_json = mosaic_response.json()

            self._send_sync({
                "type": "nocloud_complete",
                "taskId": task_id,
                "result": result_json,
            })

        except Exception as e:
            traceback.print_exc()
            self._send_sync({
                "type": "nocloud_error",
                "taskId": task_id,
                "error": str(e),
            })

    def cancel(self, task_id: str):
        pass  # Benchmark runs sequentially, no executor to cancel


# =============================================================================
# Grid subdivision (duplicated here to keep benchmark self-contained)
# =============================================================================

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
