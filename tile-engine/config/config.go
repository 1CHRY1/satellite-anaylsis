package config

import (
	"log"
	"os"
)

// AppConfig 定义了全局配置的数据结构
type AppConfig struct {
	Env                    string // 当前环境: dev, k8s, vmod
	Port                   string // Go 服务监听端口
	GetWebpSql             string // 获取 webp data 的sql
	GetWidthMeterSql       string // 获取 物理幅宽 的sql
	DBUrl                  string // PostgreSQL 连接串
	CreateNoCloudConfigURL string // Python 后端 API 地址
	TiTilerBaseURL         string // 内部 TiTiler 的基础转发地址 (用于大图代理)
}

// Global 声明一个全局配置指针，供全项目极速读取
var Global *AppConfig

// InitConfig 初始化全局配置，根据环境变量动态切换
func InitConfig() {
	// 获取系统环境变量 ENV，默认走 dev 环境
	env := os.Getenv("ENV")
	if env == "" {
		env = "k8s"
	}

	Global = &AppConfig{
		Env:  env,
		Port: "8080", // 默认监听 8080，也可从环境变量读取
		GetWebpSql: `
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
		`,
		GetWidthMeterSql: `SELECT scene_id, width_meters FROM ard_satellite.vis_spatial_index WHERE scene_id = ANY($1)`,
	}

	// 针对不同环境进行路由分发 (完美复刻你的 Python 逻辑)
	switch env {
	case "dev":
		Global.DBUrl = "postgres://postgres:123456@223.2.34.8:31543/ard_satellite?pool_max_conns=50"
		Global.CreateNoCloudConfigURL = "http://localhost:8999/api/v3/modeling/example/scenes/visualization"
		Global.TiTilerBaseURL = "http://localhost:8000/image_visualization" // 假设你的 dev TiTiler 地址

	case "k8s":
		// K8s 环境下通常使用集群内的 DNS 名称
		Global.DBUrl = "postgres://postgres:123456@223.2.34.8:31543/ard_satellite?pool_max_conns=50"
		Global.CreateNoCloudConfigURL = "http://223.2.34.8:31584/api/v3/modeling/example/scenes/visualization"
		Global.TiTilerBaseURL = "http://223.2.34.8:31800/image_visualization"

	case "vmod":
		Global.DBUrl = "postgres://postgres:ogms250410@172.31.13.21:5432/ard_satellite?pool_max_conns=100"
		Global.CreateNoCloudConfigURL = "http://172.31.13.21:8999/api/v3/modeling/example/scenes/visualization"
		Global.TiTilerBaseURL = "http://172.31.13.21:8000/image_visualization"

	default:
		log.Fatalf("💥 未知的环境变量 ENV: %s，仅支持 dev, k8s, vmod", env)
	}

	log.Printf("⚙️  配置加载完成: 当前环境 [%s]", Global.Env)
}
