package services

import (
	"bytes"
	"context"
	"fmt"
	"image"
	"image/color"
	"image/png"
	"math"
	"strconv"
	"strings"
	"sync"

	"tile-engine/config"
	"tile-engine/db"
	"tile-engine/utils"

	xdraw "golang.org/x/image/draw"
	"golang.org/x/image/webp"
)

// TileData 用于接收 ScyllaDB 并发查询回来的数据
type TileData struct {
	SceneID  string
	XMin     float64
	YMin     float64
	XMax     float64
	YMax     float64
	IsRaw    bool
	RawColor string
	WebpData []byte
}

// RenderWebPTile 负责从 ScyllaDB 拉取数据并进行 Z-Buffer 内存极速拼接
// 注意：参数新增了 widthMap，直接利用上一层算好的幅宽，省去查库开销
func RenderWebPTile(ctx context.Context, z, x, y int, sceneIDs []string, widthMap map[string]float64) ([]byte, error) {
	if len(sceneIDs) == 0 {
		return generateTransparentTile()
	}

	bounds := utils.CalcTileBounds3857(z, x, y)

	// 1. 并发极速拉取切片数据 (保持原 sceneIDs 的 Z 轴压盖顺序)
	tileDataList := make([]*TileData, len(sceneIDs))
	var wg sync.WaitGroup

	for i, id := range sceneIDs {
		wg.Add(1)
		// 开启 Goroutine 并发点查 ScyllaDB
		go func(index int, sceneID string) {
			defer wg.Done()

			// 计算当前场景应该取哪个 LOD 层级
			width := widthMap[sceneID]
			lod := calculateLOD(width, bounds.Res)

			var td TileData
			td.SceneID = sceneID
			var dummyWidth float64 // 占位符，因为 CQL 里查了 width_meters

			// O(1) 极速点查
			err := db.Session.Query(config.Global.GetPyramidCql, sceneID, lod).WithContext(ctx).
				Scan(&dummyWidth, &td.XMin, &td.YMin, &td.XMax, &td.YMax, &td.IsRaw, &td.RawColor, &td.WebpData)

			if err == nil {
				tileDataList[index] = &td
			}
		}(i, id)
	}
	wg.Wait()

	// 2. 准备画布与 Z-Buffer (深度缓冲)
	canvas := image.NewRGBA(image.Rect(0, 0, 256, 256))
	visited := make([]bool, 256*256) // 记录每个像素是否已经画过
	paintedCount := 0
	totalPixels := 256 * 256

	// 3. 核心贴图循环：从上往下画 (Top-to-Bottom)
	for _, td := range tileDataList {
		if td == nil {
			continue
		}
		// 【神级优化】：如果画布 65536 个像素都已经填满了有效数据，直接提前终止！
		if paintedCount >= totalPixels {
			break
		}

		// 计算目标包围盒在 256x256 画布上的像素坐标
		pixelXMin := int(math.Round((td.XMin - bounds.XMin) / bounds.Res))
		pixelYMin := int(math.Round((bounds.YMax - td.YMax) / bounds.Res))
		pixelXMax := int(math.Round((td.XMax - bounds.XMin) / bounds.Res))
		pixelYMax := int(math.Round((bounds.YMax - td.YMin) / bounds.Res))

		// 裁剪出与当前画布实际相交的区域 (0~256)
		clipXMin := max(0, pixelXMin)
		clipYMin := max(0, pixelYMin)
		clipXMax := min(256, pixelXMax)
		clipYMax := min(256, pixelYMax)

		if clipXMin >= clipXMax || clipYMin >= clipYMax {
			continue // 完全不相交，直接跳过
		}

		// --- 分支 A：去 WebP 化的极速纯色填充 ---
		if td.IsRaw {
			c := parseRawColor(td.RawColor)
			if c.A == 0 {
				continue // 纯透明废块
			}

			// 仅向 Z-Buffer 中未被标记的像素填色
			for py := clipYMin; py < clipYMax; py++ {
				for px := clipXMin; px < clipXMax; px++ {
					idx := py*256 + px
					if !visited[idx] {
						canvas.SetRGBA(px, py, c)
						visited[idx] = true
						paintedCount++
					}
				}
			}
			continue
		}

		// --- 分支 B：正常 WebP 解码与亚像素插值 ---
		if len(td.WebpData) == 0 {
			continue
		}
		img, err := webp.Decode(bytes.NewReader(td.WebpData))
		if err != nil {
			continue
		}

		targetRect := image.Rect(pixelXMin, pixelYMin, pixelXMax, pixelYMax)

		// 为了不破坏 Z-Buffer 规则，我们先把 WebP 画在一个临时画布上
		tempCanvas := image.NewRGBA(image.Rect(0, 0, 256, 256))
		xdraw.ApproxBiLinear.Scale(tempCanvas, targetRect, img, img.Bounds(), xdraw.Src, nil)

		// 手动将临时画布的像素“抠”到主画布上（完美遵循 Z-Buffer）
		for py := clipYMin; py < clipYMax; py++ {
			for px := clipXMin; px < clipXMax; px++ {
				idx := py*256 + px
				if !visited[idx] {
					srcColor := tempCanvas.RGBAAt(px, py)
					if srcColor.A > 0 { // 如果原图这里不是 nodata 透明区
						canvas.SetRGBA(px, py, srcColor)
						if srcColor.A == 255 {
							// 标记为已绘制，底下的图层再也无法覆盖这里
							visited[idx] = true
							paintedCount++
						}
					}
				}
			}
		}
	}

	// 4. 编码为 PNG 并返回
	var buf bytes.Buffer
	if err := png.Encode(&buf, canvas); err != nil {
		return nil, fmt.Errorf("PNG 编码失败: %v", err)
	}

	return buf.Bytes(), nil
}

// generateTransparentTile 生成全透明图片
func generateTransparentTile() ([]byte, error) {
	canvas := image.NewRGBA(image.Rect(0, 0, 256, 256))
	var buf bytes.Buffer
	if err := png.Encode(&buf, canvas); err != nil {
		return nil, err
	}
	return buf.Bytes(), nil
}

// calculateLOD 计算理想 LOD 层级
func calculateLOD(widthMeters float64, res float64) int {
	idealPixels := widthMeters / res
	lods := []int{256, 128, 64, 32, 16, 8, 4, 2, 1}

	bestLOD := 256
	minDiff := math.MaxFloat64

	for _, lod := range lods {
		diff := math.Abs(float64(lod) - idealPixels)
		if diff < minDiff {
			minDiff = diff
			bestLOD = lod
		}
	}
	return bestLOD
}

// parseRawColor 解析 RGBA 字符串 (例: "139,69,19,255")
func parseRawColor(cStr string) color.RGBA {
	parts := strings.Split(cStr, ",")
	if len(parts) == 4 {
		r, _ := strconv.Atoi(parts[0])
		g, _ := strconv.Atoi(parts[1])
		b, _ := strconv.Atoi(parts[2])
		a, _ := strconv.Atoi(parts[3])
		return color.RGBA{uint8(r), uint8(g), uint8(b), uint8(a)}
	}
	return color.RGBA{0, 0, 0, 0}
}

func min(a, b int) int {
	if a < b {
		return a
	}
	return b
}

func max(a, b int) int {
	if a > b {
		return a
	}
	return b
}
