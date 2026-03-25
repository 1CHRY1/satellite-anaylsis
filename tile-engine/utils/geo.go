package utils

import (
	"math"
)

const (
	// 地球半周长 (EPSG:3857)
	EarthHalfCircumference = 20037508.342789244
)

// TileBounds 存储瓦片的物理和像素信息
type TileBounds struct {
	Z, X, Y    int
	XMin, YMin float64 // EPSG:3857 最小坐标 (左下)
	XMax, YMax float64 // EPSG:3857 最大坐标 (右上)
	Res        float64 // 屏幕上 1 像素代表实际多少米 (米/像素)
}

// CalcTileBounds3857 计算瓦片在 Web Mercator (3857) 下的物理边界
func CalcTileBounds3857(z, x, y int) TileBounds {
	// 整个地球宽度
	earthWidth := EarthHalfCircumference * 2

	// 当前层级下一张瓦片的物理跨度(米)
	tileSizeMeters := earthWidth / math.Exp2(float64(z))

	// 计算绝对坐标 (注意：瓦片的 Y 轴是朝下的，但地理坐标 Y 轴朝上)
	xMin := -EarthHalfCircumference + (float64(x) * tileSizeMeters)
	yMax := EarthHalfCircumference - (float64(y) * tileSizeMeters)
	xMax := xMin + tileSizeMeters
	yMin := yMax - tileSizeMeters

	res := tileSizeMeters / 256.0

	return TileBounds{
		Z: z, X: x, Y: y,
		XMin: xMin, YMin: yMin, XMax: xMax, YMax: yMax,
		Res: res,
	}
}

// CalcTileBBox4326 生成后端 Java 接口所需的 WGS84 (EPSG:4326) 边界框
// 返回一维数组: [minLon(左下经度), minLat(左下纬度), maxLon(右上经度), maxLat(右上纬度)]
func CalcTileBBox4326(z, x, y int) []float64 {
	n := math.Exp2(float64(z))

	// 计算经纬度的匿名函数
	getLonLat := func(tx, ty float64) (float64, float64) {
		lon := (tx/n)*360.0 - 180.0
		latRad := math.Atan(math.Sinh(math.Pi * (1 - 2*ty/n)))
		lat := latRad * 180.0 / math.Pi
		return lon, lat
	}

	// 瓦片坐标系原点在左上角
	minLon, maxLat := getLonLat(float64(x), float64(y))     // 左上角坐标
	maxLon, minLat := getLonLat(float64(x+1), float64(y+1)) // 右下角坐标

	return []float64{minLon, minLat, maxLon, maxLat}
}
