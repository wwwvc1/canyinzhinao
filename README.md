<div align="center">

<img src="./frontend/public/logo.png" alt="餐饮智脑 AI Logo" width="108" height="108" />

# 餐饮智脑 AI · 连锁餐饮门店运营智能系统

**面向连锁餐饮多门店场景的零信任 MCP + LangGraph 智能数据与运营协同平台**

[![Python](https://img.shields.io/badge/Python-3.12+-3776AB?logo=python&logoColor=white)](https://www.python.org/)
[![uv](https://img.shields.io/badge/Package_Manager-uv-DE5FE9)](https://docs.astral.sh/uv/)
[![FastAPI](https://img.shields.io/badge/FastAPI-Async_SSE-009688?logo=fastapi&logoColor=white)](https://fastapi.tiangolo.com/)
[![LangGraph](https://img.shields.io/badge/LangGraph-StateGraph_%2B_HITL-1C3C3C)](https://langchain-ai.github.io/langgraph/)
[![MCP](https://img.shields.io/badge/MCP-Official_Python_SDK-791800)](https://modelcontextprotocol.io/)
[![React](https://img.shields.io/badge/React_19-Vite_%2B_TypeScript-61DAFB?logo=react&logoColor=black)](https://react.dev/)
[![Docker](https://img.shields.io/badge/Docker-Compose_Ready-2496ED?logo=docker&logoColor=white)](https://www.docker.com/)

</div>

---

## 项目简介

**餐饮智脑 AI** 面向连锁餐饮多门店运营场景，支持**门店店长、区域运营经理、总部经营分析总监、系统管理员**四类角色通过自然语言实时查询营业额、菜品销量、库存水位、会员指标，完成**异常损耗多维归因**、**跨店补货人工确认审批闭环（Human-in-the-loop）**、**同店双时间段 / 多店深度 PK 对比**、**全国门店健康度地理沙盘**以及**门店扩店与人事组织划转**。

系统将核心数据查询能力彻底解耦为独立的 **标准 MCP Server**，实现编排层与只读数据库的物理隔离，并通过 **HMAC-SHA256 旁路身份注入 + 角色动态工具过滤** 防止提示词注入与越权查数；同一套 MCP + LangGraph 引擎同时支撑 **B 端运营工作台**、**C 端扫码点餐实时联动演示** 以及预留的 **钉钉 / 飞书办公机器人** 多端复用。

---

## 核心工程亮点

- **独立 MCP 标准服务与零信任鉴权**：基于官方 Python MCP SDK（`FastMCP` Streamable HTTP）将营收、菜品、库存、损耗、会员与对比 PK 能力解耦为 **3 个只读 Resources + 11 个参数化受控 Tools**；工具入参 Schema 零身份字段暴露，由 FastAPI 网关解析 JWT 后经 HMAC-SHA256 签名 Header 旁路注入登录态，在 `list_tools` 与 `call_tool` 双层按角色动态裁剪与二次拦截。
- **LangGraph 状态图与 Human-in-the-loop（HITL）审批闭环**：基于官方 `langgraph`（`StateGraph` + 原生 `interrupt()` / `Command(resume=...)`）编排意图路由、多跳损耗归因、跨店补货人工确认挂起与落库；采用官方 `langgraph-checkpoint-redis`（`AsyncRedisSaver`）按 `tenant:{region}:{store}:{role}:{session}` 命名空间持久化多轮检查点，并内置多轮实时性校验防止大模型复用过期旧数。
- **查询安全治理与 Redis 工程优化**：杜绝大模型自由拼接 SQL，所有查询均通过 SQLAlchemy Async 参数化受控工具 + **MySQL 物理只读账号（`catering_ro`）** + `MAX_ROWS = 200` 行数硬上限执行；采用 `redis.asyncio.lock.Lock` 分布式锁拦截并发连点（返回 `409 LOCK_CONFLICT`），配合 `APScheduler` 定时预聚合门店日汇总缓存并在下单/审批后即时失效。
- **FastAPI 异步 SSE 流式推送与容器化交付**：基于官方 `sse-starlette` 流式推送 `thinking` / `tool_call` / `tool_result` / `chart` / `interrupt` / `token` / 15 秒 `heartbeat` 保活帧与显式 `done` 终止事件；Nginx 反向代理强制 `proxy_buffering off` 与 `X-Accel-Buffering: no`，彻底规避客户端断线重连风暴。
- **完整企业级多角色闭环与 B/C 实时联动**：内置账号密码（`bcrypt`）与手机验证码（Redis 5 分钟 OTP + 60 秒防刷频控）双模式登录注册、C 端多门店扫码点餐按 BOM 实时扣库存并秒级同步 B 端看板与 AI 查数。

---

## 界面实景展示

### 1. 统一登录与注册页（账号密码 / 手机验证码 / 4 角色一键体验）
> 支持用户名或手机号密码登录、Redis 手机验证码登录与注册、`/admin` 系统管理员专属入口及底部四角色快捷演示切换。

![统一登录与注册页](./docs/images/01-auth-login.jpg)

### 2. AI 运营智能助手（SSE 流式思考轨迹 · MCP 工具调用 · 对话内图表与 HITL 审批）
> 左侧多轮会话隔离，右侧支持越权拦截验证、异常损耗归因、跨店补货人工确认卡片、自然语言双周期 / 多店 PK 对话出图。

![AI 运营智能助手](./docs/images/02-ai-assistant.jpg)

### 3. 门店经营概览看板（权限门店搜索 · 双周期钻取对比 · 非店长多店 PK）
> 命中 Redis 预聚合缓存；支持按当前角色权限搜索查看单店精细视图，点击任意图表弹出宽屏详情与双日期/时间段对比弹窗，区域经理/总部总监额外享有两店 PK 与多店矩阵对比专区。

![门店经营概览看板](./docs/images/03-dashboard-overview.jpg)

### 4. 总部总监专属 · 全国店铺经营态势地图（离线 33 省中国地图 + 健康度分色打点）
> 零外部地图 Key 依赖，基于内置中国省级 GeoJSON + Apache ECharts Geo 渲染；按损耗率与预警数自动以绿 / 琥珀 / 呼吸红点分级，右侧齐平展示门店档案并支持一键直达单店看板或 AI 深度诊断，下方横向平铺全国门店健康度列表。

![全国店铺经营态势地图](./docs/images/04-national-store-map.jpg)

### 5. 总部总监专属 · 门店扩店与旗下员工组织管理
> 支持全国扩店（内置常见城市坐标预设、自动初始化 16 项食材安全库存并同步地图）、编辑门店名称/经纬度、店铺移交店长、店长提拔为区域经理以及经理名下门店跨区划转，全程落盘审计日志。

![门店扩店与旗下员工组织管理](./docs/images/05-org-expansion-admin.jpg)

### 6. 异常损耗巡检预警与跨店补货协同
> 自动识别超出 BOM 基准损耗率的高危食材，一键跳转 AI 归因并推荐附近盈余门店生成补货单，由区域经理/总部总监在线审批并原子划转库存。

![异常损耗巡检预警与跨店补货协同](./docs/images/06-loss-alerts-replenishment.jpg)

### 7. 系统管理员专属 · 系统运行监控与全站运维台（`/admin`）
> 实时异步探活 MySQL 8、Redis 8、独立 MCP Server 与 FastAPI 网关延迟，展示平台规模、模型/钉钉/飞书/短信通道就绪状态（绝不泄露密钥），支持一键刷新预聚合缓存、账号启停与全站审计流查看。

![系统运行监控与全站运维台](./docs/images/07-system-ops-monitor.jpg)

---

## 8.示例：

![image-20261212183122774](C:\Users\wangchang\AppData\Roaming\Typora\typora-user-images\image-20261212183122774.png)

![image-20261212183128733](C:\Users\wangchang\AppData\Roaming\Typora\typora-user-images\image-20261212183128733.png)

![image-20261212183133299](C:\Users\wangchang\AppData\Roaming\Typora\typora-user-images\image-20261212183133299.png)

## 系统架构

```mermaid
flowchart TB
    subgraph Clients["多端交互入口"]
        BUI["B 端运营工作台\nAI助手 / 经营看板 / 全国地图 / 扩店人事 / 运维监控"]
        CUI["C 端多门店扫码点餐演示\n下单实时写入订单与 BOM 扣库存"]
        IM["钉钉 / 飞书机器人适配层\nHmacSHA256 验签 · URL Challenge · 交互卡片"]
    end

    subgraph Gateway["FastAPI 异步流式网关 (:8000)"]
        AUTH["JWT + bcrypt + Redis SMS OTP 认证"]
        LOCK["Redis 异步分布式锁\n防并发连点 409 LOCK_CONFLICT"]
        SSE["sse-starlette 流式推送\n15s 心跳 · X-Accel-Buffering: no · 显式 done"]
        OPS["看板 / 地图 / 扩店人事 / 运维 / C 端下单 API"]
    end

    subgraph Agent["LangGraph 状态图编排层 (零 DB 查询凭证)"]
        GRAPH["StateGraph\n意图路由 → MCP 工具执行 → HITL interrupt() → ECharts 组装"]
        CKPT["AsyncRedisSaver\n按 tenant:region:store:role:session 隔离"]
        LLM["ChatOpenAI (OpenAI-Compatible 主/备自动降级)"]
    end

    subgraph MCP["独立零信任 MCP Server (:8001 · FastMCP)"]
        HMAC["HMAC-SHA256 旁路上下文验签\nTool Schema 零身份字段"]
        FILTER["list_tools & call_tool 双层动态权限过滤"]
        RES["3 只读 Resources + 11 参数化受控 Tools (MAX_ROWS=200)"]
    end

    subgraph Data["数据与缓存基础设施"]
        MYSQL_RO["MySQL 8 只读账号 (catering_ro)\n物理禁止写/删/改表"]
        MYSQL_RW["MySQL 8 读写账号 (catering_rw)\n仅事务落库与 APScheduler 预聚合"]
        REDIS["Redis 8 (内置 RedisJSON & RediSearch)\nCheckpointer / 分布式锁 / 预聚合缓存 / OTP"]
    end

    BUI --> AUTH --> LOCK --> SSE --> GRAPH
    BUI --> OPS
    CUI --> OPS --> MYSQL_RW
    IM --> AUTH
    GRAPH <--> LLM
    GRAPH -.-> CKPT -.-> REDIS
    GRAPH <-->|"Streamable HTTP + HMAC Header"| HMAC --> FILTER --> RES
    RES --> MYSQL_RO
    OPS --> REDIS
```

---

## 四角色零信任权限矩阵

| 角色 (`role`) | 预置测试账号 | 默认密码 | 演示手机号 | 核心权限与专属模块 |
| :--- | :--- | :--- | :--- | :--- |
| **门店店长** (`store_manager`) | `lin_zhiyuan` | `DemoPass2026!` | `13800138001` | 仅查本店营收/销量/库存/损耗/会员，支持同店双周期对比与发起补货；动态隐藏跨店对比与审批工具 |
| **区域运营经理** (`region_manager`) | `zhou_ming` | `DemoPass2026!` | `13800138002` | 查看名下管辖门店（随总监划转实时生效）、多店/两店 PK、审批跨店补货单；不可查非辖区门店 |
| **总部经营分析总监** (`hq_director`) | `chen_siyu` | `DemoPass2026!` | `13800138003` | 全量 11 个 MCP Tools、全国跨区经营对比、**全国店铺经营地图**、**门店扩店 / 编辑 / 移交 / 晋升 / 门店划转** |
| **系统管理员** (`system_admin`) | `admin` | `Admin@2026` | `13800138000` | 专属 `/admin` 入口与 **系统运维监控台**（服务探活、缓存刷新、账号启停、全站审计日志）；与业务数据权限隔离 |

---

## 技术栈（后端 & Agent 全官方维护组件）

| 分层 | 技术选型 |
| :--- | :--- |
| **MCP 协议层** | `mcp`（官方 Python MCP SDK / `FastMCP` Streamable HTTP） + `langchain-mcp-adapters` |
| **Agent 编排与记忆** | `langgraph`（`StateGraph`、`interrupt`、`Command`） + `langchain-openai` + `langgraph-checkpoint-redis`（`AsyncRedisSaver`） |
| **Web 网关与实时流** | `FastAPI` + `Uvicorn` + `sse-starlette` + `Pydantic v2` + `PyJWT` + `bcrypt` + `APScheduler` + `httpx` |
| **数据与缓存** | `MySQL 8`（`SQLAlchemy 2.0 Async` + `aiomysql`，读写/只读账号物理隔离） + `Redis 8`（`redis.asyncio` + 内置 RedisJSON/RediSearch） |
| **前端工作台** | `React 19` + `Vite 6` + `TypeScript` + `Tailwind CSS` + `Apache ECharts`（含离线中国 GeoJSON） + `Lucide React` |
| **工程与容器化** | `uv` + `pytest` / `pytest-asyncio` + `Docker Compose` + `Nginx`（禁用 SSE 代理缓冲） |

---

## 快速启动指南

### 1. 配置环境变量（API Key 与数据库）

复制环境变量模板并填入您的 OpenAI 兼容模型凭证（`.env` 已被 `.gitignore` 忽略，不会提交到 Git）：

```bash
cp .env.example .env
```

编辑 `.env` 中的模型配置（兼容 OpenAI、DeepSeek、通义千问、豆包等任意 OpenAI Chat Completions 接口）：

```env
LLM_API_KEY=your_openai_compatible_api_key
LLM_BASE_URL=https://api.openai.com/v1
LLM_MODEL=gpt-4o-mini
LLM_TEMPERATURE=0.1

# 可选备用模型（主接口异常时自动降级）
LLM_FALLBACK_API_KEY=
LLM_FALLBACK_BASE_URL=https://api.openai.com/v1
LLM_FALLBACK_MODEL=gpt-4o-mini
```

> **钉钉 / 飞书机器人接入**：在 `.env` 中填入 `DINGTALK_APP_SECRET` / `FEISHU_VERIFICATION_TOKEN` 即可对接真实企业群回调；未配置时可直接在页面顶栏「机器人」弹窗中免账号模拟体验 ActionCard / 交互卡片。  
> **手机验证码测试**：默认 `SMS_DEV_ECHO=true`，点击「获取验证码」后会在前端安全提示条回显 6 位验证码方便本地体验，生产环境设为 `false` 即可关闭回显。

---

### 2. 方式 A：全栈 Docker Compose 一键启动（推荐）

```bash
docker compose up -d --build
```

启动完成后访问：
- **系统统一入口（Nginx 反代）**：`http://127.0.0.1:8080`
- **系统管理员运维入口**：`http://127.0.0.1:8080/admin`
- **FastAPI 接口文档**：`http://127.0.0.1:8000/docs`
- **独立 MCP Server 健康检查**：`http://127.0.0.1:8001/health`

---

### 3. 方式 B：本地热重载开发模式（`uv` + `Vite`）

**① 启动基础设施（MySQL 8 映射 `3307`，Redis 8 映射 `6380`；若使用本机 MySQL `3306` 只需改 `.env` 中 `MYSQL_PORT=3306` 并执行 `infra/mysql/init.sql`）：**
```bash
docker compose up -d mysql redis
```

**② 安装 Python 依赖（`uv`）：**
```bash
uv sync
```

**③ 分别启动独立 MCP Server、FastAPI 后端网关与前端工作台：**
```bash
# 终端 1：独立零信任 MCP Server (:8001)
uv run python -m mcp_server.server

# 终端 2：FastAPI + LangGraph 后端网关 (:8000，首次启动自动建表并幂等灌入 30 天演示数据)
uv run uvicorn backend.app.main:app --host 0.0.0.0 --port 8000 --reload

# 终端 3：React + Vite 前端工作台 (:5173)
cd frontend && npm install && npm run dev
```

浏览器打开 **`http://127.0.0.1:5173`**（管理员入口 `http://127.0.0.1:5173/admin`）即可体验。

---

## 目录结构

```text
.
├── mcp_server/                  # 独立零信任 MCP Server（仅持有 MySQL 只读账号）
│   ├── auth.py                  # HMAC-SHA256 旁路上下文验签与角色动态工具策略
│   ├── db.py                    # SQLAlchemy Async 只读表模型与连接池
│   └── server.py                # FastMCP 3 Resources + 11 受控 Tools（含 compare_metrics）
├── backend/                     # FastAPI 异步网关与 LangGraph 状态图编排层
│   └── app/
│       ├── agent/               # LangGraph StateGraph / HITL / MCP 桥接 / ECharts 组装
│       ├── api/                 # auth / chat(SSE) / operations / org_admin / sys_monitor / store_map / c_client / integrations
│       ├── core/                # Pydantic Settings / JWT / bcrypt / HMAC 签名
│       ├── db/                  # SQLAlchemy 模型、读写连接与幂等 30 天种子数据
│       └── services/            # Redis 预聚合缓存、异步分布式锁与短信 OTP 服务
├── frontend/                    # React 19 + Vite + TypeScript + Tailwind + ECharts 前端
│   ├── public/                  # 品牌 Logo 与本地菜品素材
│   └── src/                     # AuthPage / Chat / Operations / DashboardModals / StoreMapView / OrgAdminView / SysAdminView / Client
├── infra/                       # Dockerfiles、MySQL 读写/只读初始化脚本与 Nginx 反代配置
├── tests/                       # 自动化单元/集成/零信任/HITL/SSE 与无头浏览器 E2E 测试套件
├── docs/images/                 # README 展示截图
├── docker-compose.yml           # MySQL 8 + Redis 8 + MCP + Backend + Frontend + Nginx 编排
├── pyproject.toml               # uv 项目与依赖定义
└── .env.example                 # 环境变量模板（严禁提交真实 .env）
```

---

## 自动化测试与验证

所有自动化测试无需依赖外部 Docker，通过 `uv` 即可一键复现：

```bash
# 1. 运行全量后端 / MCP 零信任 / LangGraph HITL / SSE / 看板 / 组织人事 / 地图测试（43 项）
uv run pytest -v

# 2. 运行前端类型检查、生产构建与 SSE 流式解析验证
cd frontend && npx tsc --noEmit && npm run build && node scripts/verify-stream.mjs

# 3. 运行无头浏览器全链路 E2E 测试（含真实 LLM + MCP + HITL + B/C 联动）
uv run python tests/e2e/run_browser_e2e.py
```

---

## 安全声明

- 仓库内置严格 [.gitignore](./.gitignore)，所有 `.env`、`*apikey*`、`*secret*` 均被排除在版本控制之外。
- 推送或部署到公网前，请务必修改 `.env` 中的 `JWT_SECRET_KEY`、`MCP_CONTEXT_HMAC_SECRET`、数据库密码，并将 `SMS_DEV_ECHO` 设为 `false`。
