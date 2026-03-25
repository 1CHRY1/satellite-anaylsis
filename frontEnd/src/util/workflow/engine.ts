import axios from 'axios'
import type { WorkflowConfig, ExecutionContext, WorkflowNode } from './types'
import { resolveParams, isPointResult, isImageResult, getResultViewParams } from './utils'
import { invokeService } from './caller'

export type NodeStatus = 'pending' | 'running' | 'success' | 'failed'

export interface ExecutionState {
    status: Record<string, NodeStatus>;
    results: Record<string, any>;
    error?: string;
}

export class WorkflowEngine {
    private config: WorkflowConfig;
    private context: ExecutionContext;
    private state: ExecutionState;
    private onStateChange?: (state: ExecutionState) => void;
    private onLog?: (msg: string, type?: 'info' | 'error') => void;

    constructor(config: WorkflowConfig, inputs: Record<string, any>, options?: { 
        onStateChange?: (state: ExecutionState) => void,
        onLog?: (msg: string, type?: 'info' | 'error') => void 
    }) {
        this.config = config
        this.context = {
            workflow: { input: inputs }
        }
        this.state = {
            status: {},
            results: {}
        }
        this.onStateChange = options?.onStateChange
        this.onLog = options?.onLog

        // Initialize node statuses
        config.dagJson.nodes.forEach(node => {
            this.state.status[node.id] = 'pending'
        })
    }

    private updateState(update: Partial<ExecutionState>) {
        this.state = { ...this.state, ...update }
        if (this.onStateChange) {
            this.onStateChange(this.state)
        }
    }

    public async execute() {
        console.log(`[Workflow] Starting execution: ${this.config.workflowName}`)
        
        try {
            // Simplified topological execution (handles linear dependencies as in remote_demo)
            // For complex DAGs, we would use a proper topological sort.
            const nodes = this.config.dagJson.nodes
            
            for (const node of nodes) {
                await this.executeNode(node)
            }

            console.log('[Workflow] Execution completed successfully')
        } catch (error: any) {
            this.updateState({ error: error.message })
            console.error('[Workflow] Execution failed:', error.message)
        }
    }

    private async executeNode(node: WorkflowNode) {
        this.state.status[node.id] = 'running'
        this.updateState({ status: { ...this.state.status } })
        
        if (this.onLog) this.onLog(`[节点: ${node.name}] 正在运行...`)

        try {
            // 1. Resolve parameters
            let resolvedParams = resolveParams(node.inputParams, this.context)
            
            if (this.onLog) {
                const paramNames = Object.keys(resolvedParams || {}).join(', ')
                this.onLog(`[节点: ${node.name}] 已输入参数: ${paramNames || '无'}`)
            }

            // 2. Post-process: Parse JSON strings that should be objects/arrays
            if (resolvedParams && typeof resolvedParams === 'object') {
                for (const key in resolvedParams) {
                    const val = resolvedParams[key]
                    if (typeof val === 'string' && (val.startsWith('{') || val.startsWith('['))) {
                        try {
                            resolvedParams[key] = JSON.parse(val)
                        } catch (e) {
                            // If invalid JSON, leave as original string
                        }
                    }
                }
            }
            
            // 3. Invoke service (Skip if it's a visualization node, as it's purely front-end)
            let result: any = null
            if (node.metadata?.isVisualization) {
                if (this.onLog) this.onLog(`[节点: ${node.name}] 正在处理本地可视化逻辑...`)
                result = { data: {} } // Mock successful result for visualization nodes
            } else {
                result = await invokeService(node, resolvedParams)
                
                // 3. Handle Polling if needed (for Model Calculation)
                if (node.metadata?.isAsyncPolling) {
                    const caseId = result.data?.caseId || result.data // Depends on API response structure
                    if (caseId) {
                        if (this.onLog) this.onLog(`[节点: ${node.name}] 正在轮询计算状态 (CaseId: ${caseId})...`)
                        result = await this.pollStatus(node, caseId)
                    }
                }
            }

            // 4. Update context and state
            this.context[node.id] = { result }
            this.state.results[node.id] = result
            this.state.status[node.id] = 'success'
            
            if (this.onLog) this.onLog(`[节点: ${node.name}] 运行成功`)

            // 5. Special Handling for Visualization Nodes
            if (node.metadata?.isVisualization) {
                this.triggerVisualization(result, resolvedParams, node, this.context)
            }

            this.updateState({ 
                status: { ...this.state.status },
                results: { ...this.state.results }
            })
            
        } catch (error: any) {
            this.state.status[node.id] = 'failed'
            this.updateState({ status: { ...this.state.status } })
            if (this.onLog) this.onLog(`[节点: ${node.name}] 运行失败: ${error.message}`, 'error')
            throw error
        }
    }

    private async pollStatus(node: WorkflowNode, caseId: string): Promise<any> {
        const baseUrl = node.metadata?.statusUrl?.replace('{caseId}', caseId) 
                     || `http://223.2.34.8:31584/api/v1/modeling/case/status/caseId/${caseId}`
        const resultUrl = node.metadata?.resultUrl?.replace('{caseId}', caseId)
                     || `http://223.2.34.8:31584/api/v1/modeling/case/result/caseId/${caseId}`

        return new Promise((resolve, reject) => {
            const interval = setInterval(async () => {
                try {
                    const token = localStorage.getItem('token') || localStorage.getItem('accessToken')
                    const authHeaders = token ? { 'Authorization': `Bearer ${token}` } : {}

                    const statusResp = await axios.get(baseUrl, { headers: authHeaders }).then(r => r.data)
                    const status = statusResp.data || statusResp
                    
                    console.log(`[Workflow] Polling ${caseId}: ${status}`)

                    if (status === 'COMPLETE' || status === 'success') {
                        clearInterval(interval)
                        const finalResult = await axios.get(resultUrl, { headers: authHeaders }).then(r => r.data)
                        resolve(finalResult)
                    } else if (status === 'ERROR' || status === 'failed') {
                        clearInterval(interval)
                        reject(new Error(`Model execution failed for ${caseId}`))
                    }
                } catch (e) {
                    clearInterval(interval)
                    reject(e)
                }
            }, 2000) // 2s interval
        })
    }

    private triggerVisualization(result: any, params: any, node: WorkflowNode, context: ExecutionContext) {
        // Data can be in the result (returned from actual service) 
        // or in the params (for visualization nodes which use inputs from previous nodes)
        const data = result?.data || result || {}
        const combinedData = { ...params, ...data }
        
        console.log(`[Workflow] Triggering visualization for node ${node.id}:`, combinedData)

        Promise.all([
            import('@/api/http/satellite-data/visualize.api'),
            import('@/util/map/operation')
        ]).then(([VisApi, MapOp]) => {
            // 1. Perform visualization based on type
            if (isImageResult(combinedData)) {
                const bucket = combinedData.bucket
                const path = combinedData.path
                const fullTifPath = `${bucket}/${path}`.replace(/\/+/g, '/')
                console.log(`[Workflow] Visualizing Image: ${fullTifPath}`)

                // Using COG composite logic as requested: if it's an image, use tiling service
                // If the user specifically wants /pything/tif_tiler, we assume it's part of the titiler config or a direct URL
                // Based on requirements: "输入三个可视化波段cog路径，合成彩色波段"
                if (combinedData.redPath && combinedData.greenPath && combinedData.bluePath) {
                    const param = {
                        redPath: combinedData.redPath,
                        greenPath: combinedData.greenPath,
                        bluePath: combinedData.bluePath,
                        r_min: combinedData.r_min || 0,
                        r_max: combinedData.r_max || 8000,
                        g_min: combinedData.g_min || 0,
                        g_max: combinedData.g_max || 8000,
                        b_min: combinedData.b_min || 0,
                        b_max: combinedData.b_max || 8000
                    }
                    const tileUrl = VisApi.getSceneRGBCompositeTileUrl(param)
                    // Optionally prefix with /pything/tif_tiler if needed, but here we use the system's VisApi
                    MapOp.addRasterLayerFromUrl(tileUrl, `workflow-raster-${Date.now()}`)
                    
                    // Zoom to center if available
                    if (combinedData.center) {
                        MapOp.map_flyTo(combinedData.center, 10)
                    }
                } else {
                    const tileUrl = VisApi.getOneBandColorUrl(fullTifPath)
                    MapOp.addRasterLayerFromUrl(tileUrl, `workflow-raster-${Date.now()}`)
                    
                    const viewParams = getResultViewParams(combinedData, context)
                    if (viewParams) {
                        MapOp.map_flyTo(viewParams.center, viewParams.zoom)
                    }
                }
            } else if (isPointResult(combinedData)) {
                // Use getResultViewParams for robust coordinate and zoom extraction
                const viewParams = getResultViewParams(combinedData, context)
                if (viewParams) {
                    const [lng, lat] = viewParams.center
                    const label = combinedData.label || node.name
                    console.log(`[Workflow] Visualizing Point: [${lng}, ${lat}] with label: ${label}`)
                    
                    MapOp.map_addPOIPointWithLabel(lng, lat, label, viewParams.zoom)
                } else {
                    console.error('[Workflow] Failed to extract view params for point result:', combinedData)
                }
            }
        })
    }

    public getState() {
        return this.state
    }
}
