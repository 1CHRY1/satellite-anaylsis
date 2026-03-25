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

class calc_uhi_lst(Task):
    def run(self):
        args_dict = self.args[0] if self.args else {}
        b4_path = args_dict.get('b4_path')
        b5_path = args_dict.get('b5_path')
        t10_path = args_dict.get('t10_path')
        bbox = args_dict.get('bounding_box') # [minx, miny, maxx, maxy]
        
        if not all([b4_path, b5_path, t10_path, bbox]):
            return TaskResult.error("Missing required parameters: b4_path, b5_path, t10_path, bounding_box")
            
        minio_ep = f"http://{CONFIG.MINIO_IP}:{CONFIG.MINIO_PORT}"
        def format_path(p):
            return minio_ep + "/" + p if not p.startswith("http") else p
            
        b4_path = format_path(b4_path)
        b5_path = format_path(b5_path)
        t10_path = format_path(t10_path)
            
        base_temp_dir = getattr(CONFIG, 'TEMP_OUTPUT_DIR', '/usr/resource/temp')
        uhi_dir = os.path.join(base_temp_dir, 'lst_results')
        os.makedirs(uhi_dir, exist_ok=True)
        
        import re
        date_match = re.search(r'(20\d{6})', b4_path)
        date_str = date_match.group(1) if date_match else datetime.now().strftime("%Y%m%d")
        
        session_id = uuid.uuid4().hex[:8]
        crop_b4 = os.path.join(uhi_dir, f'b4_{session_id}.tif')
        crop_b5 = os.path.join(uhi_dir, f'b5_{session_id}.tif')
        crop_t10 = os.path.join(uhi_dir, f't10_{session_id}.tif')
        
        out_ndvi = os.path.join(uhi_dir, f'ndvi_{session_id}.tif')
        out_emi = os.path.join(uhi_dir, f'emi_{session_id}.tif')
        out_trans = os.path.join(uhi_dir, f'trans_{session_id}.tif')
        out_c = os.path.join(uhi_dir, f'c_{session_id}.tif')
        out_d = os.path.join(uhi_dir, f'd_{session_id}.tif')
        out_lst_k = os.path.join(uhi_dir, f'lst_k_{session_id}.tif')
        out_lst_c = os.path.join(uhi_dir, f'lst_{date_str}.tif')
        out_lst_norm = os.path.join(uhi_dir, f'lst_norm_{date_str}.tif')
        
        temps = [crop_b4, crop_b5, crop_t10, out_ndvi, out_emi, out_trans, out_c, out_d, out_lst_k, out_lst_c, out_lst_norm]
        
        try:
            # Crop
            _, _ = crop_minio_cog(b4_path, bbox, crop_b4)
            _, _ = crop_minio_cog(b5_path, bbox, crop_b5)
            _, bounds = crop_minio_cog(t10_path, bbox, crop_t10)
            
            # Use user-requested global constants
            ta_final = 290.0
            
            # Flow
            algorithms.calc_ndvi(crop_b4, crop_b5, out_ndvi)
            algorithms.calc_emissivity(out_ndvi, out_emi)
            algorithms.calc_transmittance(crop_b4, out_trans, tau_value=0.98)
            algorithms.calc_mid_params(out_emi, out_trans, out_c, out_d)
            # a and b defaults in calc_lst match user requirements (-62.8065, 0.4338)
            algorithms.calc_lst(crop_t10, out_c, out_d, out_lst_k, Ta=ta_final)
            algorithms.convert_lst_unit(out_lst_k, out_lst_c)
            
            # Convert LST to COG
            cog_path = convert_tif2cog(out_lst_c, out_dir=uhi_dir)
            
            # Cleanup
            for p in temps:
                if p != cog_path and os.path.exists(p):
                    try: os.remove(p)
                    except: pass
            
            relative_path = os.path.relpath(cog_path, start=base_temp_dir).replace('\\', '/')
            
            result_data = {
                "cog_path": relative_path,           # standard lst
                "bounds": bounds,
                "local_tmp_path": cog_path
            }
            return json.dumps({
                "status": 1,
                "message": "success",
                "data": result_data
            })
            
        except Exception as e:
            return TaskResult.error(f"UHI LST calculation failed: {str(e)}")
