import os
import json
import uuid
from datetime import datetime
from dataProcessing.model.task import Task
from dataProcessing.app.resTemplate import TaskResult
from dataProcessing.model.methlib.uhi import algorithms
from dataProcessing.config import current_config as CONFIG

class UhiModelIntermediate(Task):
    """
    城市热岛计算执行模型 (过程可见版)
    执行完整的 UHI 反演流程，但在返回结果中对外暴露 
    NDVI (植被指数) 和 LST_K (地表温度) 等关键前序中间步骤数据
    """
    
    def run(self):
        print(f"[{datetime.now()}] UhiModelIntermediate START - TaskID: {self.task_id}")
        
        args_dict = self.args[0] if self.args else {}
        b4_path = args_dict.get('b4_path')
        b5_path = args_dict.get('b5_path')
        t10_path = args_dict.get('t10_path')
        
        if not all([b4_path, b5_path, t10_path]):
            return TaskResult.error("Missing required input bands: b4_path, b5_path, t10_path")
            
        print(f"Inputs: B4={b4_path}, B5={b5_path}, T10={t10_path}")
        
        
        work_dir = os.path.join(CONFIG.TEMP_DIR if hasattr(CONFIG, 'TEMP_DIR') else '/tmp', f'uhi_intermediate_{uuid.uuid4().hex[:8]}')
        os.makedirs(work_dir, exist_ok=True)
        
        try:
            # 1. NDVI 计算 <- 需要暴露
            ndvi_out = os.path.join(work_dir, 'ndvi.tif')
            algorithms.calc_ndvi(b4_path, b5_path, ndvi_out)
            
            # 2. 地表发射率
            emi_out = os.path.join(work_dir, 'emissivity.tif')
            algorithms.calc_emissivity(ndvi_out, emi_out)
            
            # 3. 大气透过率
            trans_out = os.path.join(work_dir, 'transmittance.tif')
            algorithms.calc_transmittance(b4_path, trans_out, tau_value=0.92)
            
            # 4. 中间参数 C & D
            c_out = os.path.join(work_dir, 'param_c.tif')
            d_out = os.path.join(work_dir, 'param_d.tif')
            algorithms.calc_mid_params(emi_out, trans_out, c_out, d_out)
            
            # 5. 单窗算法LST反演 (K) <- 需要暴露
            lst_k_out = os.path.join(work_dir, 'lst_k.tif')
            algorithms.calc_lst(t10_path, c_out, d_out, lst_k_out)
            
            # 6. 单位转换 (℃)
            lst_c_out = os.path.join(work_dir, 'lst_c.tif')
            algorithms.convert_lst_unit(lst_k_out, lst_c_out)
            
            # 7. UHI重分类
            uhi_out = os.path.join(work_dir, 'uhi_binary.tif')
            algorithms.reclassify_uhi(lst_c_out, uhi_out)
            
            bucket = args_dict.get('bucket', 'satellite-analysis')
            
            # 封装多个文件路径返回
            result_data = {
                "bucket": bucket,
                "workflow_steps": {
                    "step_ndvi": {
                        "path": f"uhi_results/{os.path.basename(ndvi_out)}",
                        "local_tmp_path": ndvi_out
                    },
                    "step_lst": {
                        "path": f"uhi_results/{os.path.basename(lst_k_out)}",
                        "local_tmp_path": lst_k_out
                    },
                    "final_uhi": {
                        "path": f"uhi_results/{os.path.basename(uhi_out)}",
                        "local_tmp_path": uhi_out
                    }
                }
            }
            
            return json.dumps({
                "status": 1,
                "message": "success",
                "data": result_data
            })
            
        except Exception as e:
            print(f"UhiModelIntermediate ERROR: {e}")
            return TaskResult.error(f"UHI intermediate calculation failed: {str(e)}")
