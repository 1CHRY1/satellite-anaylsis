# 使用极致轻量的 Alpine 作为基础镜像
FROM alpine:latest

# 1. 安装时区数据和根证书（处理 HTTPS 请求必备）
# 2. 设置为上海时区
RUN apk update && apk add --no-cache tzdata ca-certificates && \
    cp /usr/share/zoneinfo/Asia/Shanghai /etc/localtime && \
    echo "Asia/Shanghai" > /etc/timezone

# 设置容器内的工作目录
WORKDIR /app

# 把刚刚交叉编译好的 arm64 二进制文件拷贝进镜像
COPY tile-engine-arm64 /app/tile-engine

# 赋予可执行权限
RUN chmod +x /app/tile-engine

# 声明服务端口（仅做标识，实际靠 config.json 和 docker run 映射）
EXPOSE 8080

# 容器启动时，执行二进制文件
CMD ["./tile-engine"]