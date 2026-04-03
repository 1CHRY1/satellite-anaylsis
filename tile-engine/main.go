package main

import (
	"context"
	"log"
	"net/http"
	"os"
	"os/signal"
	"syscall"
	"time"

	"tile-engine/api"
	"tile-engine/config"
	"tile-engine/db"
	"tile-engine/services"
)

func main() {
	// 1. 初始化多环境配置 (对应你 Python 里的 COMMON_CONFIG 等)
	config.InitConfig()

	// 把刚才读到的配置“注入”给 HTTP 客户端！
	services.InitClients()

	// 2. 初始化 ScyllaDB 高并发连接池
	if err := db.InitScyllaSession(config.Global.ScyllaHosts, config.Global.ScyllaKeyspace); err != nil {
		log.Fatalf("💥 ScyllaDB 初始化失败: %v", err)
	}
	// 程序退出时释放连接池
	defer db.CloseSession()

	// 3. 初始化 HTTP 路由 (Gin 框架与跨域配置)
	router := api.SetupRouter()

	// 4. 配置生产级 HTTP Server
	// 设置严格的超时时间，防止恶意客户端发起的慢连接攻击耗尽服务器 Goroutine
	// srv := &http.Server{
	// 	Addr:         ":" + config.Global.Port,
	// 	Handler:      router,
	// 	ReadTimeout:  2 * time.Minute,  // 读取请求头的最大时间
	// 	WriteTimeout: 6 * time.Minute,  // 响应渲染结果的最大时间
	// 	IdleTimeout:  12 * time.Minute, // 保持 Keep-Alive 的最大空闲时间
	// }

	srv := &http.Server{
		Addr:         ":" + config.Global.Port,
		Handler:      router,
		ReadTimeout:  time.Duration(config.Global.ServerReadTimeoutSec) * time.Second,
		WriteTimeout: time.Duration(config.Global.ServerWriteTimeoutSec) * time.Second,
		IdleTimeout:  time.Duration(config.Global.ServerIdleTimeoutSec) * time.Second,
	}

	// 5. 启动服务 (在独立的 Goroutine 中运行，不阻塞主线程)
	go func() {
		log.Printf("🚀 瓦片网关已启动 [%s环境], 监听端口: %s", config.Global.Env, config.Global.Port)
		if err := srv.ListenAndServe(); err != nil && err != http.ErrServerClosed {
			log.Fatalf("💥 服务启动异常: %v", err)
		}
	}()

	// 6. 优雅停机 (Graceful Shutdown)
	// 监听操作系统的终止信号 (如 Ctrl+C, Docker stop, K8s SIGTERM)
	quit := make(chan os.Signal, 1)
	signal.Notify(quit, syscall.SIGINT, syscall.SIGTERM)
	<-quit // 阻塞此处，直到接收到信号

	log.Println("⚠️ 接收到停机信号，正在安全关闭服务，等待现有请求处理完成...")

	// 给现有正在渲染的请求最多 5 秒钟的收尾时间
	ctx, cancel := context.WithTimeout(context.Background(), 5*time.Second)
	defer cancel()

	if err := srv.Shutdown(ctx); err != nil {
		log.Fatalf("💥 服务强行关闭失败: %v", err)
	}

	log.Println("✅ 服务已安全、平滑退出")
}
