from pypgstac.db import PgstacDB
from pypgstac.load import Loader, Methods
from datetime import datetime, timezone
# pip install pypgstac==0.9.9
# pip install psycopg
from dataProcessing.config import current_config as CONFIG
# pip install pypgstac==0.9.9 psycopg psycopg_pool


def ingest_to_pgstac(task_id, upload_results):
    """
    将处理结果批量注入 pgSTAC 数据库
    :param task_id: 任务ID，将作为 Collection ID
    :param upload_results: process_grid 返回的结果列表
    """
    if not upload_results:
        print("No results to ingest.", flush=True)
        return {"status": "skipped", "message": "No results"}

    # 1. 准备数据库连接
    # 建议从你的 CONFIG 类中读取
    db_uri = f"postgresql://{CONFIG.PGSTAC_USER}:{CONFIG.PGSTAC_PWD}@{CONFIG.PGSTAC_HOST}:{CONFIG.PGSTAC_PORT}/{CONFIG.PGSTAC_DB}"

    try:
        db = PgstacDB(dsn=db_uri)
        loader = Loader(db)
        collection_id = str(task_id)

        # 2. 计算整个 Collection 的 Extent (根据所有 item 的 bbox 取并集)
        all_bboxes = [r['bbox'] for r in upload_results if 'bbox' in r]
        if all_bboxes:
            min_x = min(b[0] for b in all_bboxes)
            min_y = min(b[1] for b in all_bboxes)
            max_x = max(b[2] for b in all_bboxes)
            max_y = max(b[3] for b in all_bboxes)
            overall_bbox = [min_x, min_y, max_x, max_y]
        else:
            overall_bbox = [-180, -90, 180, 90]

        # 3. 创建或更新 Collection
        collection_json = {
            "id": collection_id,
            "type": "Collection",
            "stac_version": "0.9.9",
            "description": f"Cloud-free composite results for task {task_id}",
            "license": "proprietary",
            "extent": {
                "spatial": {"bbox": [overall_bbox]},
                "temporal": {"interval": [[datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"), None]]}
            },
            "links": []
        }
        loader.load_collections([collection_json], insert_mode=Methods.insert)

        # 4. 构造 STAC Items
        stac_items = []
        for res in upload_results:
            # 每一个分块就是一个 Item
            item_id = f"{collection_id}_{res['gridLabel']}"
            item_json = {
                "id": item_id,
                "type": "Feature",
                "stac_version": "0.9.9",
                "collection": collection_id,
                "geometry": res['geometry'],
                "bbox": res['bbox'],
                "properties": {
                    "datetime": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
                    "task_id": task_id,
                    "grid_label": res['gridLabel']
                },
                "assets": {
                    "visual": {
                        "href": f"http://{CONFIG.MINIO_IP}:{CONFIG.MINIO_PORT}/{res['bucket']}/{res['tifPath']}",
                        "type": "image/tiff; application=geotiff; profile=cloud-optimized",
                        "roles": ["visual", "data"],
                        "title": "Cloud-free Composite"
                    }
                }
            }
            stac_items.append(item_json)

        # 5. 执行批量入库 (使用 upsert 模式，防止重复执行报错)
        loader.load_items(stac_items, insert_mode=Methods.insert)

        print(f"Successfully ingested {len(stac_items)} items into pgSTAC Collection: {collection_id}", flush=True)
        return {"status": "success", "collection": collection_id, "count": len(stac_items)}

    except Exception as e:
        print(f"FATAL: pgSTAC Ingestion Failed - {str(e)}", flush=True)
        return {"status": "error", "message": str(e)}