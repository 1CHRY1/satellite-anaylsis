import argparse
import time
import logging
import sys
import os
import urllib3
from urllib3.util.retry import Retry
from minio import Minio
from minio.error import S3Error

# ==========================================
# 🛑 MinIO 配置信息
# ==========================================
SRC_ENDPOINT = "172.31.13.42:9000"
SRC_ACCESS_KEY = "OGMS"
SRC_SECRET_KEY = "ogms250410"
SRC_SECURE = False

DEST_ENDPOINT = "172.32.3.224:9100"
DEST_ACCESS_KEY = "OGMS"
DEST_SECRET_KEY = "ogms250410"
DEST_SECURE = False
# ==========================================

# 临时文件存放路径 (利用容器内部的临时目录，保证单线程下不会冲突)
TEMP_FILE_PATH = "/tmp/minio_migration_cache.tmp"

def get_robust_http_client():
    """创建一个自带超时限制和 503 自动退避机制的 HTTP 客户端"""
    retry_strategy = Retry(
        total=5,  # 遇到 503 等状态码时，底层自动重试 5 次
        backoff_factor=2,  # 退避时间: 2s, 4s, 8s, 16s... 防止轰炸服务器
        status_forcelist=[429, 500, 502, 503, 504], # 碰到这些状态码自动触发重试
        allowed_methods=["HEAD", "GET", "PUT", "DELETE", "OPTIONS", "TRACE"]
    )
    return urllib3.PoolManager(
        timeout=urllib3.Timeout(connect=15.0, read=120.0), # 关键：读取超过 120 秒没动静直接掐断，防止卡死
        maxsize=10,
        retries=retry_strategy,
        cert_reqs='CERT_NONE'
    )

def parse_args():
    parser = argparse.ArgumentParser(description="MinIO 数据迁移工具 (强力抗压版)")
    parser.add_argument("--bucket", required=True, help="需要迁移的桶名称")
    parser.add_argument("--log", required=True, help="只记录失败景(对象)的日志文件路径")
    parser.add_argument("--retries", type=int, default=3, help="失败后的最大重试次数 (默认: 3)")
    return parser.parse_args()

def setup_error_logger(log_file):
    logger = logging.getLogger("FailedScenes")
    logger.setLevel(logging.ERROR)
    fh = logging.FileHandler(log_file, mode='a', encoding='utf-8')
    fh.setLevel(logging.ERROR)
    formatter = logging.Formatter('%(message)s')
    fh.setFormatter(formatter)
    logger.addHandler(fh)
    return logger

def migrate_scene(src_client, dest_client, bucket, obj, retries, logger):
    obj_name = obj.object_name
    src_size = obj.size

    # 1. 校验目标端是否已存在
    try:
        dest_stat = dest_client.stat_object(bucket, obj_name)
        if dest_stat.size == src_size:
            print(f"⏩ [跳过] {obj_name} 已存在且大小匹配 ({src_size} bytes)")
            return True
    except S3Error as e:
        if e.code == 'NoSuchKey':
            pass
        else:
            print(f"⚠️ 检查目标端对象时发生异常: {e}")

    # 2. 落地再上传机制
    attempt = 0
    while attempt < retries:
        try:
            print(f"🔄 [迁移中] {obj_name} (尝试 {attempt + 1}/{retries}) -> 正在拉取到本地缓存...")
            
            # 清理旧的残留文件
            if os.path.exists(TEMP_FILE_PATH):
                os.remove(TEMP_FILE_PATH)
                
            # 第一步：下载到容器本地 (fget_object 底层做了很多优化，比直接拿 stream 稳)
            src_client.fget_object(bucket, obj_name, TEMP_FILE_PATH)
            
            print(f"⏳ [传输中] {obj_name} 拉取成功，正在推送到目标端...")
            
            # 第二步：从本地推送到目标端
            dest_client.fput_object(bucket, obj_name, TEMP_FILE_PATH)
            
            print(f"✅ [成功] {obj_name} 迁移完成")
            
            # 成功后清理缓存
            if os.path.exists(TEMP_FILE_PATH):
                os.remove(TEMP_FILE_PATH)
                
            # 关键：每传完一景，强制休息 1 秒，给目标端服务器喘口气的机会，防 503
            time.sleep(1)
            return True
            
        except Exception as e:
            attempt += 1
            print(f"❌ [失败] {obj_name} (尝试 {attempt}/{retries}) 报错: {e}")
            if attempt < retries:
                # 如果失败，休息的时间拉长，等服务器恢复
                sleep_time = 5 * attempt
                print(f"💤 暂停 {sleep_time} 秒后重试...")
                time.sleep(sleep_time)

    # 3. 彻底失败
    print(f"⛔ [彻底失败] {obj_name} 放弃迁移，已写入日志文件")
    logger.error(obj_name)
    return False

def main():
    args = parse_args()
    error_logger = setup_error_logger(args.log)

    # 注入强悍的 HTTP 客户端
    robust_http = get_robust_http_client()
    
    src_client = Minio(
        SRC_ENDPOINT, 
        access_key=SRC_ACCESS_KEY, 
        secret_key=SRC_SECRET_KEY, 
        secure=SRC_SECURE,
        http_client=robust_http
    )
    dest_client = Minio(
        DEST_ENDPOINT, 
        access_key=DEST_ACCESS_KEY, 
        secret_key=DEST_SECRET_KEY, 
        secure=DEST_SECURE,
        http_client=robust_http
    )

    try:
        if not dest_client.bucket_exists(args.bucket):
            dest_client.make_bucket(args.bucket)
            print(f"✨ 目标端已自动创建桶: {args.bucket}")
    except Exception as e:
        print(f"初始化目标桶失败: {e}")
        sys.exit(1)

    print(f"\n🚀 开始抗压迁移桶 '{args.bucket}' 的数据...\n{'-'*50}")
    
    objects = src_client.list_objects(args.bucket, recursive=True)

    success_count = 0
    fail_count = 0

    for obj in objects:
        if migrate_scene(src_client, dest_client, args.bucket, obj, args.retries, error_logger):
            success_count += 1
        else:
            fail_count += 1

    print(f"\n{'-'*50}\n🎉 迁移任务结束!")
    print(f"📊 统计情况 -> 成功/跳过: {success_count} | 失败: {fail_count}")

if __name__ == "__main__":
    main()