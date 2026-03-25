import type { ExecutionContext } from './types'

/**
 * Resolves expression like ${workflow.input.request.region} or ${nodeId.result.data}
 * from the execution context. Handles node IDs that contain dots.
 */
export function resolveValue(expression: string, context: ExecutionContext): any {
    if (typeof expression !== 'string' || !expression.startsWith('${') || !expression.endsWith('}')) {
        return expression
    }

    const fullPath = expression.substring(2, expression.length - 1)
    let nodeId: string = ''
    let propertyPath: string = ''

    if (fullPath.startsWith('workflow.input.')) {
        nodeId = 'workflow'
        propertyPath = fullPath.substring(9) // Skip 'workflow.'
    } else {
        // Find the boundary between nodeId and result/input
        const resultMarker = '.result.'
        const inputMarker = '.input.'
        
        let markerIndex = fullPath.indexOf(resultMarker)
        if (markerIndex === -1) markerIndex = fullPath.indexOf(inputMarker)

        if (markerIndex !== -1) {
            nodeId = fullPath.substring(0, markerIndex)
            propertyPath = fullPath.substring(markerIndex + 1)
        } else {
            // Fallback: assume first part is nodeId if no dots, or try to match context keys
            const parts = fullPath.split('.')
            nodeId = parts[0]
            propertyPath = parts.slice(1).join('.')
        }
    }

    const parts = propertyPath.split('.')
    let current: any = context[nodeId]
    
    for (const part of parts) {
        if (current === undefined || current === null) return undefined
        current = current[part]
    }
    
    return current
}

/**
 * Recursively resolves all expressions in a params object/array.
 */
export function resolveParams(params: any, context: ExecutionContext): any {
    if (typeof params === 'string') {
        return resolveValue(params, context)
    }

    if (Array.isArray(params)) {
        return params.map(item => resolveParams(item, context))
    }

    if (params !== null && typeof params === 'object') {
        const resolved: Record<string, any> = {}
        for (const [key, value] of Object.entries(params)) {
            resolved[key] = resolveParams(value, context)
        }
        return resolved
    }

    return params
}

/**
 * Detects if the result is a point-based analysis result.
 */
export function isPointResult(result: any): boolean {
    const data = result?.data || result
    if (!data) return false
    
    // Support direct point property
    if (data.point && Array.isArray(data.point) && data.point.length === 2) return true
    
    // Support case where data is the point itself
    if (Array.isArray(data) && data.length === 2 && typeof data[0] === 'number') return true

    // Check for null fields that the user mentioned - if they are null, it's NOT a valid point for visualization
    // but we log it to help debugging
    if (data.point === null) {
        console.warn('[Workflow] isPointResult: Data has a point field but it is null')
    }

    return false
}

/**
 * Detects if the result is an image-based analysis result.
 */
export function isImageResult(result: any): boolean {
    const data = result?.data || result
    if (!data) return false
    return !!(data.bucket && data.path)
}

/**
 * Maps administrative region code to appropriate zoom level.
 */
export function getZoomByRegionCode(regionCode: string | number | undefined): number {
    if (!regionCode) return 12 // Default fallback
    
    const codeStr = String(regionCode)
    
    // Check for "0000" suffix (Province)
    if (codeStr.endsWith('0000')) return 8
    
    // Check for "00" suffix (City)
    if (codeStr.endsWith('00')) return 11
    
    // District or other specific areas
    return 14
}

/**
 * Extracts coordinates and appropriate zoom level for a result.
 */
export function getResultViewParams(result: any, context?: ExecutionContext): { center: [number, number], zoom: number } | null {
    const data = result?.data || result
    if (!data) return null

    if (isPointResult(result)) {
        // Try to get dynamic zoom from regionCode in inputs
        // Support both direct regionCode and nested request.region
        const regionCode = context?.workflow?.input?.regionCode || 
                           context?.workflow?.input?.request?.regionId ||
                           context?.workflow?.input?.request?.region
        const zoom = getZoomByRegionCode(regionCode)
        
        const coords = Array.isArray(data.point) ? data.point : JSON.parse(data.point)
        return { center: coords as [number, number], zoom }
    }
    
    // For images, check for center or bounding box
    if (data.center) {
        return { center: data.center as [number, number], zoom: 10 }
    }

    return null
}
