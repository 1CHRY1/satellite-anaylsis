
const context = {
    'rsi-compute.calculateNDVI': {
        result: {
            data: {
                point: [121.5, 31.5]
            }
        }
    },
    'workflow': {
        input: {
            request: {
                regionId: 370102
            }
        }
    }
};

function resolveValue(expression, context) {
    if (typeof expression !== 'string' || !expression.startsWith('${') || !expression.endsWith('}')) {
        return expression
    }

    const fullPath = expression.substring(2, expression.length - 1)
    let nodeId = ''
    let propertyPath = ''

    if (fullPath.startsWith('workflow.input.')) {
        nodeId = 'workflow'
        propertyPath = fullPath.substring(9) // Skip 'workflow.'
    } else {
        const resultMarker = '.result.'
        const inputMarker = '.input.'
        
        let markerIndex = fullPath.indexOf(resultMarker)
        if (markerIndex === -1) markerIndex = fullPath.indexOf(inputMarker)

        if (markerIndex !== -1) {
            nodeId = fullPath.substring(0, markerIndex)
            propertyPath = fullPath.substring(markerIndex + 1)
        } else {
            const parts = fullPath.split('.')
            nodeId = parts[0]
            propertyPath = parts.slice(1).join('.')
        }
    }

    const parts = propertyPath.split('.')
    let current = context[nodeId]
    
    for (const part of parts) {
        if (current === undefined || current === null) return undefined
        current = current[part]
    }
    
    return current
}

console.log('Test 1 (Node ID with dot):', resolveValue('${rsi-compute.calculateNDVI.result.data.point}', context));
console.log('Test 2 (Workflow input):', resolveValue('${workflow.input.request.regionId}', context));
console.log('Test 3 (Simple node):', resolveValue('${nodeA.result.val}', { nodeA: { result: { val: 100 } } }));
