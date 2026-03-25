export interface ServiceInvocation {
    url: string;
    httpMethod: 'GET' | 'POST' | 'PUT' | 'DELETE';
    headers?: Record<string, string>;
    loadBalance?: string;
}

export interface WorkflowNode {
    id: string;
    name: string;
    type: 'REST_CALL' | 'WORKFLOW' | 'RPC' | 'LOCAL';
    inputParams: Record<string, any>;
    serviceInvocation: ServiceInvocation;
    metadata?: Record<string, any>;
}

export interface WorkflowEdge {
    id: string;
    source: string;
    target: string | string[];
    type: 'SEQUENCE' | 'ASYNC' | 'CONDITION';
}

export interface FieldDef {
    fieldName: string;
    fieldSimpleType: string;
    description: string;
    required: boolean;
    example: any;
}

export interface ParameterDef {
    name: string;
    type: string;
    description: string;
    defaultValue?: any;
    fields: FieldDef[];
}

export interface WorkflowConfig {
    workflowId: string;
    workflowName: string;
    workflowDescription: string;
    version?: string;
    dagJson: {
        nodes: WorkflowNode[];
        edges: WorkflowEdge[];
    };
    inputs: Record<string, ParameterDef[]>;
    outputs: ParameterDef[];
}

export interface ExecutionContext {
    workflow: {
        input: Record<string, any>;
    };
    [nodeId: string]: {
        result: any;
    } | { input: Record<string, any> }; // Special case for main workflow input
}
