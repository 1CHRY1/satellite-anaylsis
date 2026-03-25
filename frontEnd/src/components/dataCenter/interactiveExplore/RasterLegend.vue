<template>
  <div v-if="config" class="raster-legend-container">
    <div class="legend-header">
      <div class="legend-title" :title="displayTitle">{{ displayTitle }}</div>
      <div class="legend-subtitle" v-if="!isUHI">
        {{ config.min.toFixed(2) }} ~ {{ config.max.toFixed(2) }}
      </div>
    </div>
    <div class="legend-content" :class="{ 'center-content': !isUHI }">
      <div v-if="isUHI" class="legend-label-container discrete">
        <div class="legend-label-item">
          <span class="legend-dot uhi-hot"></span>
          <span class="legend-label uhi-hot">热岛 (1.0)</span>
        </div>
        <div class="legend-label-item">
          <span class="legend-dot uhi-cold"></span>
          <span class="legend-label uhi-cold">冷岛 (-1.0)</span>
        </div>
      </div>
      <div v-else class="legend-label-container continuous">
        <span class="legend-value">{{ config.max.toFixed(2) }}</span>
        <span class="legend-value">{{ config.min.toFixed(2) }}</span>
      </div>
      <div class="legend-gradient-wrapper">
        <div class="legend-gradient" :style="gradientStyle"></div>
      </div>
    </div>
  </div>
</template>
<script setup lang="ts">
import { computed } from 'vue'
import type { RasterConfig } from './shared'

const props = defineProps<{
  config: RasterConfig | null
}>()

// Map color names to CSS gradients (based on common colormaps)
const colormapGradients: Record<string, string> = {
  'rdylgn': 'linear-gradient(to top, #a50026, #d73027, #f46d43, #fdae61, #fee08b, #ffffbf, #d9ef8b, #a6d96a, #66bd63, #1a9850, #006837)',
  'rdylgn_r': 'linear-gradient(to top, #006837, #1a9850, #66bd63, #a6d96a, #d9ef8b, #ffffbf, #fee08b, #fdae61, #f46d43, #d73027, #a50026)',
  'ylgn': 'linear-gradient(to top, #004529, #006837, #238b45, #41ab5d, #78c679, #addd8e, #d9f0a3, #f7fcb9, #ffffe5)',
  'ylgn_r': 'linear-gradient(to top, #ffffe5, #f7fcb9, #d9f0a3, #addd8e, #78c679, #41ab5d, #238b45, #006837, #004529)',
  'coolwarm': 'linear-gradient(to top, #3b4cc0, #6788ee, #9abbff, #c9d7f0, #edd1d2, #f7a889, #e26952, #b40426)',
  'jet': 'linear-gradient(to top, #00008f, #0000ff, #007fff, #00ffff, #7fff7f, #ffff00, #ff7f00, #ff0000, #7f0000)',
  'magma': 'linear-gradient(to top, #000004, #140b35, #3b0f70, #641a80, #8c2981, #b73779, #de4968, #f66e5c, #fe9444, #ffb62b, #fcfdbf)',
  'terrain': 'linear-gradient(to top, #3333ff, #00a000, #ffff00, #a0522d, #ffffff)',
  'rgb': 'linear-gradient(to top, #000, #fff)'
}

const gradientStyle = computed(() => {
  if (!props.config) return {}
  const themeName = props.config.themeName.toLowerCase()
  let color = props.config.color
  
  // NDVI 使用黄绿调
  if (themeName.includes('ndvi')) {
    color = 'ylgn_r' // 通常高值（植被）是绿色，放在顶部
  }
  
  const gradient = colormapGradients[color] || colormapGradients['rdylgn']
  return {
    background: gradient
  }
})

const isUHI = computed(() => {
  if (!props.config) return false
  const name = props.config.themeName.toLowerCase()
  // 只有包含 uhi 时才是双值，ndvi 虽然也是 -1 到 1，但它是连续的
  return name.includes('uhi')
})

const displayTitle = computed(() => {
  if (!props.config) return ''
  const name = props.config.themeName.toLowerCase()
  if (name.includes('ndvi')) return 'NDVI 植被指数'
  if (name.includes('lst')) return '地表温度 (LST)'
  if (name.includes('uhi')) return '热岛强度分析'
  return props.config.themeName
})
</script>

<style scoped>
.raster-legend-container {
  padding: 12px;
  background: rgba(15, 23, 42, 0.75);
  border: 1px solid rgba(255, 255, 255, 0.15);
  border-radius: 8px;
  color: #fff;
  font-family: 'Inter', -apple-system, sans-serif;
  width: 150px; /* 稍微再宽一点 */
  pointer-events: auto;
  box-shadow: 0 8px 32px rgba(0, 0, 0, 0.6);
  backdrop-filter: blur(12px);
  user-select: none;
  transition: all 0.3s ease;
}

.legend-header {
  margin-bottom: 12px;
  border-bottom: 1px solid rgba(255, 255, 255, 0.1);
  padding-bottom: 8px;
}

.legend-title {
  font-size: 14px;
  font-weight: 600;
  text-align: center;
  color: #f8fafc;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
  cursor: move;
}

.legend-subtitle {
  font-size: 10px;
  text-align: center;
  color: #94a3b8;
  margin-top: 4px;
}

.legend-content {
  display: flex;
  height: 140px;
  gap: 12px;
  align-items: stretch;
}

/* 居中样式 */
.legend-content.center-content {
  justify-content: center;
}

.legend-label-container {
  display: flex;
  flex-direction: column;
  justify-content: space-between;
  align-items: flex-end;
  /* flex: 1; 在居中模式下不占满 */
}

.legend-label-container.continuous {
  flex: 0 0 auto; /* 核心：不占满宽度，配合 parent 的 justify-content center */
  min-width: 40px;
}

.legend-label-container.discrete {
  flex: 1;
}

.legend-label-item {
  display: flex;
  align-items: center;
  gap: 4px;
}

.legend-dot {
  width: 6px;
  height: 6px;
  border-radius: 50%;
}

.legend-dot.uhi-hot { background: #ff4d4f; }
.legend-dot.uhi-cold { background: #3b4cc0; }

.legend-value {
  font-size: 11px;
  color: #cbd5e1;
  font-variant-numeric: tabular-nums;
  line-height: 1;
}

.legend-label {
  font-size: 11px;
  font-weight: 500;
}

.legend-label.uhi-hot {
  color: #ff7875;
}

.legend-label.uhi-cold {
  color: #69c0ff;
}

.legend-gradient-wrapper {
  width: 12px;
  height: 100%;
  padding: 1px;
  background: rgba(255, 255, 255, 0.1);
  border-radius: 10px;
  flex: 0 0 auto;
}

.legend-gradient {
  width: 100%;
  height: 100%;
  border-radius: 10px;
}

/* 离散样式的调整 */
.legend-label-container.discrete {
  justify-content: space-around;
  align-items: flex-start;
}
</style>
