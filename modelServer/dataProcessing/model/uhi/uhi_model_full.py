import os
import json
import uuid
from datetime import datetime
from dataProcessing.model.task import Task
from dataProcessing.app.resTemplate import TaskResult
from dataProcessing.model.methlib.uhi import algorithms
from dataProcessing.config import current_config as CONFIG

class UhiModelFull(Task):
    """
    全链路城市热岛计算执行模型 (单窗算法)
    包含从 NDVI 到 UHI 二值化的全流程
    """
    
    def run(self):
        print(f"[{datetime.now()}] UhiModelFull START - TaskID: {self.task_id}")
        
        args_dict = self.args[0] if self.args else {}
        b4_path = args_dict.get('b4_path')
        b5_path = args_dict.get('b5_path')
        t10_path = args_dict.get('t10_path')
        
        if not all([b4_path, b5_path, t10_path]):
            return TaskResult.error("Missing required input bands: b4_path, b5_path, t10_path")
            
        print(f"Inputs: B4={b4_path}, B5={b5_path}, T10={t10_path}")
        
        # 准备工作目录 (临时目录或 MinIO 挂载路径)
        # 这里假设在临时目录下生成，生产环境应结合具体文件策略管理
        work_dir = os.path.join(CONFIG.TEMP_DIR if hasattr(CONFIG, 'TEMP_DIR') else '/tmp', f'uhi_{uuid.uuid4().hex[:8]}')
        os.makedirs(work_dir, exist_ok=True)
        
        try:
            # 1. NDVI 计算
            ndvi_out = os.path.join(work_dir, 'ndvi.tif')
            print(f"[{datetime.now()}] 正在计算 NDVI...")
            algorithms.calc_ndvi(b4_path, b5_path, ndvi_out)
            
            # 2. 地表发射率
            emi_out = os.path.join(work_dir, 'emissivity.tif')
            print(f"[{datetime.now()}] 正在计算 地表发射率...")
            algorithms.calc_emissivity(ndvi_out, emi_out)
            
            # 3. 大气透过率
            trans_out = os.path.join(work_dir, 'transmittance.tif')
            print(f"[{datetime.now()}] 正在计算 大气透过率...")
            algorithms.calc_transmittance(b4_path, trans_out, tau_value=0.92)
            
            # 4. 中间参数 C & D
            c_out = os.path.join(work_dir, 'param_c.tif')
            d_out = os.path.join(work_dir, 'param_d.tif')
            print(f"[{datetime.now()}] 正在计算 算法中间参数 C/D...")
            algorithms.calc_mid_params(emi_out, trans_out, c_out, d_out)
            
            # 5. 单窗算法LST反演 (K)
            lst_k_out = os.path.join(work_dir, 'lst_k.tif')
            print(f"[{datetime.now()}] 正在执行 单窗算法LST反演 (开尔文)...")
            algorithms.calc_lst(t10_path, c_out, d_out, lst_k_out)
            
            # 6. 单位转换 (℃)
            lst_c_out = os.path.join(work_dir, 'lst_c.tif')
            print(f"[{datetime.now()}] 正在进行 LST 单位转换 (摄氏度)...")
            algorithms.convert_lst_unit(lst_k_out, lst_c_out)
            
            # 7. UHI重分类
            uhi_out = os.path.join(work_dir, 'uhi_binary.tif')
            print(f"[{datetime.now()}] 正在进行 城市热岛重分类...")
            algorithms.reclassify_uhi(lst_c_out, uhi_out)
            
            # TODO: 这里可以将 uhi_out 上传到 MinIO，为了演示，直接返回路径
            bucket = args_dict.get('bucket', 'satellite-analysis')
            path = f"uhi_results/{os.path.basename(uhi_out)}"
            
            result_data = {
                "bucket": bucket,
                "path": path, # 在实际业务中，需要 uploadLocalFile
                "local_tmp_path": uhi_out
            }
            
            return json.dumps({
                "status": 1,
                "message": "success",
                "data": result_data
            })
            
        except Exception as e:
            print(f"UhiModelFull ERROR: {e}")
            return TaskResult.error(f"UHI calculation failed: {str(e)}")
