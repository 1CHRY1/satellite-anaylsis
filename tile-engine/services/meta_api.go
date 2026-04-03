package services

import (
	"bytes"
	"context"
	"encoding/json"
	"fmt"
	"io"
	"net/http"
	"time"

	"tile-engine/config"
)

// --- 以下严格对应 后端 接口返回的 JSON 结构 ---
type APIResponse struct {
	Status  int          `json:"status"`
	Message string       `json:"message"`
	Data    MetaResponse `json:"data"` // 真实的业务数据在这里！
}

// MetaResponse 是 后端 接口返回的里面的 JSON 结构
type MetaResponse struct {
	BandMapper   map[string]string `json:"bandMapper"`
	ScenesConfig []SceneConfig     `json:"scenesConfig"`
}

// SceneConfig 是数组中每一个影像的配置信息
type SceneConfig struct {
	SceneID    string            `json:"sceneId"`
	SensorName string            `json:"sensorName"`
	SceneName  string            `json:"sceneName"`
	Resolution string            `json:"resolution"`
	CloudPath  string            `json:"cloudPath"`
	Bucket     string            `json:"bucket"`
	NoData     string            `json:"noData"`
	Path       map[string]string `json:"path"`
	Cloud      float64           `json:"cloud"`
	Coverage   float64           `json:"coverage"`
	// BBox 数据极其复杂，我们在 Go 里如果不需要用它，可以直接用 interface{} 占位忽略它以提高解析速度
	BBox interface{} `json:"bbox"`
}

// MetaRequest 是我们要发给 后端 的请求体
type MetaRequest struct {
	SensorName string    `json:"sensorName"`
	Points     []float64 `json:"points"`
}

// HTTP 客户端，设置全局 60 秒超时，防止 后端 后端卡死拖垮 Go 引擎
// var httpClient = &http.Client{Timeout: 60 * time.Second}
var httpClient = &http.Client{}

func InitClients() {
	httpClient.Timeout = time.Duration(config.Global.MetaAPITimeoutSec) * time.Second
	proxyClient.Timeout = time.Duration(config.Global.TiTilerProxyTimeoutSec) * time.Second
}

// FetchSceneConfig 向外部 后端 API 获取影像配置列表
func FetchSceneConfig(ctx context.Context, sensorName string, points []float64, auth, cookie string, origin string) (*MetaResponse, error) {
	// 1. 组装请求体 JSON
	reqBody := MetaRequest{
		SensorName: sensorName,
		Points:     points,
	}
	jsonBytes, err := json.Marshal(reqBody)
	if err != nil {
		return nil, fmt.Errorf("请求体 JSON 编码失败: %v", err)
	}

	// 2. 创建 HTTP POST 请求
	url := config.Global.CreateNoCloudConfigURL
	req, err := http.NewRequestWithContext(ctx, "POST", url, bytes.NewBuffer(jsonBytes))
	if err != nil {
		return nil, fmt.Errorf("创建 HTTP 请求失败: %v", err)
	}

	// 3. 严格设置请求头 (透传前端的鉴权信息)
	req.Header.Set("Content-Type", "application/json")
	if auth != "" {
		req.Header.Set("Authorization", auth)
	}
	if cookie != "" {
		req.Header.Set("Cookie", cookie)
	}
	if origin != "" {
		req.Header.Set("Origin", origin)
	}

	// 4. 发起请求
	resp, err := httpClient.Do(req)
	if err != nil {
		return nil, fmt.Errorf("请求 后端 接口失败: %v", err)
	}
	defer resp.Body.Close() // 极其重要：务必关闭 Body 防止内存泄漏

	if resp.StatusCode != http.StatusOK {
		// 尝试读取后端返回的错误 Body，方便调试排错
		bodyBytes, readErr := io.ReadAll(resp.Body)
		errMsg := "未提供详细错误报文"
		if readErr == nil && len(bodyBytes) > 0 {
			errMsg = string(bodyBytes)
		}
		// 将后端的报错详情直接抛出给外层
		return nil, fmt.Errorf("后端接口异常 (状态码: %d), 详细原因: %s", resp.StatusCode, errMsg)
	}

	// 5. 将 JSON 解析到结构体中
	var apiResp APIResponse
	if err := json.NewDecoder(resp.Body).Decode(&apiResp); err != nil {
		return nil, fmt.Errorf("解析 JSON 响应失败: %v", err)
	}
	if apiResp.Status != 1 {
		return nil, fmt.Errorf("Java 业务报错: %s", apiResp.Message)
	}

	return &apiResp.Data, nil
}
