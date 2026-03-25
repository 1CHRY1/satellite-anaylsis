import os
import uuid
import json
from datetime import datetime

from dataProcessing.model.task import Task
from dataProcessing.app.resTemplate import TaskResult
from dataProcessing.model.methlib.uhi import algorithms
from dataProcessing.config import current_config as CONFIG
from dataProcessing.Utils.tifUtils import convert_tif2cog
from dataProcessing.model.uhi.utils import crop_minio_cog

class calc_uhi_ndvi(Task):
    def run(self):
        args_dict = self.args[0] if self.args else {}
        b4_path = args_dict.get('b4_path')
        b5_path = args_dict.get('b5_path')
        bbox = args_dict.get('bounding_box') # [minx, miny, maxx, maxy]
        
        if not all([b4_path, b5_path, bbox]):
            return TaskResult.error("Missing required parameters: b4_path, b5_path, bounding_box")
            
        # Construct full MinIO URLs if needed
        minio_ep = f"http://{CONFIG.MINIO_IP}:{CONFIG.MINIO_PORT}"
        if not b4_path.startswith("http"):
            b4_path = minio_ep + "/" + b4_path
        if not b5_path.startswith("http"):
            b5_path = minio_ep + "/" + b5_path
            
        # Create temp output directory inside modelServer/temp/uhi_results
        base_temp_dir = getattr(CONFIG, 'TEMP_OUTPUT_DIR', '/usr/resource/temp')
        uhi_dir = os.path.join(base_temp_dir, 'ndvi_results')
        os.makedirs(uhi_dir, exist_ok=True)
        
        import re
        date_match = re.search(r'(20\d{6})', b4_path)
        date_str = date_match.group(1) if date_match else datetime.now().strftime("%Y%m%d")
        
        session_id = uuid.uuid4().hex[:8]
        crop_b4 = os.path.join(uhi_dir, f'b4_{session_id}.tif')
        crop_b5 = os.path.join(uhi_dir, f'b5_{session_id}.tif')
        out_ndvi = os.path.join(uhi_dir, f'ndvi_{date_str}.tif')
        
        try:
            # Crop
            _, _ = crop_minio_cog(b4_path, bbox, crop_b4)
            _, bounds = crop_minio_cog(b5_path, bbox, crop_b5)
            
            # Calculate NDVI
            algorithms.calc_ndvi(crop_b4, crop_b5, out_ndvi)
            
            # Convert to COG
            cog_path = convert_tif2cog(out_ndvi, out_dir=uhi_dir)
            
            # Cleanup intermediate non-COG
            if os.path.exists(crop_b4): os.remove(crop_b4)
            if os.path.exists(crop_b5): os.remove(crop_b5)
            if out_ndvi != cog_path and os.path.exists(out_ndvi): os.remove(out_ndvi)
            
            relative_path = os.path.relpath(cog_path, start=base_temp_dir).replace('\\', '/')
            
            result_data = {
                "cog_path": relative_path,
                "bounds": bounds,
                "local_tmp_path": cog_path
            }
            
            return json.dumps({
                "status": 1,
                "message": "success",
                "data": result_data
            })
            
        except Exception as e:
            return TaskResult.error(f"UHI NDVI calculation failed: {str(e)}")
