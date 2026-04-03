FROM python:3.10-slim

# 避免交互
ENV DEBIAN_FRONTEND=noninteractive

# ================= 系统依赖 =================
RUN apt-get update && apt-get install -y \
    gcc \
    g++ \
    build-essential \
    libpq-dev \
    curl \
    ca-certificates \
    libgdal-dev \
    gdal-bin \
    && rm -rf /var/lib/apt/lists/*

# 设置 GDAL 环境变量（非常关键！！！）
ENV CPLUS_INCLUDE_PATH=/usr/include/gdal
ENV C_INCLUDE_PATH=/usr/include/gdal

# ================= Python 依赖 =================
RUN pip install --no-cache-dir \
    numpy \
    rasterio \
    pillow \
    psycopg2-binary \
    cassandra-driver