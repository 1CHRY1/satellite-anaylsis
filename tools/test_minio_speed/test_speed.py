import time
import os
import uuid
from minio import Minio

# ================= 配置区域 =================

# 1. 旧 MinIO 集群配置 (注意：endpoint 不要加 http://)
# OLD_MINIO_CONF = {
#     'endpoint': '223.2.34.8:30900', 
#     'access_key': 'minioadmin',
#     'secret_key': 'minioadmin',
#     'secure': False  # 如果是 https 则改为 True
# }

# 2. 新 MinIO 集群配置
NEW_MINIO_CONF = {
    'endpoint': '172.32.3.224:9100', 
    'access_key': 'OGMS',
    'secret_key': 'ogms250410',
    'secure': False
}

# 3. 测试参数配置
TEST_BUCKET = 'images'             # 测试用的桶名
FILE_SIZE_MB = 500                  # 💡 建议：既然测大文件，建议改成 50 或更高（比如 500）
TEST_COUNT = 5                     # 💡 建议：文件变大后，测试次数可以改小点（比如 5~10次），免得跑太久

LOCAL_UPLOAD_FILE = 'local_upload_test.dat'
LOCAL_DOWNLOAD_FILE = 'local_download_test.dat'

# ============================================

def get_minio_client(conf):
    """初始化 Minio 客户端"""
    return Minio(
        endpoint=conf['endpoint'],
        access_key=conf['access_key'],
        secret_key=conf['secret_key'],
        secure=conf['secure']
    )

def setup_bucket(client):
    """确保测试桶存在"""
    if not client.bucket_exists(TEST_BUCKET):
        print(f"桶 {TEST_BUCKET} 不存在，正在创建...")
        client.make_bucket(TEST_BUCKET)

def generate_local_file(file_path, size_mb):
    """在本地磁盘生成物理测试文件（使用随机数据，防止底层网络压缩影响真实测速）"""
    print(f"正在本地生成 {size_mb}MB 的物理测试文件...")
    chunk_size = 1024 * 1024 # 1MB
    with open(file_path, 'wb') as f:
        for _ in range(int(size_mb)):
            f.write(os.urandom(chunk_size))
        # 处理可能的小数 MB 情况 (例如 0.5 MB)
        remainder = int((size_mb - int(size_mb)) * 1024 * 1024)
        if remainder > 0:
            f.write(os.urandom(remainder))
    print("本地文件生成完毕。")

def run_benchmark(cluster_name, client):
    print(f"\n[{cluster_name}] 开始物理磁盘与网络性能测试...")
    setup_bucket(client)
    
    test_keys = [f"test_file_{uuid.uuid4().hex}.dat" for _ in range(TEST_COUNT)]
    
    # --- 1. 测试写入 (入库) ---
    print(f"  -> 测试入库 (fput_object): {TEST_COUNT} 个 {FILE_SIZE_MB}MB 文件...")
    write_start_time = time.time()
    for key in test_keys:
        # fput_object 能够自动处理大文件分片 (Multipart) 上传
        client.fput_object(
            bucket_name=TEST_BUCKET,
            object_name=key,
            file_path=LOCAL_UPLOAD_FILE
        )
    write_end_time = time.time()
    
    write_total_time = write_end_time - write_start_time
    write_throughput = (FILE_SIZE_MB * TEST_COUNT) / write_total_time
    write_avg_latency = (write_total_time / TEST_COUNT) * 1000
    
    # --- 2. 测试读取 (抓数据) ---
    print(f"  -> 测试抓取 (fget_object): {TEST_COUNT} 个 {FILE_SIZE_MB}MB 文件...")
    read_start_time = time.time()
    for key in test_keys:
        # fget_object 模拟真实的边下载边落盘机制
        client.fget_object(
            bucket_name=TEST_BUCKET,
            object_name=key,
            file_path=LOCAL_DOWNLOAD_FILE
        )
    read_end_time = time.time()
    
    read_total_time = read_end_time - read_start_time
    read_throughput = (FILE_SIZE_MB * TEST_COUNT) / read_total_time
    read_avg_latency = (read_total_time / TEST_COUNT) * 1000
    
    # --- 3. 清理远端测试数据 ---
    print("  -> 清理远端测试数据...")
    for key in test_keys:
        client.remove_object(TEST_BUCKET, key)
        
    # --- 4. 打印报告 ---
    print(f"\n{'='*10} {cluster_name} 测试报告 {'='*10}")
    print(f"【入库速度 (Write)】: {write_throughput:.2f} MB/s (单文件均耗时: {write_avg_latency:.2f} ms)")
    print(f"【抓取速度 (Read) 】: {read_throughput:.2f} MB/s (单文件均耗时: {read_avg_latency:.2f} ms)")
    print(f"总耗时: {write_total_time + read_total_time:.2f} 秒\n")

if __name__ == '__main__':
    # 1. 运行前先在本地生成一个真实的物理测试文件
    generate_local_file(LOCAL_UPLOAD_FILE, FILE_SIZE_MB)
    
    try:
        # old_client = get_minio_client(OLD_MINIO_CONF)
        new_client = get_minio_client(NEW_MINIO_CONF)
        
        # run_benchmark("旧库 (Old MinIO)", old_client)
        run_benchmark("新库 (New MinIO)", new_client)
        
    finally:
        # 2. 测试结束后，清理本地生成的物理测试文件
        if os.path.exists(LOCAL_UPLOAD_FILE):
            os.remove(LOCAL_UPLOAD_FILE)
        if os.path.exists(LOCAL_DOWNLOAD_FILE):
            os.remove(LOCAL_DOWNLOAD_FILE)