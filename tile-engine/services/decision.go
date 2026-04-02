package services

import (
	"context"
	"sync"

	"tile-engine/config"
	"tile-engine/db"
	"tile-engine/utils"
)

const (
	EngineWebP    = "WEBP"
	EngineTiTiler = "TITILER"
)

// DecideRouting 核心仲裁函数
// 返回: 引擎类型, 经过亚像素剔除后的最终场景ID列表, 幅宽字典(给后续WebP算LOD用), 错误
func DecideRouting(ctx context.Context, z int, sceneIDs []string) (string, []string, map[string]float64, error) {
	if len(sceneIDs) == 0 {
		return EngineWebP, nil, nil, nil
	}

	bounds := utils.CalcTileBounds3857(z, 0, 0)
	resTile := bounds.Res

	// 1. 并发向 ScyllaDB 极速点查 width_meters
	// ScyllaDB 不怕并发，只怕你不并发。我们直接用 Goroutine 池瞬间拉齐所有元数据。
	widthMap := make(map[string]float64)
	var mu sync.Mutex
	var wg sync.WaitGroup

	for _, id := range sceneIDs {
		wg.Add(1)
		go func(sceneID string) {
			defer wg.Done()
			var w float64
			// 利用 gocql Session 执行预配置的 O(1) 点查 CQL
			err := db.Session.Query(config.Global.GetSceneStaticCql, sceneID).WithContext(ctx).Scan(&w)
			if err == nil {
				mu.Lock()
				widthMap[sceneID] = w
				mu.Unlock()
			}
		}(id)
	}
	wg.Wait()

	// 2. 核心裁决与亚像素过滤循环
	useTiTiler := false
	var filteredIDs []string

	for _, id := range sceneIDs {
		w, exists := widthMap[id]
		if !exists {
			// 防坑设计：查不到幅宽，保守起见强制触发 TiTiler 保底
			useTiTiler = true
			filteredIDs = append(filteredIDs, id)
			continue
		}

		// 计算该影像在当前层级下的“理想占据像素”
		idealPixels := w / resTile
		df := idealPixels / 256.0

		// 一票否决制：只要有一张图会严重失真，整张瓦片必须走 TiTiler
		if df > config.Global.ThresholdDF {
			useTiTiler = true
		}

		// 【重大修复：全局亚像素剔除】
		// 如果这幅图在屏幕上连 1 个像素都占不到，直接扔掉！
		// 无论是走 TiTiler 还是 WebP 引擎，都不需要画这张图。
		if idealPixels >= 1.0 {
			filteredIDs = append(filteredIDs, id)
		}
	}

	// 3. 返回最终裁决结果
	if useTiTiler {
		// 路由给 TiTiler，宽度字典不需要传，TiTiler 自己会处理
		return EngineTiTiler, filteredIDs, nil, nil
	}

	// 【精妙设计】：将 widthMap 透传给 Go 渲染引擎。
	// 这样 renderer.go 在算 LOD 时就不需要再去数据库查一遍幅宽了！
	return EngineWebP, filteredIDs, widthMap, nil
}
