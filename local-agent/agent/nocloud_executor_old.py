"""
Cloud-free mosaic executor — OLD version.
Original algorithm: sort by resolution only, sensor-specific cloud bit detection, no mask post-processing.
"""
import gc
import math

import numpy as np
from rasterio.io import MemoryFile
from rasterio.transform import from_bounds
from rasterio.warp import transform_bounds
from rio_tiler.io import COGReader
from shapely.geometry import shape, box


def _process_grid_old(grid_bbox, grid_label, scenes, scene_band_paths,
                      minio_endpoint, minio_config, temp_bucket, task_id):
    """Process a single grid tile for cloud-free compositing. (OLD version)"""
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
            if not _is_grid_intersected_old(scene, grid_bbox):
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
                    band_temp = _read_band_old(bp, scene["bucket"], grid_bbox,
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

            _upload_mem_file_old(memfile, temp_bucket, minio_key, minio_config)

            return {
                "gridLabel": grid_label,
                "bucket": temp_bucket,
                "tifPath": minio_key,
            }

    except Exception as e:
        print(f"[NoCloud-OLD] Grid {grid_label} error: {e}")
        return None


def _is_grid_intersected_old(scene, grid_bbox):
    scene_geom = scene.get("bbox", {}).get("geometry")
    if not scene_geom:
        return False
    polygon = shape(scene_geom)
    bbox_polygon = box(*grid_bbox)
    return polygon.intersects(bbox_polygon)


def _read_band_old(band_path, scene_bucket, grid_bbox, target_H, target_W, minio_endpoint):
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


def _upload_mem_file_old(source, bucket_name, object_name, minio_config):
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
