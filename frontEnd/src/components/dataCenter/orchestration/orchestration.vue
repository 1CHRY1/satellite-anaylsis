<template>
  <div class="relative flex flex-1 h-full flex-row bg-black overflow-hidden">
    <subtitle class="z-10 absolute" style="margin-top: 60px;" />
    
    <!-- Left Interaction Panel (Standard Project Layout) -->
    <div class="absolute left-16 z-10 h-[calc(100vh-100px)] p-4 text-gray-200"
         :class="showPanel ? 'w-[545px]' : 'w-16 transition-all duration-300'">
      
      <button @click="showPanel = !showPanel" 
              class="absolute top-1/2 right-0 -translate-y-1/2 h-12 w-6 text-white rounded-l-lg shadow-lg items-center justify-center transition-all z-10"
              :class="showPanel ? 'bg-blue-600 hover:bg-blue-500' : 'bg-gray-800 hover:bg-gray-700'">
        <ChevronRightIcon :size="16" class="transition-transform duration-300" :class="{ 'transform rotate-180': showPanel }" />
      </button>

      <div v-if="showPanel" class="h-full flex flex-col">
          <section class="panel-section ml-2 mr-2 mb-2 shrink-0">
                <div class="flex justify-between items-center bg-gray-900/40 p-3 rounded-xl border border-gray-800/50">
                    <div class="flex items-center gap-3">
                        <div class="section-icon-large text-2xl">🛠️</div>
                        <span class="text-white font-bold text-lg tracking-wider">流程编排</span>
                    </div>
                     <div class="mode-toggle-container flex items-center p-1 bg-black/60 rounded-full border border-gray-700/50 shadow-inner">
                        <button 
                            @click="isDesignMode = false"
                            class="flex items-center gap-1.5 px-4 py-1.5 rounded-full transition-all duration-300 text-xs font-medium"
                            :class="!isDesignMode ? 'bg-blue-600 text-white shadow-lg shadow-blue-900/40' : 'text-gray-400 hover:text-gray-200'"
                        >
                            <PlayIcon :size="12" /> 执行
                        </button>
                        <button 
                            @click="isDesignMode = true"
                            class="flex items-center gap-1.5 px-4 py-1.5 rounded-full transition-all duration-300 text-xs font-medium"
                            :class="isDesignMode ? 'bg-green-600 text-white shadow-lg shadow-green-900/40' : 'text-gray-400 hover:text-gray-200'"
                        >
                            <SettingsIcon :size="12" /> 设计
                        </button>
                        
                        <!-- Premium New Workflow Button integrated into row -->
                        <div v-if="isDesignMode" class="w-[1px] h-4 bg-gray-700 mx-2"></div>
                        <button 
                            v-if="isDesignMode" 
                            @click="createNewWorkflow"
                            class="new-workflow-btn flex items-center gap-1.5 px-4 py-1.5 rounded-full transition-all duration-300 text-xs font-bold text-blue-300 hover:text-white"
                        >
                            <PlusIcon :size="12" /> 新建流程
                        </button>
                    </div>
                </div>
           </section>

         <div class="custom-panel px-2 h-[calc(100%-60px)]">
            <dv-border-box12 class="!h-full">
                <div class="main-container h-full flex flex-col overflow-hidden p-4 space-y-4">
                    
                    <!-- 1. Case Library -->
                    <section class="panel-section shrink-0">
                        <div class="section-header">
                            <div class="section-icon"><ListIcon :size="18" /></div>
                            <h2 class="section-title">业务案例库</h2>
                        </div>
                        <div class="grid grid-cols-2 gap-2 mt-2 max-h-[160px] overflow-y-auto pr-1 custom-scrollbar">
                            <div v-for="wf in workflowList" :key="wf.id"
                                 @click="selectWorkflow(wf)"
                                 class="p-2 rounded-lg border cursor-pointer transition-all duration-300 flex flex-col gap-1"
                                 :class="selectedWorkflow?.workflowId === wf.id ? 'bg-blue-600/20 border-blue-400 shadow-[0_0_10px_rgba(59,130,246,0.2)]' : 'bg-gray-800/40 border-gray-700 hover:border-gray-500'">
                                <div class="text-white text-sm font-bold truncate">{{ wf.name }}</div>
                                <div class="text-[11px] text-gray-400 line-clamp-1 italic">{{ wf.description }}</div>
                            </div>
                        </div>
                    </section>

                    <!-- 2. Workflow Visualization (VueFlow) -->
                    <section class="panel-section flex-1 min-h-[300px] flex flex-col overflow-hidden bg-gray-950/40 rounded-xl border border-gray-800 shadow-inner">
                         <div class="flex-1 relative">
                            <div v-if="isDesignMode" class="absolute top-2 right-2 z-20 flex flex-col gap-2">
                                <el-popover placement="left" :width="300" trigger="click" popper-class="palette-popper">
                                    <template #reference>
                                        <el-button type="primary" circle size="small"><PlusIcon :size="16" /></el-button>
                                    </template>
                                    <div class="palette-container p-4 max-h-[500px] overflow-y-auto custom-scrollbar bg-gray-900/90 backdrop-blur-md rounded-xl border border-gray-700">
                                        <div class="palette-section mb-6">
                                            <div class="palette-group-title text-blue-400">
                                                <BoxIcon :size="16" /> 模型服务
                                            </div>
                                            <div class="grid grid-cols-1 gap-2 mt-2">
                                                <div v-for="m in paletteModels" :key="m.id" 
                                                     @click="addNewNode(m, 'MODEL')"
                                                     class="palette-item m-node">
                                                    {{ m.name }}
                                                </div>
                                            </div>
                                        </div>
                                        
                                        <div class="palette-section mb-6">
                                            <div class="palette-group-title text-green-400">
                                                <DatabaseIcon :size="16" /> 工具集
                                            </div>
                                            <div class="grid grid-cols-1 gap-2 mt-2">
                                                <div v-for="t in paletteTools" :key="t.toolId" 
                                                     @click="addNewNode(t, 'TOOL')"
                                                     class="palette-item t-node">
                                                    {{ t.toolName }}
                                                </div>
                                            </div>
                                        </div>

                                        <div class="palette-section mb-6">
                                            <div class="palette-group-title text-orange-400">
                                                <DatabaseIcon :size="16" /> 数据服务集合
                                            </div>
                                            <div class="grid grid-cols-1 gap-2 mt-2">
                                                <div v-for="d in paletteDataServices" :key="d.id" 
                                                     @click="addNewNode(d, 'DATA')"
                                                     class="palette-item d-node">
                                                    {{ d.name }}
                                                </div>
                                            </div>
                                        </div>

                                        <div class="palette-section mb-2">
                                            <div class="palette-group-title text-purple-400">
                                                <MonitorIcon :size="16" /> 可视化服务
                                            </div>
                                            <div class="grid grid-cols-1 gap-2 mt-2">
                                                <div v-for="v in paletteVisServices" :key="v.id" 
                                                     @click="addNewNode(v, 'VISUALIZATION')"
                                                     class="palette-item v-node">
                                                    {{ v.methodName }}
                                                </div>
                                            </div>
                                        </div>
                                    </div>
                                </el-popover>
                            </div>

                            <VueFlow
                                v-model="elements"
                                :fit-view-on-init="true"
                                :default-viewport="{ x: 50, y: 50, zoom: 0.5 }"
                                @node-click="onNodeClick"
                                @connect="onConnect"
                                :nodes-draggable="isDesignMode"
                                :nodes-connectable="isDesignMode"
                                :elements-selectable="true"
                                :snap-to-grid="true"
                                :snap-grid="[15, 15]"
                                class="bg-transparent"
                            >
                                <template #node-custom="{ label, data, id }">
                                    <div class="custom-workflow-node" :class="{ 'is-selected': selectedNode?.id === id }">
                                        <Handle type="target" :position="Position.Top" />
                                        <div class="node-content">
                                            <div class="node-label">{{ label }}</div>
                                            <div v-if="data?.type" class="node-type-tag" :class="data.type.toLowerCase()">
                                                {{ data.type }}
                                            </div>
                                        </div>
                                        <Handle type="source" :position="Position.Bottom" />
                                    </div>
                                </template>

                                <Background pattern-color="#1e293b" :gap="20" />
                                <Controls />
                            </VueFlow>
                         </div>
                    </section>

                    <!-- 3. Node Parameters -->
                    <section v-if="selectedNode" class="panel-section shrink-0 border-t border-gray-800 pt-3">
                         <div class="section-header flex justify-between">
                            <div class="flex items-center gap-2">
                                <div class="section-icon"><SettingsIcon :size="14" /></div>
                                <h2 class="section-title">节点: {{ selectedNode.name }}</h2>
                            </div>
                            <div class="flex items-center gap-2">
                                <span class="text-[9px] text-yellow-500 font-mono">ID: {{ selectedNode.id }}</span>
                                <el-button v-if="isDesignMode" type="danger" size="small" circle @click="deleteNode(selectedNode.id)">
                                    <TrashIcon :size="12" />
                                </el-button>
                            </div>
                         </div>
                         <div class="grid grid-cols-2 gap-3 mt-3 max-h-[220px] overflow-y-auto pr-1 custom-scrollbar">
                            <div v-for="field in nodeInputs" :key="field.fieldName" class="flex flex-col gap-1">
                                <label class="text-[12px] text-gray-400 flex items-center justify-between">
                                    {{ field.description }}
                                    <span v-if="isRef(selectedNode.inputParams?.[field.fieldName])" class="text-blue-400 text-[10px] bg-blue-900/30 px-1 rounded border border-blue-800">变量</span>
                                </label>
                                <el-select 
                                    v-if="field.fieldName === 'regionId'"
                                    :model-value="getFieldValue(field.fieldName)"
                                    @update:model-value="(val) => setFieldValue(field.fieldName, val)"
                                    placeholder="请选择区域"
                                    size="default"
                                    class="workflow-input-field">
                                    <el-option label="济南市 (370100)" :value="370100" />
                                    <el-option label="历下区 (370102)" :value="370102" />
                                    <el-option label="南京市 (320100)" :value="320100" />
                                </el-select>
                                <el-select 
                                    v-else-if="field.fieldName === 'resolution'"
                                    :model-value="getFieldValue(field.fieldName)"
                                    @update:model-value="(val) => setFieldValue(field.fieldName, val)"
                                    placeholder="请选择分辨率"
                                    size="default"
                                    class="workflow-input-field">
                                    <el-option label="2米" :value="2" />
                                    <el-option label="10米" :value="10" />
                                    <el-option label="30米" :value="30" />
                                </el-select>
                                <el-input 
                                    v-else
                                    :model-value="getFieldValue(field.fieldName)"
                                    @update:model-value="(val) => setFieldValue(field.fieldName, val)"
                                    size="default"
                                    :placeholder="field.example"
                                    :disabled="isRef(selectedNode.inputParams?.[field.fieldName]) && !isGlobalRef(selectedNode.inputParams?.[field.fieldName])"
                                    class="workflow-input-field" />
                            </div>
                         </div>
                    </section>
                    <div v-else class="text-[10px] text-gray-500 italic text-center py-2">点击视图中的节点以配置参数</div>

                    <!-- 4. Execution & Logs / Save (Design Mode) -->
                    <section class="panel-section shrink-0 pt-2">
                        <div v-if="!isDesignMode" class="flex gap-2">
                            <el-button type="primary" size="default" :loading="isExecuting" @click="runWorkflow" class="flex-1 font-bold shadow-lg shadow-blue-900/20">
                                启动编排任务
                            </el-button>
                            <el-button size="default" @click="resetWorkflow" class="!bg-gray-800 !border-gray-700 !text-gray-300">
                                重置
                            </el-button>
                        </div>
                        <div v-else class="flex gap-2">
                            <el-button type="success" size="default" @click="saveWorkflow" class="flex-1 font-bold shadow-lg shadow-green-900/20">
                                <DownloadIcon :size="14" class="mr-1" /> 保存并导出
                            </el-button>
                        </div>
                        
                        <div v-if="logs.length" class="mt-4 bg-black/60 rounded-lg border border-gray-800/50 p-3 text-[13px] h-48 overflow-y-auto font-mono custom-scrollbar">
                             <div class="text-[11px] text-gray-500 border-b border-gray-800 pb-1 mb-2 flex items-center gap-1">
                                <TerminalIcon :size="12" /> 执行日志
                             </div>
                             <div v-for="(log, idx) in logs" :key="idx" :class="log.type === 'error' ? 'text-red-400' : 'text-green-400/90'" class="mb-1 leading-relaxed">
                                <span class="opacity-50 mr-2">[{{ log.time }}]</span> {{ log.msg }}
                             </div>
                        </div>
                    </section>

                </div>
            </dv-border-box12>
         </div>
      </div>
    </div>

    <!-- Map Background -->
    <MapComp class="flex-1" :style="'local'" :proj="'globe'" :isPicking="isPicking" />
  </div>
</template>

<script setup lang="ts">
import { ref, onMounted } from 'vue'
import MapComp from '@/components/feature/map/mapComp.vue'
import subtitle from '../subtitle.vue'
import { 
    ChevronRightIcon, PlayIcon, ListIcon, TerminalIcon, SettingsIcon,
    PlusIcon, TrashIcon, DatabaseIcon, BoxIcon, MonitorIcon, DownloadIcon
} from 'lucide-vue-next'
import { BorderBox12 as DvBorderBox12 } from '@kjgl77/datav-vue3'
import { VueFlow, Handle, Position, MarkerType } from '@vue-flow/core'
import { Background } from '@vue-flow/background'
import { Controls } from '@vue-flow/controls'
import '@vue-flow/core/dist/style.css'
import '@vue-flow/core/dist/theme-default.css'
import '@vue-flow/controls/dist/style.css'

import { WorkflowEngine } from '@/util/workflow/engine'
import type { WorkflowConfig } from '@/util/workflow/types'
import remoteDemo from '@/util/workflowCase/workflow_remote.json'
import parallelDemo from '@/util/workflowCase/workflow_parallel.json'
import conditionalDemo from '@/util/workflowCase/workflow_conditional.json'
import nocloudDemo from '@/util/workflowCase/workflow_nocloud.json'
import uhiDemo from '@/util/workflowCase/workflow_uhi.json'
import { getModels, getMethods } from '@/api/http/analysis/analysis.api'
import { getAllTools } from '@/api/http/tool/tool.api'
import { getMethLibPage } from '@/api/http/analytics-display/methlib.api'

const isDesignMode = ref(false)
const showPanel = ref(true)
const isPicking = ref(false)
const isExecuting = ref(false)
const selectedWorkflow = ref<any>(null)
const modelServerEndPoint = ref('')

// Fetch endpoint from config
onMounted(async () => {
    try {
        // Use global config if available
        const conf = (window as any)._CONFIG || {}
        modelServerEndPoint.value = conf.modelServer || 'http://223.2.47.44:8999'
    } catch (e) {
        modelServerEndPoint.value = 'http://223.2.47.44:8999'
    }
})

// Palette data
const paletteModels = ref<any[]>([])
const paletteTools = ref<any[]>([])
const paletteDataServices = ref<any[]>([])
const paletteVisServices = ref<any[]>([])

const workflowList = ref([
    { id: uhiDemo.workflowId, name: uhiDemo.workflowName, description: uhiDemo.workflowDescription, data: uhiDemo as unknown as WorkflowConfig },
    { id: nocloudDemo.workflowId, name: nocloudDemo.workflowName, description: nocloudDemo.workflowDescription, data: nocloudDemo as unknown as WorkflowConfig },
    { id: remoteDemo.workflowId, name: remoteDemo.workflowName, description: remoteDemo.workflowDescription, data: remoteDemo as WorkflowConfig },
    { id: parallelDemo.workflowId, name: parallelDemo.workflowName, description: parallelDemo.workflowDescription, data: parallelDemo as unknown as WorkflowConfig },
    { id: conditionalDemo.workflowId, name: conditionalDemo.workflowName, description: conditionalDemo.workflowDescription, data: conditionalDemo as unknown as WorkflowConfig }
])

const elements = ref<any[]>([])
const selectedNode = ref<any>(null)
const nodeInputs = ref<any[]>([])
const logs = ref<{time: string, msg: string, type: 'info' | 'error'}[]>([])

const addLog = (msg: string, type: 'info' | 'error' = 'info') => {
    logs.value.push({
        time: new Date().toLocaleTimeString(),
        msg,
        type
    })
    // Auto scroll to bottom
    setTimeout(() => {
        const container = document.querySelector('.custom-scrollbar')
        if (container) container.scrollTop = container.scrollHeight
    }, 100)
}

const globalInputs = ref<any>({})

function initGlobalInputs(wf: any) {
    const inputs: any = {}
    if (!wf || !wf.inputs) return
    
    for (const nodeId in wf.inputs) {
        const nodeInputsDef = wf.inputs[nodeId]
        nodeInputsDef.forEach((inputObj: any) => {
            if (!inputs[inputObj.name]) inputs[inputObj.name] = {}
            inputObj.fields.forEach((field: any) => {
                let val = field.example || field.defaultValue
                inputs[inputObj.name][field.fieldName] = val
            })
        })
    }
    globalInputs.value = inputs
}

const isRef = (val: any) => typeof val === 'string' && val.startsWith('${')
const isGlobalRef = (val: any) => typeof val === 'string' && val.startsWith('${workflow.input.')

function getFieldValue(fieldName: string) {
    if (!selectedNode.value) return ''
    const val = selectedNode.value.inputParams[fieldName]
    if (isGlobalRef(val)) {
        const path = val.replace('${workflow.input.', '').replace('}', '').split('.')
        let current = globalInputs.value
        for (const p of path) {
            if (current === undefined) return undefined
            current = current[p]
        }
        return current
    }
    return val
}

function setFieldValue(fieldName: string, newVal: any) {
    if (!selectedNode.value) return
    const val = selectedNode.value.inputParams[fieldName]
    if (isGlobalRef(val)) {
        const path = val.replace('${workflow.input.', '').replace('}', '').split('.')
        let current = globalInputs.value
        for (let i = 0; i < path.length - 1; i++) {
            if (!current[path[i]]) current[path[i]] = {}
            current = current[path[i]]
        }
        current[path[path.length - 1]] = newVal
    } else {
        selectedNode.value.inputParams[fieldName] = newVal
    }
}

function onNodeClick({ node }: { node: any }) {
    if (!selectedWorkflow.value) return
    
    const nodeConfig = selectedWorkflow.value.dagJson.nodes.find((n: any) => n.id === node.id)
    if (nodeConfig) {
        if (!nodeConfig.inputParams) nodeConfig.inputParams = {}
        
        selectedNode.value = nodeConfig
        const inputDef = selectedWorkflow.value.inputs[node.id] || []
        const fields = inputDef[0]?.fields || []
        nodeInputs.value = fields
    }
}

function selectWorkflow(wf: any) {
    selectedWorkflow.value = JSON.parse(JSON.stringify(wf.data))
    initGlobalInputs(selectedWorkflow.value)
    selectedNode.value = null
    nodeInputs.value = []
    logs.value = []
    transformToFlow()
}

function transformToFlow() {
    if (!selectedWorkflow.value) return
    
    const nodes = selectedWorkflow.value.dagJson.nodes.map((node: any, index: number) => {
        // Smart positioning: detect parallel nodes
        let x = 50
        let y = 30 + index * 100
        
        if (selectedWorkflow.value.workflowId === 'workflow-parallel-demo') {
            if (node.id === 'node-parallel-1') { x = -50; y = 130 }
            if (node.id === 'node-parallel-2') { x = 150; y = 130 }
            if (node.id === 'node-merge') { x = 50; y = 230 }
        } else if (selectedWorkflow.value.workflowId === 'workflow-condition-demo') {
            if (node.id === 'node-branch-high') { x = -50; y = 130 }
            if (node.id === 'node-branch-low') { x = 150; y = 130 }
        }

        return {
            id: node.id,
            label: node.name,
            type: 'custom',
            data: { type: node.metadata?.serviceType || 'REST' },
            position: { x, y }
        }
    })
    
    const edges = selectedWorkflow.value.dagJson.edges.map((edge: any) => {
        const targetId = Array.isArray(edge.target) ? edge.target[0] : edge.target
        return {
            id: edge.id,
            source: edge.source,
            target: targetId,
            animated: false,
            label: edge.type === 'CONDITION' ? 'If Match' : '',
            labelStyle: { fill: '#3b82f6', fontWeight: 700, fontSize: '9px' },
            markerEnd: MarkerType.ArrowClosed,
            style: { stroke: '#475569', strokeWidth: 2 }
        }
    })
    
    elements.value = [...nodes, ...edges]
}

async function runWorkflow() {
    if (!selectedWorkflow.value) return
    
    isExecuting.value = true
    logs.value = []
    addLog(`编排任务开始: ${selectedWorkflow.value.workflowName}`)
    
    // Dynamically collect base inputs from the workflow's initial node(s) configurations
    // In this simplified engine, we can pass the entire workflow config, 
    // and the engine will use the node's own inputParams (which are now editable via v-model).
    const engine = new WorkflowEngine(selectedWorkflow.value, globalInputs.value, {
        onLog: (msg, type) => addLog(msg, type),
        onStateChange: (state) => {
            elements.value = elements.value.map(el => {
                if (state.status[el.id]) {
                    const status = state.status[el.id]
                    let borderColor = '#3b82f6'
                    let animated = false
                    let stroke = '#475569'
                    
                    if (status === 'running') {
                        borderColor = '#60a5fa'
                        stroke = '#60a5fa'
                        animated = true
                    } else if (status === 'success') {
                        borderColor = '#10b981'
                        stroke = '#10b981'
                    } else if (status === 'failed') {
                        borderColor = '#ef4444'
                        stroke = '#ef4444'
                    }
                    
                    if (el.source) return { ...el, animated, style: { ...el.style, stroke } }
                    
                    return { 
                        ...el, 
                        style: { ...el.style, borderColor } 
                    }
                }
                return el
            })
        }
    })
    
    try {
        await engine.execute()
        const finalState = engine.getState()
        if (finalState.error) {
            addLog(`执行失败: ${finalState.error}`, 'error')
        } else {
            addLog('核心流程引擎执行完毕！')
        }
    } catch (e) {
        addLog(`环境错误: ${e}`, 'error')
    } finally {
        isExecuting.value = false
    }
}

function resetWorkflow() {
    if (selectedWorkflow.value) {
        const originalWf = workflowList.value.find(w => w.id === selectedWorkflow.value.workflowId)
        if (originalWf) selectWorkflow(originalWf)
    }
}

onMounted(async () => {
    if (workflowList.value.length) {
        selectWorkflow(workflowList.value[0])
    }
    
    // Fetch palette data
    fetchPaletteData()
})

async function fetchPaletteData() {
    try {
        const [modelsResp, toolsResp, methodsResp] = await Promise.all([
            getModels({ page: 1, pageSize: 100 }), // Increased pageSize to get all
            getAllTools({ current: 1, size: 100 }), 
            getMethLibPage({ page: 1, pageSize: 100, tags: [] })
        ])
        
        // Deduplicate and align names for Models
        const modelNamesMap: Record<string, string> = {
            'NDVI': 'calc_NDVI',
            'Spectra': 'get_spectral_profile',
            'NoCloud': 'calc_no_cloud',
            'NoCloudComplex': 'calc_no_cloud_complex',
            'RasterPoint': 'calc_raster_point',
            'RasterLine': 'calc_raster_line'
        }

        const rawModels = modelsResp.data || []
        const uniqueModels = new Map()
        rawModels.forEach((m: any) => {
            const name = m.name || m.modelName || 'Unknown Model'
            if (!uniqueModels.has(name)) {
                // Align name with modelServer if mapping exists
                const alignedName = modelNamesMap[name] || name
                uniqueModels.set(name, { ...m, name: alignedName })
            }
        })
        paletteModels.value = Array.from(uniqueModels.values())

        // Deduplicate Tools
        const rawTools = toolsResp.data?.records || []
        const uniqueTools = new Map()
        rawTools.forEach((t: any) => {
            const name = t.toolName || 'Unknown Tool'
            if (!uniqueTools.has(name)) {
                uniqueTools.set(name, t)
            }
        })
        paletteTools.value = Array.from(uniqueTools.values())

        // Set requested Visualization Services manually
        paletteVisServices.value = [
            { id: 'v-vector', methodName: '矢量数据可视化', description: '可视化点、线、面等矢量要素', isDefault: true },
            { id: 'v-raster', methodName: '栅格数据可视化', description: '可视化单波段或多波段栅格影像', isDefault: true },
            { id: 'v-image', methodName: '影像数据可视化', description: '可视化多光谱遥感影像', isDefault: true }
        ]

        // Add requested Model Services manually if not in API
        const manualModels = [
            { id: 'm-nocloud', name: '无云一版图', description: '生成无云影像产品' },
            { id: 'm-cube-build', name: '时空立方体构建', description: '构建多维时空数据立方体' },
            { id: 'm-cube-analysis', name: '时空立方体分析', description: '执行时空演变分析' }
        ]
        manualModels.forEach(m => {
            if (!paletteModels.value.some(pm => pm.name === m.name)) {
                paletteModels.value.push(m)
            }
        })

        // Add requested Tools manually
        const manualTools = [
            { id: 't-resample', toolName: '影像重采样', description: '改变影像空间分辨率' },
            { id: 't-merge', toolName: '影像合并', description: '多景影像拼合' },
            { id: 't-null', toolName: '影像空值处理', description: '处理影像无效值' }
        ]
        manualTools.forEach(t => {
            if (!paletteTools.value.some(pt => pt.toolName === t.toolName)) {
                paletteTools.value.push(t)
            }
        })

        // Add requested Data Services
        paletteDataServices.value = [
            { id: 'd-search', name: '数据检索', description: '检索元数据信息' },
            { id: 'd-filter', name: '数据筛选', description: '根据条件过滤数据集' }
        ]
        
    } catch (e) {
        console.error('Failed to fetch palette data', e)
    }
}

function createNewWorkflow() {
    selectedWorkflow.value = {
        workflowId: `wf-${Date.now()}`,
        workflowName: '未命名流程',
        workflowDescription: '新创建的编排流程',
        dagJson: { nodes: [], edges: [] },
        inputs: {},
        outputs: []
    }
    initGlobalInputs(selectedWorkflow.value)
    elements.value = []
    selectedNode.value = null
    nodeInputs.value = []
    addLog('已创建新流程，请从右侧 palette 添加节点')
}

function addNewNode(service: any, type: 'MODEL' | 'TOOL' | 'VISUALIZATION' | 'DATA') {
    if (!selectedWorkflow.value) {
        selectedWorkflow.value = {
            workflowId: `wf-${Date.now()}`,
            workflowName: '新编排流程',
            workflowDescription: '用户自定义流程',
            dagJson: { nodes: [], edges: [] },
            inputs: {},
            outputs: []
        }
    }
    
    const id = `node-${Date.now()}`
    
    const newNode: any = {
        id,
        name: service.name || service.toolName || service.methodName || '新节点',
        type: 'REST_CALL',
        inputParams: type === 'MODEL' ? {
            sceneIds: ["SC153032082"],
            point: [117.038, 36.664]
        } : type === 'TOOL' ? {
            param1: "value1"
        } : type === 'DATA' ? {
            query: "Lixia",
            limit: 10
        } : type === 'VISUALIZATION' ? {
            bucket: "satellite-analysis",
            path: "test/result.tif",
            layerType: service.id === 'v-vector' ? 'vector' : service.id === 'v-raster' ? 'raster' : 'image'
        } : {
            content: "这是一条可视化信息"
        },
        serviceInvocation: {
            url: type === 'MODEL' ? `${modelServerEndPoint.value}/api/v1/modeling/example/${service.id || 'calc'}` :
                 type === 'TOOL' ? `http://223.2.34.8:31584/api/v1/tools/run` :
                 type === 'DATA' ? `http://223.2.34.8:31584/api/v1/data/service` :
                 service.isDefault ? (service.id?.startsWith('v-') ? `http://223.2.34.8:31800/api/v1/vis/${service.id.split('-')[1]}` : `/api/v1/vis/text`) : 
                 `http://223.2.34.8:31800/openapi.json`,
            httpMethod: type === 'VISUALIZATION' || type === 'DATA' ? 'GET' : 'POST',
            headers: { "Content-Type": "application/json" }
        },
        metadata: {
            serviceType: type,
            isAsyncPolling: type === 'MODEL',
            isVisualization: type === 'VISUALIZATION',
            isDataService: type === 'DATA',
            statusUrl: type === 'MODEL' ? `${modelServerEndPoint.value}/api/v1/modeling/case/status/caseId/{caseId}` : undefined,
            resultUrl: type === 'MODEL' ? `${modelServerEndPoint.value}/api/v1/modeling/case/result/caseId/{caseId}` : undefined
        }
    }
    
    // Populate input definition for the UI
    if (!selectedWorkflow.value.inputs) selectedWorkflow.value.inputs = {}
    selectedWorkflow.value.inputs[id] = [
        {
            name: "request",
            type: type === 'MODEL' ? "ModelParams" : type === 'VISUALIZATION' ? "VisParams" : type === 'DATA' ? "DataParams" : "ServiceParams",
            description: "参数配置",
            fields: type === 'MODEL' ? [
                { fieldName: "sceneIds", fieldSimpleType: "List", description: "影像ID列表", required: true, example: "[\"SC1\"]" },
                { fieldName: "point", fieldSimpleType: "List", description: "计算中心点", required: true, example: "[117, 36]" }
            ] : type === 'VISUALIZATION' ? [
                { fieldName: "bucket", fieldSimpleType: "String", description: "存储桶", required: true, example: "satellite-analysis" },
                { fieldName: "path", fieldSimpleType: "String", description: "数据路径", required: true, example: "result.tif" },
                { fieldName: "layerType", fieldSimpleType: "String", description: "图层类型", required: true, example: "vector/raster/image" }
            ] : type === 'DATA' ? [
                { fieldName: "query", fieldSimpleType: "String", description: "检索条件", required: true, example: "Lixia District" },
                { fieldName: "limit", fieldSimpleType: "Number", description: "结果上限", required: false, example: "10" }
            ] : [
                { fieldName: "param1", fieldSimpleType: "String", description: "参数1", required: true, example: "value" }
            ]
        }
    ]
    
    // Add to workflow
    selectedWorkflow.value.dagJson.nodes.push(newNode)
    
    // Add to VueFlow
    elements.value.push({
        id,
        label: newNode.name,
        type: 'custom',
        data: { type },
        position: { x: 100, y: 100 }
    })
    
    addLog(`节点 ${newNode.name} 已添加`)
}

function onConnect(params: any) {
    if (!isDesignMode.value) return
    
    const edgeId = `edge-${Date.now()}`
    const newEdge = {
        id: edgeId,
        source: params.source,
        target: params.target,
        type: 'SEQUENCE'
    }
    
    // Add to workflow data
    selectedWorkflow.value.dagJson.edges.push({
        id: edgeId,
        source: params.source,
        target: params.target,
        type: 'SEQUENCE'
    })
    
    // Add to VueFlow elements
    elements.value.push({
        ...newEdge,
        animated: false,
        markerEnd: MarkerType.ArrowClosed,
        style: { stroke: '#475569', strokeWidth: 2 }
    })
}

const nodeStyle = { 
    background: '#ffffff', 
    color: '#1e293b', 
    border: '2px solid #3b82f6',
    borderRadius: '10px',
    padding: '10px',
    width: '180px',
    fontSize: '13px',
    fontWeight: 'bold',
    textAlign: 'center',
    boxShadow: '0 4px 6px -1px rgba(0,0,0,0.1)',
    cursor: 'pointer'
}

function saveWorkflow() {
    const jsonStr = JSON.stringify(selectedWorkflow.value, null, 2)
    const blob = new Blob([jsonStr], { type: 'application/json' })
    const url = URL.createObjectURL(blob)
    const a = document.createElement('a')
    a.href = url
    a.download = `${selectedWorkflow.value.workflowName || 'workflow'}-${Date.now()}.json`
    a.click()
    
    // Add to local list for immediate reuse
    const newWf = {
        id: selectedWorkflow.value.workflowId,
        name: selectedWorkflow.value.workflowName,
        description: selectedWorkflow.value.workflowDescription,
        data: JSON.parse(jsonStr)
    }
    workflowList.value.push(newWf)
    
    addLog('工作流已导出并添加至案例库')
}

function deleteNode(nodeId: string) {
    if (!selectedWorkflow.value) return
    
    // Remove from workflow data
    selectedWorkflow.value.dagJson.nodes = selectedWorkflow.value.dagJson.nodes.filter((n: any) => n.id !== nodeId)
    selectedWorkflow.value.dagJson.edges = selectedWorkflow.value.dagJson.edges.filter((e: any) => e.source !== nodeId && e.target !== nodeId)
    
    // Remove from VueFlow
    elements.value = elements.value.filter(el => el.id !== nodeId && el.source !== nodeId && el.target !== nodeId)
    
    if (selectedNode.value?.id === nodeId) {
        selectedNode.value = null
        nodeInputs.value = []
    }
    
    addLog(`节点 ${nodeId} 已删除`)
}
</script>

<style scoped src="../tabStyle.css"></style>

<style scoped>
.workflow-input-field :deep(.el-input__wrapper) {
    background-color: #0d1526 !important;
    box-shadow: 0 0 0 1px #2c3e50 inset !important;
}

.workflow-input-field :deep(.el-input__inner) {
    color: #e2e8f0 !important;
    font-size: 13px !important;
}

.custom-scrollbar::-webkit-scrollbar {
    width: 4px;
}
.custom-scrollbar::-webkit-scrollbar-thumb {
    background: #1e293b;
    border-radius: 2px;
}
.custom-scrollbar::-webkit-scrollbar-track {
    background: transparent;
}
 
/* Premium Styles for Header & Palette */
.new-workflow-btn {
    background: linear-gradient(135deg, rgba(59, 130, 246, 0.1), rgba(30, 64, 175, 0.2));
    border: 1px solid rgba(59, 130, 246, 0.3);
    backdrop-filter: blur(4px);
    box-shadow: 0 4px 15px rgba(0, 0, 0, 0.2);
}

.new-workflow-btn:hover {
    background: linear-gradient(135deg, rgba(59, 130, 246, 0.2), rgba(30, 64, 175, 0.4));
    border-color: rgba(59, 130, 246, 0.5);
    transform: translateY(-1px);
}

.palette-group-title {
    font-weight: 800;
    font-size: 14px;
    letter-spacing: 0.05em;
    border-bottom: 1px solid rgba(255, 255, 255, 0.1);
    padding-bottom: 6px;
    display: flex;
    align-items: center;
    gap: 8px;
    text-transform: uppercase;
}

.palette-item {
    padding: 10px 12px;
    font-size: 13px;
    font-weight: 500;
    border-radius: 8px;
    cursor: pointer;
    border: 1px solid transparent;
    transition: all 0.2s cubic-bezier(0.4, 0, 0.2, 1);
}

.m-node { background: rgba(59, 130, 246, 0.1); border-color: rgba(59, 130, 246, 0.3); color: #dbeafe; }
.t-node { background: rgba(34, 197, 94, 0.1); border-color: rgba(34, 197, 94, 0.3); color: #dcfce7; }
.d-node { background: rgba(249, 115, 22, 0.1); border-color: rgba(249, 115, 22, 0.3); color: #ffedd5; }
.v-node { background: rgba(168, 85, 247, 0.1); border-color: rgba(168, 85, 247, 0.3); color: #f3e8ff; }

.palette-item:hover {
    transform: translateX(4px);
    box-shadow: 0 4px 12px rgba(0, 0, 0, 0.5);
    background-color: rgba(255, 255, 255, 0.1) !important;
    border-color: rgba(255, 255, 255, 0.4) !important;
}

.m-node:hover { color: #ffffff; border-color: #3b82f6 !important; }
.t-node:hover { color: #ffffff; border-color: #22c55e !important; }
.d-node:hover { color: #ffffff; border-color: #f97316 !important; }
.v-node:hover { color: #ffffff; border-color: #a855f7 !important; }

.palette-item:active {
    transform: scale(0.98) translateX(2px);
}

/* Global popper override */
:deep(.palette-popper) {
    background: rgba(13, 21, 38, 0.95) !important;
    backdrop-filter: blur(12px) !important;
    border: 1px solid rgba(255, 255, 255, 0.1) !important;
    box-shadow: 0 10px 25px -5px rgba(0, 0, 0, 0.5) !important;
    padding: 0 !important; /* Let palette-container handle padding */
}

:deep(.palette-popper .el-popper__arrow::before) {
    background: rgba(13, 21, 38, 0.95) !important;
    border: 1px solid rgba(255, 255, 255, 0.1) !important;
}

.custom-workflow-node {
    background: #ffffff;
    color: #1e293b;
    border: 2px solid #3b82f6;
    border-radius: 10px;
    padding: 10px;
    width: 180px;
    font-size: 13px;
    font-weight: bold;
    text-align: center;
    box-shadow: 0 4px 6px -1px rgba(0,0,0,0.1);
    cursor: grab;
    position: relative;
    transition: all 0.2s cubic-bezier(0.4, 0, 0.2, 1);
}

.custom-workflow-node:active {
    cursor: grabbing;
}

.custom-workflow-node.is-selected {
    border-color: #10b981;
    box-shadow: 0 0 15px rgba(16, 185, 129, 0.4);
    transform: scale(1.02);
}

.node-type-tag {
    font-size: 10px;
    text-transform: uppercase;
    padding: 2px 6px;
    border-radius: 4px;
    display: inline-block;
    margin-top: 4px;
}

.node-type-tag.model { background: #dbeafe; color: #1e40af; }
.node-type-tag.tool { background: #dcfce7; color: #166534; }
.node-type-tag.visualization { background: #f3e8ff; color: #6b21a8; }

:deep(.vue-flow__handle) {
    width: 10px;
    height: 10px;
    background: #3b82f6;
    border: 2px solid #ffffff;
    z-index: 100;
}

:deep(.vue-flow__handle-top) {
    top: -5px;
}

:deep(.vue-flow__handle-bottom) {
    bottom: -5px;
}

:deep(.vue-flow__edge-path) {
    stroke: #64748b;
    stroke-width: 2.5;
}

:deep(.vue-flow__edge.animated .vue-flow__edge-path) {
    stroke: #3b82f6;
    stroke-dasharray: 5;
    animation: vue-flow__edge-dash 0.5s linear infinite;
}

@keyframes vue-flow__edge-dash {
    from { stroke-dashoffset: 10; }
    to { stroke-dashoffset: 0; }
}
</style>
