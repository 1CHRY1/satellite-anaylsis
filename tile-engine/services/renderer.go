package services

import (
	"bytes"
	"context"
	"fmt"
	"image"
	"image/draw"
	"image/png"
	"math"

	"tile-engine/config"
	"tile-engine/db"
	"tile-engine/utils"

	xdraw "golang.org/x/image/draw"
	"golang.org/x/image/webp"
)

// RenderWebPTile 负责从数据库拉取 WebP 并进行内存拼接
func RenderWebPTile(ctx context.Context, z, x, y int, sceneIDs []string) ([]byte, error) {
	// 1. 如果没有场景，直接返回一张全透明的 256x256 空白瓦片
	if len(sceneIDs) == 0 {
		return generateTransparentTile()
	}

	// 2. 计算当前瓦片的物理边界和分辨率
	bounds := utils.CalcTileBounds3857(z, x, y)

	// 3. 组装极速拉取 SQL
	sql := config.Global.GetWebpSql

	// 执行查询
	rows, err := db.Pool.Query(ctx, sql, sceneIDs, bounds.XMin, bounds.YMin, bounds.XMax, bounds.YMax, bounds.Res)
	if err != nil {
		return nil, fmt.Errorf("数据库查询 WebP 失败: %v", err)
	}
	defer rows.Close()

	// 4. 创建 256x256 透明画布
	canvas := image.NewRGBA(image.Rect(0, 0, 256, 256))

	// 5. 遍历结果并贴图
	for rows.Next() {
		var webpData []byte
		var imgXMin, imgYMin, imgXMax, imgYMax float64

		if err := rows.Scan(&webpData, &imgXMin, &imgYMin, &imgXMax, &imgYMax); err != nil {
			continue // 忽略单条错误，继续拼下一张
		}

		img, err := webp.Decode(bytes.NewReader(webpData))
		if err != nil {
			continue
		}

		pixelXMin := int(math.Round((imgXMin - bounds.XMin) / bounds.Res))
		pixelYMin := int(math.Round((bounds.YMax - imgYMax) / bounds.Res))
		pixelXMax := int(math.Round((imgXMax - bounds.XMin) / bounds.Res))
		pixelYMax := int(math.Round((bounds.YMax - imgYMin) / bounds.Res))

		targetRect := image.Rect(pixelXMin, pixelYMin, pixelXMax, pixelYMax)
		
		// 极速双线性插值贴图
		xdraw.ApproxBiLinear.Scale(canvas, targetRect, img, img.Bounds(), draw.Over, nil)
	}

	// 6. 编码为 PNG 并返回字节流
	var buf bytes.Buffer
	if err := png.Encode(&buf, canvas); err != nil {
		return nil, fmt.Errorf("PNG 编码失败: %v", err)
	}

	return buf.Bytes(), nil
}

// generateTransparentTile 内存中直接生成全透明图片，省去了你 Python 里读硬盘 transparent.png 的开销
func generateTransparentTile() ([]byte, error) {
	canvas := image.NewRGBA(image.Rect(0, 0, 256, 256))
	var buf bytes.Buffer
	if err := png.Encode(&buf, canvas); err != nil {
		return nil, err
	}
	return buf.Bytes(), nil
}