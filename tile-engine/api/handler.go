package api

import (
	"context" // 【新增】引入 context 包用于比对断连错误
	"log"
	"net/http"
	"strconv"
	"strings"
	"time"

	"tile-engine/services"
	"tile-engine/utils"

	"github.com/gin-gonic/gin"
)

// TileHandler 处理每一次的前端瓦片请求
// func TileHandler(c *gin.Context) {
// 	// 1. 提取 URL 参数
// 	sensorName := c.Param("sensorName")
// 	z, _ := strconv.Atoi(c.Param("z"))
// 	x, _ := strconv.Atoi(c.Param("x"))

// 	// 处理带有 .png 后缀的 y 参数
// 	yStr := strings.TrimSuffix(c.Param("y"), ".png")
// 	y, _ := strconv.Atoi(yStr)

// 	// 2. 提取前端透传的鉴权信息
// 	auth := c.GetHeader("Authorization")
// 	cookie := c.GetHeader("Cookie")
// 	origin := c.GetHeader("Origin")
// 	if origin == "" {
// 		// 容错机制：如果是通过浏览器地址栏直接访问瓦片，浏览器不会发 Origin
// 		// 我们强制塞一个在 Java 白名单里的合法源，确保能拿到数据
// 		origin = config.Global.FallbackOrigin
// 	}

// 	// 【超级特性】：获取请求的 Context
// 	ctx := c.Request.Context()

// 	// 3. 计算 WGS84 坐标多边形
// 	points := utils.CalcTileBBox4326(z, x, y)

// 	// 4. 通讯兵出动：向后端请求该瓦片区域的场景配置
// 	metaResp, err := services.FetchSceneConfig(ctx, sensorName, points, auth, cookie, origin)
// 	if err != nil {
// 		// 检查是否是因为用户拖动地图导致的断连
// 		if ctx.Err() == context.Canceled {
// 			c.AbortWithStatus(499) // 499 Client Closed Request
// 			return
// 		}
// 		log.Printf("[Z:%d X:%d Y:%d] 获取配置失败: %v\n", z, x, y, err)
// 		c.AbortWithStatus(http.StatusInternalServerError)
// 		return
// 	}

// 	// 从后端响应中提取所有的 sceneId
// 	var sceneIDs []string
// 	if metaResp != nil && len(metaResp.ScenesConfig) > 0 {
// 		for _, scene := range metaResp.ScenesConfig {
// 			sceneIDs = append(sceneIDs, scene.SceneID)
// 		}
// 	}

// 	// 5. 最强大脑出动：智能分流仲裁
// 	engineType, filteredIDs, widthMap, err := services.DecideRouting(ctx, z, sceneIDs)
// 	if err != nil {
// 		if ctx.Err() == context.Canceled {
// 			c.AbortWithStatus(499)
// 			return
// 		}
// 		log.Printf("[Z:%d X:%d Y:%d] 仲裁路由失败: %v\n", z, x, y, err)
// 		c.AbortWithStatus(http.StatusInternalServerError)
// 		return
// 	}

// 	// 定义最终要输出的图片字节流
// 	var imgBytes []byte

// 	// 6. 执行分流渲染 (绝对解耦的体现)
// 	if engineType == services.EngineTiTiler {
// 		// 【关键修改 1】：把 sensorName 传给了 ProxyToTiTiler
// 		imgBytes, err = services.ProxyToTiTiler(ctx, z, x, y, sensorName, filteredIDs, auth, cookie)
// 	} else {
// 		// 走 Go 极速 WebP 贴图引擎渲染碎图 (把 widthMap 透传过去)
// 		imgBytes, err = services.RenderWebPTile(ctx, z, x, y, filteredIDs, widthMap)
// 	}

// 	// 【关键修改 2】：优雅拦截 context.Canceled 断连错误
// 	if err != nil {
// 		if ctx.Err() == context.Canceled || err == context.Canceled {
// 			// 客户端主动取消了请求，安静退出，返回 499，不要打印 Error 日志刷屏
// 			c.AbortWithStatus(499)
// 			return
// 		}

// 		// 只有真正的报错才打印日志和返回 500
// 		log.Printf("[Z:%d X:%d Y:%d] 渲染失败 (引擎: %s): %v\n", z, x, y, engineType, err)
// 		c.AbortWithStatus(http.StatusInternalServerError)
// 		return
// 	}

// 	// 7. 完美输出
// 	// 设置强缓存策略，告诉浏览器这张瓦片 7 天内不用再请求后端了
// 	// c.Header("Cache-Control", "public, max-age=604800")
// 	c.Data(http.StatusOK, "image/png", imgBytes)
// }

// 加 Time 耗时信息
func TileHandler(c *gin.Context) {
	// 记录请求总开始时间
	startTotal := time.Now()

	sensorName := c.Param("sensorName")
	z, _ := strconv.Atoi(c.Param("z"))
	x, _ := strconv.Atoi(c.Param("x"))
	yStr := strings.TrimSuffix(c.Param("y"), ".png")
	y, _ := strconv.Atoi(yStr)

	auth := c.GetHeader("Authorization")
	cookie := c.GetHeader("Cookie")
	origin := c.GetHeader("Origin")
	if origin == "" {
		origin = "http://223.2.34.8:30573"
	}
	ctx := c.Request.Context()
	points := utils.CalcTileBBox4326(z, x, y)

	// --- 1. 探针：获取 Java Meta 配置耗时 ---
	t1 := time.Now()
	metaResp, err := services.FetchSceneConfig(ctx, sensorName, points, auth, cookie, origin)
	if err != nil {
		if ctx.Err() == context.Canceled {
			c.AbortWithStatus(499)
			return
		}
		c.AbortWithStatus(http.StatusInternalServerError)
		return
	}
	var sceneIDs []string
	if metaResp != nil && len(metaResp.ScenesConfig) > 0 {
		for _, scene := range metaResp.ScenesConfig {
			sceneIDs = append(sceneIDs, scene.SceneID)
		}
	}
	log.Printf("[耗时探针] Z:%d 阶段1: Java API返回 %d 个场景, 耗时: %v", z, len(sceneIDs), time.Since(t1))

	// --- 2. 探针：智能仲裁耗时 ---
	t2 := time.Now()
	engineType, filteredIDs, widthMap, err := services.DecideRouting(ctx, z, sceneIDs)
	if err != nil {
		if ctx.Err() == context.Canceled {
			c.AbortWithStatus(499)
			return
		}
		c.AbortWithStatus(http.StatusInternalServerError)
		return
	}
	log.Printf("[耗时探针] Z:%d 阶段2: 仲裁完成, 过滤后剩余 %d 个场景, 耗时: %v", z, len(filteredIDs), time.Since(t2))

	var imgBytes []byte

	// --- 3. 探针：核心渲染耗时 ---
	t3 := time.Now()
	if engineType == services.EngineTiTiler {
		imgBytes, err = services.ProxyToTiTiler(ctx, z, x, y, sensorName, filteredIDs, auth, cookie)
		log.Printf("[耗时探针] Z:%d 阶段3: TiTiler 代理渲染耗时: %v", z, time.Since(t3))
	} else {
		imgBytes, err = services.RenderWebPTile(ctx, z, x, y, filteredIDs, widthMap)
		log.Printf("[耗时探针] Z:%d 阶段3: Go原生 WebP 渲染耗时: %v", z, time.Since(t3))
	}

	if err != nil {
		if ctx.Err() == context.Canceled || err == context.Canceled {
			c.AbortWithStatus(499)
			return
		}
		c.AbortWithStatus(http.StatusInternalServerError)
		return
	}

	log.Printf("✅ [成功响应] Z:%d X:%d Y:%d 总耗时: %v\n", z, x, y, time.Since(startTotal))
	c.Data(http.StatusOK, "image/png", imgBytes)
}
