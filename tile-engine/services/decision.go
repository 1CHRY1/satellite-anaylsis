package services

import (
	"context"
	"fmt"

	"tile-engine/config"
	"tile-engine/db"
	"tile-engine/utils"
)

// 定义路由引擎的枚举常量
const (
	EngineWebP    = "WEBP"
	EngineTiTiler = "TITILER"

	// 失真度阈值 (Distortion Factor Threshold)
	// DF = 1.0 表示影像完美占满 256x256。设为 1.2 允许轻微的 WebP 拉伸，换取极速的渲染性能。
	ThresholdDF = 1.2
)

// DecideRouting 核心仲裁函数
// 输入: 当前 Z 层级, 后端 API 返回的场景 ID 列表
// 输出: 应该使用的引擎 (WEBP 或 TITILER), 经过亚像素剔除后的最终场景 ID 列表, 错误
func DecideRouting(ctx context.Context, z int, sceneIDs []string) (string, []string, error) {
	if len(sceneIDs) == 0 {
		return EngineWebP, nil, nil
	}

	// 1. 获取当前 Z 层级下，屏幕 1 个像素代表的实际物理宽度 (米/像素)
	// (在同一次请求中，x, y 的值不影响分辨率的大小，所以传 0 即可)
	bounds := utils.CalcTileBounds3857(z, 0, 0)
	resTile := bounds.Res

	// 2. 极速查询数据库，获取这批影像的物理幅宽 (Width_Meters)
	sql := config.Global.GetWidthMeterSql
	rows, err := db.Pool.Query(ctx, sql, sceneIDs)
	if err != nil {
		return "", nil, fmt.Errorf("查询影像幅宽失败: %v", err)
	}
	defer rows.Close()

	// 将查询结果存入 Map，方便后续 O(1) 匹配
	widthMap := make(map[string]float64)
	for rows.Next() {
		var id string
		var w float64
		if err := rows.Scan(&id, &w); err == nil {
			widthMap[id] = w
		}
	}

	// 3. 核心裁决循环
	useTiTiler := false
	var filteredTiTilerIDs []string

	for _, id := range sceneIDs {
		w, exists := widthMap[id]
		if !exists {
			// 防坑设计：如果数据库里查不到幅宽 (可能 Python 入库了但 WebP 预处理还没跑完)
			// 保守起见，假定它是一张大图，强制触发 TiTiler 保底渲染，并保留它的 ID。
			useTiTiler = true
			filteredTiTilerIDs = append(filteredTiTilerIDs, id)
			continue
		}

		// 计算该影像在当前层级下的“理想占据像素”
		idealPixels := w / resTile

		// 计算失真度 DF
		df := idealPixels / 256.0

		// 一票否决制：只要有一张图的 DF 超过阈值，整张瓦片必须走 TiTiler
		if df > ThresholdDF {
			useTiTiler = true
		}

		// 【绝杀技：亚像素剔除】
		// 如果这幅图在屏幕上连 2 个像素都占不到，送给 TiTiler 纯属浪费 I/O。
		// 所以，我们只把 IdealPixels >= 2.0 的“有效可视影像”塞进备选列表中。
		if idealPixels >= 2.0 {
			filteredTiTilerIDs = append(filteredTiTilerIDs, id)
		}
	}

	// 4. 返回最终裁决结果
	if useTiTiler {
		// 路由给 TiTiler，但交出的是经过“亚像素过滤”后的精简列表！
		return EngineTiTiler, filteredTiTilerIDs, nil
	}

	// 全是小图或远景图，原封不动交给 Go 的 WebP 引擎进行毫秒级贴图
	return EngineWebP, sceneIDs, nil
}
