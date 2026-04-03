import * as turf from '@turf/turf'
import { computed, ref } from 'vue'
import { showBandSelector, gridData } from './shared'
import type {
    GridData,
    MultiImageInfoType,
    PopupTab,
    SceneMethod,
} from '@/type/interactive-explore/grid'
import type { Grid } from '@/api/http/interactive-explore/grid.type'
import bus from '@/store/bus'
import { grid2bbox } from '@/util/map/gridMaker'

/**
 * 1. 遥感影像Tab
 */

/**
 * 一些共用变量，其他功能也可能用到的
 */
export const scaleRate = ref(1.0)
export const visualLoad = ref(false)
export const selectedBand = ref('')
export const selectedRBand = ref('')
export const selectedGBand = ref('')
export const selectedBBand = ref('')
export const selectedSensor = ref('')

export const useGridScene = () => {
    /**
     * 分辨率选项
     */
    const selectedResolution = ref('')
    const resolutions = computed(() => {
        const result = new Set<string>()
        if (gridData.value.sceneRes?.dataset) {
            console.log(gridData.value, '111')
            for (const category of gridData.value.sceneRes.category) {
                if (gridData.value.sceneRes.dataset[category] === undefined) {
                    console.log(category, '222')
                    console.log(gridData.value.sceneRes.dataset, '222')
                    console.log(gridData.value, '222')
                }
                if (gridData.value.sceneRes.dataset[category].dataList.length > 0) {
                    result.add(gridData.value.sceneRes.dataset[category].label)
                }
            }
        }
        const arr = Array.from(result)
        arr.sort((a, b) => {
            return Number(b) - Number(a)
        })

        return ['全选', ...arr]
    })

    /**
     * 传感器选项
     */
    const sensors = computed(() => {
        let result = new Set<string>()
        result.add('全选')
        if (gridData.value.sceneRes?.dataset) {
            for (const category of gridData.value.sceneRes.category) {
                for (const scene of gridData.value.sceneRes.dataset[category].dataList) {
                    if (
                        selectedResolution.value != '全选' &&
                        gridData.value.sceneRes.dataset[category].label == selectedResolution.value
                    ) {
                        result.add(scene.sensorName)
                    } else if (selectedResolution.value === '全选') {
                        result.add(scene.sensorName)
                    }
                }
            }
        }
        return Array.from(result)
    })
    const handleSensorChange = (value) => {
        if (value === '全选') {
            showBandSelector.value = false
        } else {
            showBandSelector.value = true
        }
    }

    /**
     * 预置选项
     */
    const renderOpts = [
        '真彩色',
        '假彩色',
        'NDVI'
    ]
    const selectedRenderOpt = ref(renderOpts[0])

    /**
     * 波段选项
     */
    const bands = computed(() => {
        let result: string[] = []
        // 用于保存当前传感器的波段映射表
        let currentBandMapper: Record<string, string | number> | null = null
    
        if (selectedSensor.value != '' && gridData.value.sceneRes?.dataset) {
            for (const category of gridData.value.sceneRes.category) {
                for (const scene of gridData.value.sceneRes.dataset[category].dataList) {
                    if (selectedSensor.value && scene.sensorName === selectedSensor.value) {
                        
                        // 获取并保存 bandMapper (假设同一个传感器的 mapper 是一致的，取第一个即可)
                        if (!currentBandMapper && scene.bandMapper) {
                            currentBandMapper = scene.bandMapper
                        }
    
                        scene.images.forEach((bandImg) => {
                            const bandStr = bandImg.band.toString()
                            if (!result.includes(bandStr)) {
                                result.push(bandStr)
                            }
                        })
                    }
                }
            }
        }
    
        // 默认按波段数值大小升序排序
        result.sort((a, b) => {
            return parseInt(a, 10) - parseInt(b, 10)
        })
    
        if (result.length > 0) {
            selectedBand.value = result[0]
        }
    
        if (result.length > 2) {
            let rBand = ''
            let gBand = ''
            let bBand = ''
            let isValidMode = false
    
            // 获取渲染选项，假设值为 '真彩色' 或 '假彩色'
            const mode = selectedRenderOpt?.value 
    
            // 如果存在映射表且选择了模式，则尝试匹配波段
            if (currentBandMapper && mode) {
                const getBandStr = (key: string) => currentBandMapper![key]?.toString()
    
                if (mode === '真彩色') {
                    rBand = getBandStr('Red')
                    gBand = getBandStr('Green')
                    bBand = getBandStr('Blue')
                } else if (mode === '假彩色') {
                    // 常见假彩色 (标准植被假彩色)：R使用近红外(NIR)，G使用红光(Red)，B使用绿光(Green)
                    rBand = getBandStr('NIR')
                    gBand = getBandStr('Red')
                    bBand = getBandStr('Green')
                }

                // 校验：确保读取到了波段，并且这些波段在当前 scene 实际解析出来的 result 数组中存在
                isValidMode = !!(rBand && gBand && bBand && 
                                 result.includes(rBand) && 
                                 result.includes(gBand) && 
                                 result.includes(bBand))
            }
    
            // 如果模式匹配成功且波段齐全，则应用映射；否则按默认排序赋值
            if (isValidMode) {
                selectedRBand.value = rBand
                selectedGBand.value = gBand
                selectedBBand.value = bBand
            } else {
                // 默认兜底方式
                selectedBBand.value = result[0]
                selectedGBand.value = result[1]
                selectedRBand.value = result[2]
            }
        }
    
        return result
    })

    /**
     * 拉伸增强选项
     */
    const stretchMethods = [
        { label: '线性拉伸', value: 'linear' },
        { label: 'γ 拉伸', value: 'gamma' },
        { label: '标准差拉伸', value: 'standard' },
    ]
    type StretchMethod = 'linear' | 'gamma' | 'standard'
    const selectedStretchMethod = ref<StretchMethod>('gamma')
    const enableDraggable = ref(true)

    const handleStretchMethodChange = () => {
        switch (selectedStretchMethod.value) {
            case 'linear':
                scaleRate.value = 0
                break
            case 'gamma':
                scaleRate.value = 1
                break
            case 'standard':
                scaleRate.value = 0
                break
            default:
                scaleRate.value = 1
        }
    }

    const scaleRateFormatter = (value: number) => {
        // return `${value}级`
        return `${value}`
    }

    const handleScaleMouseUp = () => (enableDraggable.value = true)

    const handleScaleMouseDown = () => (enableDraggable.value = false)

    const onAfterScaleRateChange = (scale_rate: number) => {
        console.log(scale_rate)
    }

    /**
     * 遥感影像可视化函数
     */
    const handleSceneVisualize = () => {
        const { rowId, columnId, resolution } = gridData.value
        const gridInfo = {
            rowId,
            columnId,
            resolution,
        }
        if (!gridData.value.sceneRes?.dataset) {
            return
        }
        // 所有的它都想看
        if (showBandSelector.value === false) {
            const rgbImageData: MultiImageInfoType[] = []

            const gridAllScenes: Grid.SceneDetail[] = []
            // gridData.value.scenes
            // 分辨率指定、传感器全选在上面
            if (selectedResolution.value && selectedResolution.value !== '全选') {
                for (const category of gridData.value.sceneRes.category) {
                    for (const scene of gridData.value.sceneRes.dataset[category].dataList) {
                        if (
                            gridData.value.sceneRes.dataset[category].label ===
                            selectedResolution.value
                        ) {
                            gridAllScenes.push(scene)
                        }
                    }
                }
            } else {
                // 分辨率全选，传感器全选
                for (const category of gridData.value.sceneRes.category) {
                    for (const scene of gridData.value.sceneRes.dataset[category].dataList) {
                        gridAllScenes.push(scene)
                    }
                }
            }

            // Process each band (R, G, B)
            const bbox = grid2bbox(columnId, rowId, resolution)
            const targetPolygon = turf.bboxPolygon(bbox as [number, number, number, number])

            for (let sceneInfo of gridAllScenes) {
                const isCovered = turf.booleanContains(sceneInfo.boundingBox, targetPolygon)
                if (!isCovered) continue
                let redPath = ''
                let greenPath = ''
                let bluePath = ''

                // 这里用bandmapper
                // console.log(sceneInfo.bandMapper)
                for (let bandImg of sceneInfo.images) {
                    // 后端返回的BandMapper如果是单波段的话，Red Green 和 Blue相同
                    if (sceneInfo.bandMapper.Red == bandImg.band) {
                        redPath = bandImg.bucket + '/' + bandImg.tifPath
                    }
                    if (sceneInfo.bandMapper.Green == bandImg.band) {
                        greenPath = bandImg.bucket + '/' + bandImg.tifPath
                    }
                    if (sceneInfo.bandMapper.Blue == bandImg.band) {
                        bluePath = bandImg.bucket + '/' + bandImg.tifPath
                    }
                }
                rgbImageData.push({
                    sceneId: sceneInfo.sceneId,
                    sensorName: sceneInfo.sensorName,
                    productName: sceneInfo.sensorName + '-' + sceneInfo.productName,
                    dataType: 'satellite',
                    time: sceneInfo.sceneTime,
                    redPath: redPath,
                    greenPath: greenPath,
                    bluePath: bluePath,
                    nodata: sceneInfo.noData,
                    bandMapper: sceneInfo.bandMapper,
                    images: sceneInfo.images,
                    cloudPath:
                        sceneInfo.cloudPath && sceneInfo.bucket
                            ? `${sceneInfo.bucket}/${sceneInfo.cloudPath}`
                            : undefined,
                })
            }
            console.log('rgbImageData', rgbImageData)

            bus.emit(
                'cubeVisualize',
                rgbImageData,
                gridInfo,
                selectedStretchMethod.value,
                scaleRate.value,
                'rgb',
            )
        } else {
            // 针对具体传感器、具体波段组合
            const rgbImageData: MultiImageInfoType[] = []
            const filteredScene: Grid.SceneDetail[] = []

            // 【新增】判断当前是否为 NDVI 模式
            const isNDVIMode = selectedRenderOpt?.value === 'NDVI'

            for (const category of gridData.value.sceneRes.category) {
                for (const scene of gridData.value.sceneRes.dataset[category].dataList) {
                    // 分辨率全选，传感器全选和分辨率指定、传感器全选在上面
                    if (selectedResolution.value == '全选' && selectedSensor.value != '全选') {
                        // 分辨率全选，传感器指定
                        if (scene.sensorName === selectedSensor.value) {
                            filteredScene.push(scene)
                        }
                    } else if (
                        selectedResolution.value != '全选' &&
                        selectedSensor.value != '全选'
                    ) {
                        // 分辨率指定，传感器指定
                        if (
                            gridData.value.sceneRes.dataset[category].label ===
                                selectedResolution.value &&
                            scene.sensorName === selectedSensor.value
                        ) {
                            filteredScene.push(scene)
                        }
                    }
                }
            }
            const bbox = grid2bbox(columnId, rowId, resolution)
            const targetPolygon = turf.bboxPolygon(bbox as [number, number, number, number])
            // Process each band (R, G, B)
            for (let scene of filteredScene) {
                const isCovered = turf.booleanContains(scene.boundingBox, targetPolygon)
                if (!isCovered) continue
                let redPath = ''
                let greenPath = ''
                let bluePath = ''

                // 【新增】判断：如果是NDVI计算，自动拉取所需的特定波段
                if (isNDVIMode) {
                    // NDVI 需要近红外 (NIR) 和红光 (Red) 波段参与计算
                    const nirBand = scene.bandMapper?.NIR
                    const redBand = scene.bandMapper?.Red

                    scene.images.forEach((bandImg) => {
                        // 这里约定：将 Red 放入 redPath，将 NIR 放入 greenPath 以传递给下级进行运算
                        if (bandImg.band == redBand || bandImg.band == Number(redBand)) {
                            redPath = bandImg.bucket + '/' + bandImg.tifPath
                        }
                        if (bandImg.band == nirBand || bandImg.band == Number(nirBand)) {
                            greenPath = bandImg.bucket + '/' + bandImg.tifPath
                        }
                    })
                } else {
                    // 这里用用户选的
                    scene.images.forEach((bandImg) => {
                        console.log(bandImg, 'bandImg')
                        if (bandImg.band == Number(selectedRBand.value)) {
                            redPath = bandImg.bucket + '/' + bandImg.tifPath
                        }
                        if (bandImg.band == Number(selectedGBand.value)) {
                            greenPath = bandImg.bucket + '/' + bandImg.tifPath
                        }
                        if (bandImg.band == Number(selectedBBand.value)) {
                            bluePath = bandImg.bucket + '/' + bandImg.tifPath
                        }
                    })
                }

                rgbImageData.push({
                    sceneId: scene.sceneId,
                    time: scene.sceneTime,
                    sensorName: scene.sensorName,
                    productName: scene.sensorName + '-' + scene.productName,
                    dataType: 'satellite',
                    redPath: redPath,
                    greenPath: greenPath,
                    bluePath: bluePath,
                    nodata: scene.noData,
                    bandMapper: scene.bandMapper,
                    images: scene.images,
                    cloudPath:
                        scene.cloudPath && scene.bucket
                            ? `${scene.bucket}/${scene.cloudPath}`
                            : undefined,
                })
            }
            console.log('rgbImageData', rgbImageData)
            const emitMode = isNDVIMode ? 'ndvi' : 'rgb'
            bus.emit(
                'cubeVisualize',
                rgbImageData,
                gridInfo,
                selectedStretchMethod.value,
                scaleRate.value,
                emitMode,
            )
        }

        bus.emit('openTimeline')
        visualLoad.value = true
    }

    return {
        handleSceneVisualize,
        handleScaleMouseDown,
        handleScaleMouseUp,
        scaleRateFormatter,
        onAfterScaleRateChange,
        handleSensorChange,
        scaleRate,
        visualLoad,
        enableDraggable,
        selectedResolution,
        resolutions,
        selectedSensor,
        sensors,
        selectedBand,
        selectedRBand,
        selectedGBand,
        selectedBBand,
        bands,
        renderOpts,
        selectedRenderOpt,
        stretchMethods,
        selectedStretchMethod,
        handleStretchMethodChange,
    }
}
