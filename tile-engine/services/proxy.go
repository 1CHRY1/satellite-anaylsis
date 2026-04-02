package services

import (
	"context"
	"fmt"
	"io"
	"net/http"

	"tile-engine/config"
)

// 专门给内部 TiTiler 准备的 HTTP 客户端
//
//	var proxyClient = &http.Client{
//		Timeout: 5 * time.Minute,
//	}
var proxyClient = &http.Client{}

// ProxyToTiTiler 负责将请求透传给内网的 TiTiler 服务
func ProxyToTiTiler(ctx context.Context, z, x, y int, sensorName string, sceneIDs []string, auth, cookie string) ([]byte, error) {
	if len(sceneIDs) == 0 {
		return generateTransparentTile()
	}

	// 1. 组装内网 TiTiler 的请求 URL
	// 【关键修改】：带上 sensorName，同时也必须带上 Go 过滤后的 scenes 列表！
	// targetURL := fmt.Sprintf("%s/%d/%d/%d.png?sensorName=%s&scenes=%s",
	// 	config.Global.TiTilerBaseURL, z, x, y, sensorName, strings.Join(sceneIDs, ","))
	targetURL := fmt.Sprintf("%s/%d/%d/%d.png?sensorName=%s",
		config.Global.TiTilerBaseURL, z, x, y, sensorName)

	// 2. 创建带有 Context 的 HTTP 请求 (这是级联取消的核心！)
	// 如果 ctx 被外部取消，这个 req 也会瞬间中止，底层主动断开与 TiTiler 的 TCP 连接
	req, err := http.NewRequestWithContext(ctx, "GET", targetURL, nil)
	if err != nil {
		return nil, fmt.Errorf("构建 TiTiler 请求失败: %v", err)
	}

	if auth != "" {
		req.Header.Set("Authorization", auth)
	}
	if cookie != "" {
		req.Header.Set("Cookie", cookie)
	}

	// 3. 发起请求
	resp, err := proxyClient.Do(req)
	if err != nil {
		// 【拦截断连报错】：如果是客户端主动断开引起的错误，安静地返回，不要报 Error 刷屏
		if ctx.Err() == context.Canceled {
			return nil, context.Canceled
		}
		return nil, fmt.Errorf("请求 TiTiler 失败: %v", err)
	}
	defer resp.Body.Close()

	if resp.StatusCode != http.StatusOK {
		return nil, fmt.Errorf("TiTiler 渲染失败，状态码: %d", resp.StatusCode)
	}

	imgBytes, err := io.ReadAll(resp.Body)
	if err != nil {
		if ctx.Err() == context.Canceled {
			return nil, context.Canceled
		}
		return nil, fmt.Errorf("读取响应流失败: %v", err)
	}

	return imgBytes, nil
}
