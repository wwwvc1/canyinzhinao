# AGENTS.md — 连锁餐饮门店运营智能系统（餐饮智脑 AI）多智能体协作宪法

本文件是本仓库所有 AI 员工（`antigravity`、`codex`、`opencode`）与总指挥官共同遵守的最高工程规范。任何任务开始前必须先阅读本文件与 [prd.md](./prd.md)。

---

## 1. 组织架构与角色分工

本项目采用 **Orca Orchestration** 多智能体协同开发模式：

| 角色 / Agent ID | 定位 | 负责目录（独占写权限边界） | 核心职责 |
| :--- | :--- | :--- | :--- |
| **Commander（主控 Antigravity）** | 总指挥官 | `AGENTS.md`、`prd.md`、架构契约、最终集成与验收 | 需求拆解、接口契约冻结、通过 `orca orchestration` 派发任务、验收交付物、执行熔断接管决策 |
| **`antigravity`** | 整体后端 & Agent 工程师 | `backend/`、`mcp_server/`、`infra/`、`docker-compose.yml`、`pyproject.toml`、`.env.example` | 独立 MCP Server（零信任鉴权 + 动态工具过滤）、LangGraph 状态图与 Human-in-the-loop、FastAPI + SSE 流式网关、MySQL/Redis 持久化与定时预聚合、钉钉/飞书预留适配层、C 端下单数据联动接口、种子数据 |
| **`codex`** | 前端工程师 | `frontend/` | B 端运营智能工作台 + C 端扫码点餐与会员预览页（实时数据联动），严格遵循 `code.html` 主题设计，优先调用项目级 `.agents/skills/ui-ux-pro-max` 与 `.agents/skills/magic-ui` |
| **`opencode`** | 测试工程师 | `tests/` | 单元测试、MCP 零信任越权与动态工具过滤测试、LangGraph 状态图与 HITL 恢复测试、SSE 心跳与 `done` 事件测试、前后端联调与 E2E 冒烟测试 |

### 目录隔离原则
- 各员工**严禁越权修改**非自身负责目录的核心代码；若发现跨端接口或 Bug，必须通过回报消息向 Commander 报告，由 Commander 统一派发给对应负责人修复。
- 共享契约文件（如 OpenAPI Schema、SSE 事件协议、MCP Tool 列表）变更必须经 Commander 确认并同步更新 `prd.md`。

---

## 2. 12 次重试熔断与 Antigravity 接管规则（硬性规定）

1. **重试计数口径**：针对同一子任务，某员工每次出现启动失败、运行中断/超时、命令报错未修复、或 Commander 验收不通过被打回修改，均计为 **1 次重试**。
2. **熔断阈值（12 次）**：一旦任意员工（`codex`、`opencode` 或单个后端子员工）在某个任务上累计重试达到 **12 次**（即第 12 次仍未达成验收标准）：
   - Commander **立即停止**向该员工继续派发该任务（且本轮内不再依赖该失败员工）；
   - 由 **Antigravity 直接接手**该任务的完整实现、自测与交付；
   - 在交接与最终报告中明确记录熔断触发原因、累计重试次数与接管结果。

---

## 3. 技术选型红线：后端/Agent 严禁手搓，前端可灵活定制

### 3.1 后端 & Agent 绝对红线（严禁手搓技术组件）

> **强制要求**：所有后端基础设施、协议层、Agent 编排、状态持久化、安全鉴权、流式推送、定时调度与数据库访问，**必须使用官方维护的成熟 SDK 与库，绝对禁止手搓替代轮子**！

| 能力域 | 强制使用的官方/标准组件 | 严禁手搓的反例 |
| :--- | :--- | :--- |
| Python 包与环境管理 | `uv` + `pyproject.toml` | 禁止散落手写 `pip` 脚本或全局环境污染 |
| MCP Server 协议层 | 官方 Python MCP SDK：`mcp`（`FastMCP` / `mcp.server`） | **禁止**自己手写 JSON-RPC / MCP 协议解析或伪造工具注册表 |
| MCP Client 桥接 | 官方 `langchain-mcp-adapters` / 官方 `mcp.client` | **禁止**手写 HTTP 包装冒充 MCP 调用 |
| Agent 状态图编排 | 官方 `langgraph`（`StateGraph`、`interrupt`、`Command`、`ToolNode`） | **禁止**用手写 `while True` 循环或手搓状态机替代 LangGraph |
| LLM 接入层 | 官方 `langchain-openai`（`ChatOpenAI`，OpenAI-Compatible 格式） | **禁止**手搓 raw `urllib`/`requests` 拼装 OpenAI 请求与流式 chunk 解析 |
| 多轮会话持久化 | 官方 `langgraph-checkpoint-redis`（`AsyncRedisSaver`） | **禁止**自己手写 Redis JSON 序列化来替代 LangGraph Checkpointer |
| 异步分布式锁与缓存 | 官方 `redis`（`redis.asyncio` + `redis.asyncio.lock.Lock`） | **禁止**手写内存 dict 假锁或无过期时间的不安全锁 |
| Web API 与参数校验 | 官方 `fastapi` + `uvicorn` + `pydantic` v2 + `pydantic-settings` | **禁止**手写参数校验 dict 解析 |
| SSE 流式推送 | 官方 `sse-starlette`（`EventSourceResponse`） | **禁止**手拼不规范 `data:` 字符串导致断流/缺少心跳或 `done` 事件 |
| 数据库访问 | 官方 `sqlalchemy[asyncio]` + `aiomysql`（参数化 ORM/Core 查询） | **禁止**任何形式的字符串拼接 SQL 或允许 LLM 输出自由 SQL |
| 身份认证 | 官方 `pyjwt` + `passlib[bcrypt]`（或 `pwdlib`） | **禁止**手写 base64 伪 Token 或明文密码 |
| 定时预聚合调度 | 官方 `apscheduler`（`AsyncIOScheduler`） | **禁止**手写 `while True: asyncio.sleep(...)` 裸协程调度 |
| 钉钉 / 飞书适配 | 官方 `httpx`（异步客户端）+ 遵循钉钉/飞书官方签名校验与回调协议 | 预留标准 Adapter 与可配置 `.env`，严禁硬编码密钥 |
| 容器编排 | 官方 `Docker` + `Docker Compose` + 官方 `mysql:8`、`redis:7`、`nginx` 镜像 | 禁止非标环境依赖 |

### 3.2 前端开发规范（允许灵活手搓定制）
- **基础栈**：React 19 + Vite + TypeScript + Tailwind CSS + Apache ECharts + Lucide / Material Symbols。
- **组件与 Skill**：已安装项目级前端 Skill（`.agents/skills/ui-ux-pro-max` 与 `.agents/skills/magic-ui`），优先参考两者进行交互排布、动效与响应式打磨；同时**允许前端工程师按 `code.html` 视觉风格灵活手搓定制 UI 组件与毛玻璃/液态金属样式**。

---

## 4. 视觉设计规范（严格对齐 `code.html`）

前端所有页面（B 端运营工作台 + C 端扫码点餐/会员预览页）必须保持与 [code.html](./code.html) 一致的 **Culinary Glass + Liquid Metal（暖瓷赤陶毛玻璃 + 液态金属）** 设计体系：

- **品牌资产**：系统 Logo 使用项目根目录的 [橙色玻璃餐饮数据分析图标.png](./橙色玻璃餐饮数据分析图标.png)（构建时拷贝至 `frontend/public/logo.png`）。
- **核心色板（Light / Dark 双套 Token）**：
  - Light 背景与表面：`#FFF8F6`（主背景）、`#FFFFFF`（最低层容器）、`#FFF1ED` / `#FFE9E4` / `#FCE3DD`（层次表面）
  - Light 品牌主色与辅色：`#791800`（深赤陶主色 Primary）、`#9E2A0B`（Primary Container）、`#9C4400`（暖琥珀辅色 Secondary）、`#FD853A`（Secondary Container）、`#00319F`（Tertiary 信息高亮）
  - 语义状态色：Success `#15803D` / `#DCFCE7`，Warning `#B45309` / `#FEF3C7`，Error `#BA1A1A` / `#FFDAD6`
  - Dark 表面与主色：`#1C100E`（暗背景）、`#2A1C19`（暗容器）、`#FFB4A2`（暗主色）、`#FFB68F`（暗辅色）
- **字体体系**：
  - Display / Headline：`"Alata", sans-serif`
  - Title / Body / Label：`"Instrument Sans", "PingFang SC", "Microsoft YaHei", sans-serif`
  - 数值 / 金额 / 代码：`"Red Hat Mono", monospace`（强制 `tabular-nums` 对齐）
- **核心材质类名**：
  - `.culinary-glass-bg`：暖橙/赤陶三点径向渐变底色
  - `.glass-panel`：`backdrop-filter: blur(20px) saturate(165%)` + 顶部 1px 高光内阴影
  - `.liquid-metal-primary` / `.liquid-metal-amber`：纵向金属渐变 + 上下内高光/暗边 + 点击微缩放 `scale(0.97)`
  - `.liquid-glass-btn`：半透明暖白液态玻璃按钮

---

## 5. 安全、零信任与密钥铁律

1. **零信任身份旁路注入**：
   - MCP Tools 的入参 Schema **绝不允许**暴露 `store_id`、`region_id`、`role`、`user_id` 等身份字段（除非是经权限校验后的跨店调拨目标门店 `target_store_id` 等业务参数，且必须在服务端校验当前角色有权操作）。
   - 登录态身份信息只能由 FastAPI 网关解析 JWT 后，通过请求上下文/Header 旁路注入至 MCP Server，防止 Prompt Injection 或模型篡改身份越权查数。
2. **动态工具过滤**：
   - MCP Server 根据旁路注入的 `role` 在 `list_tools` 时动态裁剪可见工具列表，并在 `call_tool` 时二次校验，做到「看不见、也调不动」。
3. **只读隔离与行数封顶**：
   - 编排层（Backend / LangGraph）**禁止持有 MySQL 查询凭证**，所有运营数据分析必须经 MCP Server 调用；MCP Server 查询类工具统一使用 MySQL **只读账号**、参数化查询，并强制 `MAX_ROWS = 200` 上限。
4. **敏感信息保护**：
   - 用户后续放入项目目录的 OpenAI API Key `.md` 文件及 `.env` 均属于机密文件，已被 `.gitignore` 忽略。
   - **严禁**任何员工将真实 API Key、数据库密码、钉钉/飞书 Secret 写入代码、测试报告、日志输出、前端打包产物或 Git 提交记录。

---

## 6. 工作流与交付验收标准

- **代码提交与自测**：每位员工在提交完成汇报（`worker_done`）前，必须给出**可复现的验证命令与真实执行输出**（如 `uv run pytest`、`npm run build`、接口 curl/SSE 验证日志），禁止空口宣称完成。
- **失败如实汇报**：若验证命令失败，必须完整汇报失败现象与根因，不得隐瞒或降级跳过断言。
- **文档同步**：任何 API 路径、SSE 事件字段或环境变量新增/变更，必须同步更新 `.env.example` 与 `prd.md`。
