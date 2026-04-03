mkdir tile-engine
cd tile-engine
go mod init tile-engine

# Gin: 目前 Go 语言最火的 Web 框架，极度轻量且极快
go get github.com/gin-gonic/gin

# pgx: Go 语言目前性能最强、支持并发池的 PostgreSQL 驱动
go get github.com/jackc/pgx/v5/pgxpool

# Go 官方的高级图像处理和 WebP 解码库
go get golang.org/x/image/draw
go get golang.org/x/image/webp

# CORS
go get github.com/gin-contrib/cors

# 调试工具
go install github.com/go-delve/delve/cmd/dlv@latest

# ScyllaDB
go get github.com/gocql/gocql

# 打包命令
```
CGO_ENABLED=0 GOOS=linux GOARCH=arm64 go build -ldflags="-w -s" -o tile-engine-arm64 main.go
```