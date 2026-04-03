from datetime import datetime, timezone

from dataProcessing.config import current_config as CONFIG


def _build_db_uri() -> str:
    host = getattr(CONFIG, "PGSTAC_HOST", "223.2.36.63")
    port = getattr(CONFIG, "PGSTAC_PORT", 5433)
    db = getattr(CONFIG, "PGSTAC_DB", "mosaic")
    user = getattr(CONFIG, "PGSTAC_USER", "postgres")
    pwd = getattr(CONFIG, "PGSTAC_PWD", "123456")
    return f"postgresql://{user}:{pwd}@{host}:{port}/{db}"


def ingest_to_pgstac(task_id, upload_results):
    """
    将处理结果批量注入 pgSTAC 数据库。
    """
    if not upload_results:
        print("No results to ingest.", flush=True)
        return {"status": "skipped", "message": "No results"}

    try:
        # lazy import：避免未安装依赖时在模块导入阶段直接崩溃
        from pypgstac.db import PgstacDB
        from pypgstac.load import Loader, Methods
    except Exception as e:
        print(f"Skip pgSTAC ingest, dependency not ready: {e}", flush=True)
        return {"status": "skipped", "message": str(e)}

    db_uri = _build_db_uri()
    now_iso = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")

    try:
        db = PgstacDB(dsn=db_uri)
        loader = Loader(db)
        collection_id = str(task_id)

        all_bboxes = [r["bbox"] for r in upload_results if "bbox" in r]
        if all_bboxes:
            min_x = min(b[0] for b in all_bboxes)
            min_y = min(b[1] for b in all_bboxes)
            max_x = max(b[2] for b in all_bboxes)
            max_y = max(b[3] for b in all_bboxes)
            overall_bbox = [min_x, min_y, max_x, max_y]
        else:
            overall_bbox = [-180, -90, 180, 90]

        collection_json = {
            "id": collection_id,
            "type": "Collection",
            "stac_version": "0.9.9",
            "description": f"Cloud-free composite results for task {task_id}",
            "license": "proprietary",
            "extent": {
                "spatial": {"bbox": [overall_bbox]},
                "temporal": {"interval": [[now_iso, None]]},
            },
            "links": [],
        }
        loader.load_collections([collection_json], insert_mode=Methods.insert)

        stac_items = []
        for res in upload_results:
            item_id = f"{collection_id}_{res['gridLabel']}"
            item_json = {
                "id": item_id,
                "type": "Feature",
                "stac_version": "0.9.9",
                "collection": collection_id,
                "geometry": res["geometry"],
                "bbox": res["bbox"],
                "properties": {
                    "datetime": now_iso,
                    "task_id": task_id,
                    "grid_label": res["gridLabel"],
                },
                "assets": {
                    "visual": {
                        "href": f"http://{CONFIG.MINIO_IP}:{CONFIG.MINIO_PORT}/{res['bucket']}/{res['tifPath']}",
                        "type": "image/tiff; application=geotiff; profile=cloud-optimized",
                        "roles": ["visual", "data"],
                        "title": "Cloud-free Composite",
                    }
                },
            }
            stac_items.append(item_json)

        loader.load_items(stac_items, insert_mode=Methods.insert)
        print(
            f"Successfully ingested {len(stac_items)} items into pgSTAC Collection: {collection_id}",
            flush=True,
        )
        return {"status": "success", "collection": collection_id, "count": len(stac_items)}

    except Exception as e:
        print(f"FATAL: pgSTAC Ingestion Failed - {str(e)}", flush=True)
        return {"status": "error", "message": str(e)}
