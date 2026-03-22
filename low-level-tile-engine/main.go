package main

import (
	"bytes"
	"context"
	"image"
	"image/draw"
	"image/png"
	"log"
	"math"
	"net/http"
	"strconv"
	"strings"

	"github.com/gin-contrib/cors" // 引入官方跨域包
	"github.com/gin-gonic/gin"
	"github.com/jackc/pgx/v5/pgxpool"
	xdraw "golang.org/x/image/draw"
	"golang.org/x/image/webp"
)

var dbPool *pgxpool.Pool

const EarthHalfCircumference = 20037508.342789244

func main() {
	// 1. 初始化 PostgreSQL 连接池 (请保持你真实的 IP 和密码)
	dbUrl := "postgres://postgres:123456@223.2.34.8:31543/ard_satellite?pool_max_conns=50"

	var err error
	dbPool, err = pgxpool.New(context.Background(), dbUrl)
	if err != nil {
		log.Fatalf("无法连接到数据库: %v\n", err)
	}
	defer dbPool.Close()
	log.Println("✅ 数据库连接池初始化成功！")

	gin.SetMode(gin.ReleaseMode)
	router := gin.Default()

	// 2. 配置 CORS 跨域中间件 (生产级配置)
	corsConfig := cors.DefaultConfig()
	corsConfig.AllowAllOrigins = true // 允许所有域名跨域，生产环境可改为具体的 AllowOrigins = []string{"http://your-frontend.com"}
	corsConfig.AllowMethods = []string{"GET", "OPTIONS"}
	corsConfig.AllowHeaders = []string{"Origin", "Content-Length", "Content-Type", "Authorization"}
	router.Use(cors.New(corsConfig))

	// 3. 路由注册
	router.GET("/tiles/:z/:x/:y", tileHandler)

	log.Println("🚀 极速贴图引擎已启动 (CORS已开启)，监听端口: 8080")
	router.Run(":8080")
}

// ... 下面的 tileHandler 函数保持不变 ...

// tileHandler 处理具体的瓦片请求
// tileHandler 处理具体的瓦片请求
func tileHandler(c *gin.Context) {
	// 获取 URL 中的 Z, X, Y
	z, _ := strconv.Atoi(c.Param("z"))
	x, _ := strconv.Atoi(c.Param("x"))

	// 处理带有 .png 后缀的 y 参数
	yStr := strings.TrimSuffix(c.Param("y"), ".png")
	y, _ := strconv.Atoi(yStr)

	// --- 核心数学计算：计算当前请求的瓦片在 EPSG:3857 下的绝对物理边界 ---
	tileSizeMeters := (EarthHalfCircumference * 2) / math.Exp2(float64(z))
	tileXMin := -EarthHalfCircumference + (float64(x) * tileSizeMeters)
	tileYMax := EarthHalfCircumference - (float64(y) * tileSizeMeters)
	tileXMax := tileXMin + tileSizeMeters
	tileYMin := tileYMax - tileSizeMeters
	resTile := tileSizeMeters / 256.0

	// --- 动态 SQL 与参数构建 ---
	var sql string
	var args []interface{}

	// 获取前端传来的 scene_id 列表
	sceneStr := c.Query("scenes")
	if sceneStr != "" {
		// 场景 1：带参数，只查特定的 scenes
		sceneIDs := strings.Split(sceneStr, ",")
		sql = `
			SELECT p.webp_data, i.x_min, i.y_min, i.x_max, i.y_max
			FROM ard_satellite.vis_spatial_index i
			JOIN ard_satellite.vis_webp_pyramid p ON i.scene_id = p.scene_id
			WHERE i.scene_id = ANY($1)
			  AND i.geom_3857 && ST_MakeEnvelope($2, $3, $4, $5, 3857)
			  AND p.lod_size = (
				  SELECT lod_size FROM (VALUES (256),(128),(64),(32),(16),(8),(4),(2),(1)) AS v(lod_size)
				  ORDER BY ABS(v.lod_size - (i.width_meters / $6)) LIMIT 1
			  )
			ORDER BY i.scene_time DESC LIMIT 10000;
		`
		args = []interface{}{sceneIDs, tileXMin, tileYMin, tileXMax, tileYMax, resTile}
	} else {
		// 场景 2：不带参数，查询瓦片相交的【所有】影像
		// 注意：占位符序号变成了 $1 到 $5
		sql = `
			SELECT p.webp_data, i.x_min, i.y_min, i.x_max, i.y_max
			FROM ard_satellite.vis_spatial_index i
			JOIN ard_satellite.vis_webp_pyramid p ON i.scene_id = p.scene_id
			WHERE i.geom_3857 && ST_MakeEnvelope($1, $2, $3, $4, 3857)
			  AND p.lod_size = (
				  SELECT lod_size FROM (VALUES (256),(128),(64),(32),(16),(8),(4),(2),(1)) AS v(lod_size)
				  ORDER BY ABS(v.lod_size - (i.width_meters / $5)) LIMIT 1
			  )
			ORDER BY i.scene_time DESC LIMIT 10000; 
		`
		// 加了 LIMIT 10000 是生产级的保护机制。
		// 如果在 Z=0 (看全球) 且没做聚合时，防止一次性拉取几百万张微缩图把内存撑爆。
		// 10000 张小图叠加足以铺满屏幕且不留缝隙。
		args = []interface{}{tileXMin, tileYMin, tileXMax, tileYMax, resTile}
	}

	// 执行查询 (args... 是 Go 语法，用于将切片展开为可变参数)
	rows, err := dbPool.Query(context.Background(), sql, args...)
	if err != nil {
		log.Printf("数据库查询失败: %v\n", err)
		c.AbortWithStatus(http.StatusInternalServerError)
		return
	}
	defer rows.Close()

	// --- 图像拼接引擎：内存中的画布 ---
	canvas := image.NewRGBA(image.Rect(0, 0, 256, 256))

	for rows.Next() {
		var webpData []byte
		var imgXMin, imgYMin, imgXMax, imgYMax float64

		if err := rows.Scan(&webpData, &imgXMin, &imgYMin, &imgXMax, &imgYMax); err != nil {
			continue
		}

		img, err := webp.Decode(bytes.NewReader(webpData))
		if err != nil {
			continue
		}

		pixelXMin := int(math.Round((imgXMin - tileXMin) / resTile))
		pixelYMin := int(math.Round((tileYMax - imgYMax) / resTile))
		pixelXMax := int(math.Round((imgXMax - tileXMin) / resTile))
		pixelYMax := int(math.Round((tileYMax - imgYMin) / resTile))

		targetRect := image.Rect(pixelXMin, pixelYMin, pixelXMax, pixelYMax)
		xdraw.ApproxBiLinear.Scale(canvas, targetRect, img, img.Bounds(), draw.Over, nil)
	}

	var buf bytes.Buffer
	if err := png.Encode(&buf, canvas); err != nil {
		c.AbortWithStatus(http.StatusInternalServerError)
		return
	}

	c.Data(http.StatusOK, "image/png", buf.Bytes())
}
