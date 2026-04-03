package config

import (
	"encoding/json"
	"log"
	"os"
)

// RawConfig 用于解析 JSON 的原始嵌套结构
type RawConfig struct {
	ActiveEnv      string               `json:"active_env"`
	Environments   map[string]EnvConfig `json:"environments"`
	GlobalSettings GlobalSettings       `json:"global_settings"`
}

type EnvConfig struct {
	Port                   string `json:"port"`
	ScyllaHosts            string `json:"scylla_hosts"`
	ScyllaKeyspace         string `json:"scylla_keyspace"`
	CreateNoCloudConfigURL string `json:"create_no_cloud_config_url"`
	TiTilerBaseURL         string `json:"titiler_base_url"`
}

type GlobalSettings struct {
	MetaAPITimeoutSec      int     `json:"meta_api_timeout_sec"`
	TiTilerProxyTimeoutSec int     `json:"titiler_proxy_timeout_sec"`
	ServerReadTimeoutSec   int     `json:"server_read_timeout_sec"`
	ServerWriteTimeoutSec  int     `json:"server_write_timeout_sec"`
	ServerIdleTimeoutSec   int     `json:"server_idle_timeout_sec"`
	ThresholdDF            float64 `json:"threshold_df"`
	FallbackOrigin         string  `json:"fallback_origin"`
}

// AppConfig 是全局变量 Global 的结构，拍扁后方便各模块直接调用
type AppConfig struct {
	Env                    string
	Port                   string
	ScyllaHosts            string
	ScyllaKeyspace         string
	CreateNoCloudConfigURL string
	TiTilerBaseURL         string

	MetaAPITimeoutSec      int
	TiTilerProxyTimeoutSec int
	ServerReadTimeoutSec   int
	ServerWriteTimeoutSec  int
	ServerIdleTimeoutSec   int
	ThresholdDF            float64
	FallbackOrigin         string

	// 核心 CQL，安全起见写死在代码里
	GetPyramidCql     string
	GetSceneStaticCql string
}

var Global *AppConfig

func InitConfig() {
	// 1. 读取外部 JSON
	fileBytes, err := os.ReadFile("config.json")
	if err != nil {
		log.Fatalf("💥 读取配置文件 config.json 失败: %v", err)
	}

	var raw RawConfig
	if err := json.Unmarshal(fileBytes, &raw); err != nil {
		log.Fatalf("💥 解析 config.json 失败: %v", err)
	}

	// 2. 确定当前环境 (优先使用操作系统的 ENV 环境变量，如果没有则使用 JSON 中的 active_env)
	activeEnv := raw.ActiveEnv
	if envOverride := os.Getenv("ENV"); envOverride != "" {
		activeEnv = envOverride
	}

	// 3. 取出对应的环境配置
	envCfg, exists := raw.Environments[activeEnv]
	if !exists {
		log.Fatalf("💥 未知的环境名 [%s]，请检查 config.json", activeEnv)
	}

	// 4. 组装全局配置
	Global = &AppConfig{
		Env:                    activeEnv,
		Port:                   envCfg.Port,
		ScyllaHosts:            envCfg.ScyllaHosts,
		ScyllaKeyspace:         envCfg.ScyllaKeyspace,
		CreateNoCloudConfigURL: envCfg.CreateNoCloudConfigURL,
		TiTilerBaseURL:         envCfg.TiTilerBaseURL,

		MetaAPITimeoutSec:      raw.GlobalSettings.MetaAPITimeoutSec,
		TiTilerProxyTimeoutSec: raw.GlobalSettings.TiTilerProxyTimeoutSec,
		ServerReadTimeoutSec:   raw.GlobalSettings.ServerReadTimeoutSec,
		ServerWriteTimeoutSec:  raw.GlobalSettings.ServerWriteTimeoutSec,
		ServerIdleTimeoutSec:   raw.GlobalSettings.ServerIdleTimeoutSec,
		ThresholdDF:            raw.GlobalSettings.ThresholdDF,
		FallbackOrigin:         raw.GlobalSettings.FallbackOrigin,
	}

	// 5. 绑定 CQL
	Global.GetPyramidCql = `
		SELECT width_meters, x_min, y_min, x_max, y_max, is_raw, raw_color, webp_data 
		FROM vis_scene_pyramid 
		WHERE scene_id = ? AND lod_size = ?
	`
	Global.GetSceneStaticCql = `
		SELECT width_meters FROM vis_scene_pyramid WHERE scene_id = ? LIMIT 1
	`

	log.Printf("⚙️  配置加载成功! 环境: [%s], ScyllaDB: [%s]", Global.Env, Global.ScyllaHosts)
}
