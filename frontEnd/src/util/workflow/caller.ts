import axios from 'axios'
import type { WorkflowNode } from './types'

/**
 * Invokes a remote service based on node configuration.
 */
export async function invokeService(node: WorkflowNode, resolvedParams: Record<string, any>): Promise<any> {
    const { url, httpMethod, headers } = node.serviceInvocation

    console.log(`[Workflow] Invoking ${node.name} (${node.id}):`, {
        url,
        method: httpMethod,
        params: resolvedParams
    })

    const token = localStorage.getItem('token') || localStorage.getItem('accessToken')
    const authHeaders = token ? { 'Authorization': `Bearer ${token}` } : {}

    try {
        const response = await axios({
            url,
            method: httpMethod,
            headers: {
                'Content-Type': 'application/json',
                ...authHeaders,
                ...headers
            },
            data: httpMethod === 'POST' || httpMethod === 'PUT' ? resolvedParams : undefined,
            params: httpMethod === 'GET' ? resolvedParams : undefined
        })

        return response.data
    } catch (error: any) {
        console.error(`[Workflow] Error invoking ${node.id}:`, error.message)
        throw new Error(`Service ${node.name} failed: ${error.message}`)
    }
}
