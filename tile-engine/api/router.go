package api

import (
	"github.com/gin-contrib/cors"
	"github.com/gin-gonic/gin"
)

// SetupRouter 初始化并配置 Gin 引擎
func SetupRouter() *gin.Engine {
	// 设置为生产环境发布模式 (如果在本地调试，可以注释掉这句)
	gin.SetMode(gin.ReleaseMode)

	router := gin.Default()

	// 配置生产级 CORS 跨域中间件
	corsConfig := cors.DefaultConfig()
	corsConfig.AllowAllOrigins = true // 生产环境建议替换为具体的 AllowOrigins
	corsConfig.AllowMethods = []string{"GET", "POST", "OPTIONS"}
	// 允许前端携带 Authorization 和 Cookie 等重要请求头
	corsConfig.AllowHeaders = []string{"Origin", "Content-Length", "Content-Type", "Authorization", "Cookie"}
	router.Use(cors.New(corsConfig))

	// 注册核心的瓦片请求路由
	// 我们把 sensorName 作为 URL 参数，更符合 RESTful 规范
	// 例如: /tiles/Landsat8-9_OLI/8/215/100.png
	router.GET("/tiles/:sensorName/:z/:x/:y", TileHandler)

	return router
}
