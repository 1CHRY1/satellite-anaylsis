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

class calc_uhi_binary(Task):
    def run(self):
        args_dict = self.args[0] if self.args else {}
        b4_path = args_dict.get('b4_path')
        b5_path = args_dict.get('b5_path')
        t10_path = args_dict.get('t10_path')
        bbox = args_dict.get('bounding_box') # [minx, miny, maxx, maxy]
        
        if not all([b4_path, b5_path, t10_path, bbox]):
            return TaskResult.error("Missing required parameters")
            
        minio_ep = f"http://{CONFIG.MINIO_IP}:{CONFIG.MINIO_PORT}"
        def format_path(p):
            return minio_ep + "/" + p if not p.startswith("http") else p
            
        b4_path = format_path(b4_path)
        b5_path = format_path(b5_path)
        t10_path = format_path(t10_path)
            
        base_temp_dir = getattr(CONFIG, 'TEMP_OUTPUT_DIR', '/usr/resource/temp')
        uhi_dir = os.path.join(base_temp_dir, 'uhi_results')
        os.makedirs(uhi_dir, exist_ok=True)
        
        import re
        date_match = re.search(r'(20\d{6})', b4_path)
        date_str = date_match.group(1) if date_match else datetime.now().strftime("%Y%m%d")
        
        sid = uuid.uuid4().hex[:8]
        cb4 = os.path.join(uhi_dir, f'b4_{sid}.tif')
        cb5 = os.path.join(uhi_dir, f'b5_{sid}.tif')
        ct10 = os.path.join(uhi_dir, f't10_{sid}.tif')
        
        ondvi = os.path.join(uhi_dir, f'ndvi_{sid}.tif')
        oemi = os.path.join(uhi_dir, f'emi_{sid}.tif')
        otrans = os.path.join(uhi_dir, f'trans_{sid}.tif')
        oc = os.path.join(uhi_dir, f'c_{sid}.tif')
        od = os.path.join(uhi_dir, f'd_{sid}.tif')
        olstk = os.path.join(uhi_dir, f'lst_k_{sid}.tif')
        olstc = os.path.join(uhi_dir, f'lst_c_{sid}.tif')
        ouhi = os.path.join(uhi_dir, f'uhi_{date_str}.tif')
        
        temps = [cb4, cb5, ct10, ondvi, oemi, otrans, oc, od, olstk, olstc, ouhi]
        
        try:
            _, _ = crop_minio_cog(b4_path, bbox, cb4)
            _, _ = crop_minio_cog(b5_path, bbox, cb5)
            _, bounds = crop_minio_cog(t10_path, bbox, ct10)
            
            algorithms.calc_ndvi(cb4, cb5, ondvi)
            algorithms.calc_emissivity(ondvi, oemi)
            algorithms.calc_transmittance(cb4, otrans, tau_value=0.92)
            algorithms.calc_mid_params(oemi, otrans, oc, od)
            algorithms.calc_lst(ct10, oc, od, olstk)
            algorithms.convert_lst_unit(olstk, olstc)
            algorithms.reclassify_uhi(olstc, ouhi)
            
            cog_path = convert_tif2cog(ouhi, out_dir=uhi_dir)
            
            for p in temps:
                if p != cog_path and os.path.exists(p):
                    try: os.remove(p)
                    except: pass
            
            relative_path = os.path.relpath(cog_path, start=base_temp_dir).replace('\\', '/')
            
            return json.dumps({
                "status": 1,
                "message": "success",
                "data": {
                    "cog_path": relative_path,
                    "bounds": bounds,
                    "local_tmp_path": cog_path
                }
            })
            
        except Exception as e:
            return TaskResult.error(f"UHI Binary calculation failed: {str(e)}")
