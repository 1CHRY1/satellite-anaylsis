---
name: satellite-analysis-skill
description: 🛰️ 国土卫星资源分析中心项目专项 Skill。涵盖 Vue 3 前端、React 后端管理、Spring Boot 3 后端、Python 模型服务及分布式计算架构。
---

# Satellite Analysis Platform Skill

本 Skill 旨在指导 AI 助手深入理解并协助开发 **国土卫星资源分析中心** 项目。该项目是一个复杂的多组件系统，涉及遥感影像处理、空间数据分析、分布式计算及三维可视化。

## 🏗️ 系统架构与核心模块

系统基于微服务架构，运行于高性能云原生环境。

```mermaid
graph TD
    User([用户]) -->|Nginx| FE[FrontEnd: Vue 3 + Vite]
    User -->|Nginx| Admin[Admin-Front: React + Vite]
    FE -->|API/WS| BE[BackEnd: Spring Boot + Nacos]
    BE -->|Task Mgmt| Scheduler[流程编排与调度]
    Scheduler -->|Ray/Rest| MS[ModelServer: Python Ray]
    Scheduler -->|Docker| IDE[在线编程: Python 3.9+]
    MS -->|Analysis| Tools[400+ 工具库: GIS/ML/Math]
    FE -->|Dynamic Tiles| Tiler[Titiler / MapServer]
    
    subgraph Data Layer
        MySQL[(元数据)]
        PG[(PostGIS: 空间数据)]
        ES[(Elasticsearch: 地名)]
        MinIO[(MinIO: 影像对象存储)]
        Redis[(Redis: 状态/缓存)]
        Mongo[(MongoDB: 模型/流程模板)]
    end
    
    subgraph Infrastructure
        K8s[Kubernetes / Kuboard]
        Mon[Grafana / Prometheus]
    end
```

## 💻 核心功能指南

### 1. 流程编排与复用 (Workflow Orchestration)
*   **特性**: 支持跨场景的流程编排与复用，形成服务化组织方法。
*   **架构范式 (Reference Binding)**:
    *   **引用分离**: `dagJson.nodes[].inputParams` 应仅包含引用值（如 `${workflow.input.request.startTime}`），将具体数据保留在 `inputs` 定义的 `example` 中。
    *   **全局状态控制**: 前端模块（如 `orchestration.vue`）应维护一个 `globalInputs` 响应式对象，通过 `getFieldValue` 和 `setFieldValue` 辅助函数实现 UI 输入框与全局引用的动态映射。
*   **参数处理最佳实践**:
    -   **UI 自动转换**: 对于复杂对象（如几何区域、列表），UI 应自动执行 `JSON.stringify` 以支持文本框编辑，防止 `[object Object]` 错误。
    -   **Engine 智能还原**: 工作流引擎（`engine.ts`）在调用服务前需执行后置处理，将符合 JSON 格式的字符串通过 `JSON.parse` 还原为 `JSONObject` 以满足后端 DTO 要求。
    -   **动态参数绑定**: 支持 `${nodeId.result.data.field}` 语法实现跨节点参数传递。
*   **高级节点调度**:
    -   **异步轮询 (Polling)**: 耗时较大的模型计算节点应设置 `isAsyncPolling: true`，并在元数据中配置 `statusUrl` 和 `resultUrl`。引擎需针对 `COMPLETE` 状态执行轮询。
    -   **自动可视化 (Visualization)**: 结果节点可配置 `isVisualization: true`。当节点执行成功且包含 `bucket` 和 `path` 时，引擎应自动调用 Titiler API 构建地图层。
*   **遥感数据查询 (Data Query V3)**:
    -   **核心接口**: `api/v3/data/scene/time/region` (POST)。
    -   **必选参数**: `startTime`, `endTime`, `regionId` (adcode), `resolution` (m)。
    -   **调用范式**: 结合 `orchestration.vue` 的全局输入映射，确保 `regionId` 为整数类型。
*   **模型计算 (Model Calculation)**:
    -   **任务提交**: 通过 `REST_CALL` 提交任务，通常需要 `sceneIds` 和 `point` 等参数.
    -   **异步处理**: 模型计算通常耗时较长，应配置 `isAsyncPolling: true`。
    -   **结果处理**: 节点执行完成后，结果中包含 `data.bucket` 和 `data.path`（用于影像）或具体的数值结果（用于点分析）。
    -   **常用 DTO**: `NdviFetchDTO` (包含 `point`, `sceneIds`)。
*   **扩展服务面板 (Expanding Service Palette)**:
    -   **新增类别**: 在 `palette-container` 中添加新的 `div` 块作为标题，并使用 `v-for` 渲染新的响应式列表（如 `paletteDataServices`）。
    -   **手动注入服务**: 在 `fetchPaletteData` 函数中，除调用后端 API 外，可通过手动 push 的方式向 `paletteModels` 或其他列表注入临时或特定业务服务。
    -   **节点初始化逻辑**: 在 `addNewNode` 中映射新类别的 `serviceType`、默认 `inputParams` 以及 `serviceInvocation` 的 URL 和方法。
    -   **输入定义 (Inputs Definition)**: 必须在 `selectedWorkflow.value.inputs[id]` 中同步定义 `fields` 结构，以便 UI 参数配置面板能够自动渲染对应的输入项。
*   **开发关注**: `backEnd` 中的调度逻辑、`orchestration.vue` 的状态管理以及 `engine.ts` 的解析链路。

### 2. 交互式数据探索与准备
*   **影像查询**: 基于来源、空间（Bbox/POI）、时间的组合查询，支持格网分辨率设置。
*   **合成任务**: 
    *   **无云影像合成**: 处理多时相影像以生成区域清晰底图。
    *   **时空立方体 (Cube)**: 构建统一时空数据立方体，涉及波段组合、重采样策略选择。

### 3. 在线编程与工具发布
*   **IDE**: 提供隔离的容器化 Python 环境，支持第三方依赖安装和实时控制台反馈。
*   **发布流水线**: 支持将 Python 脚本封装为系统内置工具（影像级、Cube 级或自定义级）。

### 4. 自动化入库 (inDB)
*   **逻辑**: 处理异构卫星数据的标准化解析与元数据提取，配置文件位于 `inDB/json`。

## 🎨 前端 UI 与样式开发规范

系统采用现代化的动态黑客风格（Dark Tech），强调毛玻璃效果（Glassmorphism）和流体布局。

### 1. 样式修改方法论 (Styling Methodology)
*   **优先使用 Tailwind CSS**: 绝大多数布局与间距应使用 Tailwind 类（如 `flex`, `gap-4`, `p-2`）。
*   **组件库定制**: 对于 Ant Design Vue 和 Element Plus 的组件，使用 `:deep()` 伪类在 `<style scoped>` 中进行细节覆盖。
*   **颜色与背景**: 核心背景色通常为 `#0b0f1a` (深蓝黑)，辅助装饰使用靛蓝色 (`indigo`) 或金黄色 (`facc15`)。

### 2. 页面堆叠管理 (Z-Index Leveling)
为避免地图与 UI 面板之间的遮挡混乱，遵循以下 z-index 等级：
*   **Level 0 (Base)**: 地图底层 (`MapComp`)。
*   **Level 10-20**: 基础工作区 面板（如 VueFlow 视图）。
*   **Level 40**: 侧边浮动手册/交互面板（Overlay panels）。
*   **Level 50+**: 顶部导航、全局通知、弹窗 (Modals)。
*   **注意**: 使用 Mapbox 时，Mapbox 内部层级受 GL 渲染控制，外部 UI 必须显式声明 z-index。

### 3. 诊断与调试指南 (Diagnosis & Debugging)
*   **内置日志系统**: 关键业务流程（如编排执行）应调用 `addLog` 函数，将运行状态实时反馈至界面的“系统运行日志”面板。
*   **错误处理规范**:
    *   **前端捕获**: 使用 `try...catch` 包裹异步请求，错误信息需同时打印至 `console.error` 和 UI 日志。
    *   **网络诊断**: Vite 代理配置位于 `vite.config.ts` 的 `createProxyConfig` 中，若接口 404/502，应先检查 `ENV_TARGET` 切换是否正确。
    *   **热更新 (HMR)**: 若 Vite 提示 HMR update 后页面无响应，通常是由于三维引擎（Mapbox）未正确销毁或 WebSocket 连接心跳中断导致，建议强制刷新。

## 🌐 网络服务与基本信息 (Service Endpoints)

以下为系统可调用的测试与开发服务 IP：

*   **MinIO 服务**: `http://223.2.34.8:30900`
    *   *数据访问路径需在 IP 后附加 bucket + path*
*   **后端服务**: `http://223.2.34.8:31584`
    *   *需先通过用户登录授权后才能调用其他业务接口*
*   **模型计算服务**: `http://223.2.34.8:30500`
*   **可视化服务 (Titiler)**: `http://223.2.34.8:31800`

## 📏 编码与协作规范

1.  **后端凭据 (Backend Credentials)**:
    *   **用户名**: `lingkai.shi@nnu.edu.cn`
    *   **密码**: `123456`
    *   *注: 仅用于内部测试与开发环境下的 API 联邦身份认证。*

2.  **路径与兼容性**: 确保 `modelServer` 与 `backEnd` 交互时的文件路径在分布式存储（MinIO）中的一致性。
2.  **性能优化**:
    *   影像访问优先使用 COG (Cloud Optimized GeoTIFF) 结合 MinIO 的 VSI 接口。
    *   前端地图层载入需注意内存释放，避免 WebGL 渲染瓶颈。
3.  **系统监控**: 监控指标通过 Micrometer 暴露，由 Prometheus 收集，Grafana 展示。

## 🎯 任务处理建议

*   修改**样式与布局**：检查 Tailwind 类冲突，调整 `z-index` 以解决堆叠压盖问题。
*   处理**页面报错**：查看 UI 运行日志，定位是接口 500 (后端/模型) 还是逻辑异常 (前端)。
*   修改**流程编排**逻辑：重点关注后端调度模块及前端 `orchestration` 相关组件。
*   改进**计算算法**：在 `modelServer` 中利用 Ray 的 Parallel 性能。
*   处理**数据接入**问题：核对 `inDB` 的映射配置与数据库表结构。
