# PRD — 连锁餐饮门店运营智能系统（餐饮智脑 AI）

> **版本**：v1.0（Round 1 需求定稿）  
> **对齐依据**：[粗略需求.md](./粗略需求.md)、[code.html](./code.html) 及需求对齐确认结论  
> **协作规范**：[AGENTS.md](./AGENTS.md)

---

## 1. 产品背景与核心目标

面向连锁餐饮多门店日常运营场景，构建一套**安全解耦、支持多角色零信任隔离、具备多轮推理与人工审批闭环**的智能数据与协同系统：

1. **自然语言经营问答**：店长、区域经理、总部运营人员可直接用自然语言查询营业额、客单价、菜品销量、库存水位、会员复购等数据，并实时获得交互式图表与结论。
2. **异常损耗智能归因**：自动识别超出 BOM 理论耗用阈值的食材损耗异常，结合近 7/30 天同比环比、出餐销量、批次效期与报损登记，输出结构化归因报告。
3. **跨店补货协同审批闭环（Human-in-the-loop）**：发现库存告急或异常损耗时，系统自动检索同城/同区库存盈余门店，生成跨店调拨补货草案并触发 **LangGraph `interrupt()` 人工确认挂起**，审批通过后落库生成正式补货单。
4. **MCP 能力物理隔离与多端复用**：核心数据能力独立封装为标准 **MCP Server**，编排层不接触数据库凭证；同一套 MCP + LangGraph 引擎同时支撑 **B 端运营工作台**、**异常巡检预警**、**总部经营分析**，并预留标准 **钉钉 & 飞书办公机器人** 接入接口。
5. **B/C 双端实时数据联动演示**：除主应用 **B 端运营工作台** 外，附带复刻 [code.html](./code.html) 的 **C 端扫码点餐与会员预览页**。用户在 C 端下单后实时写入 MySQL（订单、销量、库存扣减、会员积分与储值），切回 B 端看板或向 AI 提问立即体现最新数据。

---

## 2. 角色体系与零信任权限矩阵

系统内置 **3 个演示账号（前端支持一键切换角色）**，用于完整演示零信任上下文旁路注入、数据行级隔离与 MCP 动态工具裁剪：

| 角色 (`role`) | 演示账号 | 管辖范围 | 可见数据范围 | 允许调用的 MCP Tools | 不可见 / 禁止调用的工具 |
| :--- | :--- | :--- | :--- | :--- | :--- |
| **门店店长** (`store_manager`) | 林志远（上海静安旗舰店） | `store_id = S001` | 仅限本店营收、菜品、库存、损耗、会员、本店补货单 | 本店营收查询、菜品销量排行、库存与批次查询、异常损耗归因、会员概览、可调拨邻店查询、**发起跨店补货申请** | 全集团/跨区对比分析、**审批/驳回跨店补货单** |
| **区域运营经理** (`region_manager`) | 周明（华东大区） | `region_id = EAST`（含 S001/S002/S003/S004） | 华东区内全部门店及门店对比 | 区域/单店营收与多店对比、菜品销量、库存与损耗归因、会员分析、**发起 & 审批跨店补货单**、触发区域异常巡检 | 总部跨大区全局经营汇总（含华北区） |
| **总部经营分析总监** (`hq_director`) | 陈思语（全国总部） | `ALL`（全部大区与门店） | 全集团所有大区与门店 | **全量 MCP Tools**（含全国跨大区经营分析、门店健康度排名、全量审批与巡检） | 无 |

### 零信任鉴权实现约束
- FastAPI 网关验证 JWT（`PyJWT`），解析得到不可伪造的 `UserContext(user_id, username, role, store_id, region_id)`。
- 网关调用 MCP Server 时，将签名后的上下文通过 **HTTP Header / MCP Request Meta** 旁路注入；**MCP Tool 参数定义中绝对不出现 `role`、`user_id`、`current_store_id` 等身份字段**。
- MCP Server 在处理 `list_tools` 时基于旁路上下文动态过滤工具清单；在 `call_tool` 时再次强校验角色权限并强制附加 `WHERE store_id = :ctx_store_id`（或 `region_id = :ctx_region_id`）过滤条件。

---

## 3. 系统总体技术架构（官方维护组件清单）

### 3.1 后端 & Agent（严禁手搓，全部采用官方维护组件）
- **运行与包管理**：Python 3.12+、`uv`
- **MCP Server（独立服务）**：官方 Python MCP SDK（`mcp` / `FastMCP`，Streamable HTTP 传输）
- **Agent 编排**：`langgraph` + `langchain-core` + `langchain-openai` + `langchain-mcp-adapters`
- **状态与缓存**：`langgraph-checkpoint-redis`（会话检查点）+ `redis`（`redis.asyncio` 分布式锁 + 预聚合指标缓存）
- **Web 网关与 SSE**：`fastapi` + `uvicorn` + `sse-starlette` + `pydantic` v2 + `pydantic-settings`
- **数据库**：MySQL 8.0 + `sqlalchemy[asyncio]` + `aiomysql`（查询工具仅用只读 DB 账号；写操作仅限 C 端下单与审批通过后的补货单落库）
- **定时预聚合**：`apscheduler`（`AsyncIOScheduler` 每 5 分钟及写入事件后刷新门店日汇总缓存）
- **鉴权与 HTTP**：`pyjwt` + `passlib[bcrypt]` + `httpx`
- **容器化交付**：`Docker` + `Docker Compose` + `Nginx`（强制 `proxy_buffering off;`、`proxy_read_timeout 300s;`）

### 3.2 LLM 接入规范（OpenAI-Compatible）
- 通过 `.env` 统一配置（兼容 DeepSeek / 通义千问 / 豆包 / OpenAI / 任何 OpenAI 兼容网关）：
  ```env
  LLM_API_KEY=your_openai_compatible_key
  LLM_BASE_URL=https://api.openai.com/v1
  LLM_MODEL=gpt-4o-mini
  LLM_TEMPERATURE=0.1
  ```
- 使用官方 `langchain_openai.ChatOpenAI(api_key=..., base_url=..., model=..., streaming=True)`。
- 若用户稍后将 OpenAI 格式 API Key 写入项目目录下的独立 `.md` 文件，后端严禁把该文件提交至 Git，由配置加载逻辑或运维填入 `.env` 使用。

### 3.3 前端（React + Vite + `code.html` 主题，允许灵活手搓定制）
- React 19 + Vite + TypeScript + Tailwind CSS + Apache ECharts + Lucide React / Material Symbols Outlined。
- 安装并使用项目级 Skill `.agents/skills/ui-ux-pro-max` 与 `.agents/skills/magic-ui`。
- 严格遵循 [code.html](./code.html) 的暖瓷赤陶毛玻璃 + 液态金属视觉体系，支持亮色（默认，对齐 `code.html`）与暗色模式切换，Logo 使用 [橙色玻璃餐饮数据分析图标.png](./橙色玻璃餐饮数据分析图标.png)。

---

## 4. MCP Server 详细设计（Resources 与 Tools 契约）

MCP Server 作为独立进程（默认端口 `8001`）运行，是唯一持有 MySQL **只读账号** 的数据分析服务。

### 4.1 只读 Resources（快照类，优先命中 Redis 预聚合缓存）

| Resource URI | 描述 | 权限隔离 |
| :--- | :--- | :--- |
| `store://summary/daily` | 当前权限范围内的当日/近7日核心经营快照（营业额、订单数、客单价、损耗率） | 自动按上下文 `store_id`/`region_id` 过滤 |
| `store://inventory/alerts` | 当前权限范围内的低库存预警与异常高损耗食材快照 | 同上 |
| `auth://current/capabilities` | 当前登录角色元信息、可见门店列表、动态裁剪后的可用工具说明 | 返回给网关与前端安全抽屉展示 |

### 4.2 结构化 Tools（参数化受控查询，严禁自由 SQL，硬上限 `MAX_ROWS=200`）

| Tool 名称 | 入参（Pydantic 强校验，无身份字段） | 功能说明 | 可见角色 |
| :--- | :--- | :--- | :--- |
| `query_store_revenue` | `date_from`, `date_to`, `granularity` (`day`/`hour`), `target_store_code?` | 查询营收、订单量、客单价、同比环比趋势（返回结构化序列供图表渲染） | 全部角色（非总部/区经理传入非本店 `target_store_code` 直接拒绝） |
| `query_dish_sales_ranking` | `date_from`, `date_to`, `category?`, `top_n` (`1..20`), `sort_by` (`sales_qty`/`revenue`) | 查询菜品销量与销售额排行榜 | 全部角色 |
| `query_inventory_status` | `ingredient_keyword?`, `only_alerts` (`bool`), `limit` (`1..200`) | 查询库存现存量、安全水位、临期批次与当前状态 | 全部角色 |
| `analyze_loss_attribution` | `date_from`, `date_to`, `ingredient_name?` | **异常损耗多维归因**：对比 BOM 理论耗用 vs 实际出库/报损，拆分原因（冷链超时/切配损耗/效期报废/盘点差异）与环比变化 | 全部角色 |
| `query_member_metrics` | `date_from`, `date_to`, `tier?` (`黑金`/`黄金`/`普通`) | 查询会员消费占比、复购率、储值余额变动、积分活跃度 | 全部角色 |
| `find_replenishment_sources` | `ingredient_code`, `required_qty` | 检索同城/同大区库存盈余、可调拨出的候选门店及距离/可调数量 | 全部角色 |
| `create_replenishment_request` | `source_store_code`, `ingredient_code`, `quantity`, `reason` | 生成跨店补货申请草案（触发 LangGraph HITL 人工确认后再正式落库） | 全部角色 |
| `query_multi_store_comparison` | `date_from`, `date_to`, `metric` (`revenue`/`loss_rate`/`avg_ticket`) | 多店横向对比排名与异常门店定位 | `region_manager`, `hq_director` |
| `approve_replenishment_request` | `request_no`, `decision` (`approved`/`rejected`), `comment?` | 审批/驳回跨店补货单 | `region_manager`, `hq_director` |
| `query_hq_region_overview` | `date_from`, `date_to` | 全国各大区经营汇总与健康度评分 | 仅 `hq_director` |

---

## 5. LangGraph 状态图编排与上下文隔离设计

补全 [粗略需求.md](./粗略需求.md) 第 2 条核心设计：

### 5.1 状态图拓扑

```mermaid
stateDiagram-v2
    [*] --> load_context : 注入不可伪造 UserContext & 动态拉取 MCP Tools
    load_context --> classify_intent : 识别意图(查数/异常归因/跨店补货/常规问答)
    classify_intent --> agent_reasoning : LLM 绑定过滤后的 MCP Tools
    agent_reasoning --> execute_mcp_tools : 需要调用受控 MCP Tools
    execute_mcp_tools --> agent_reasoning : 返回参数化结果(支持多跳归因)
    agent_reasoning --> replenishment_hitl : 识别到发起/审批补货写操作
    replenishment_hitl --> execute_write_action : interrupt() 挂起 -> 用户前端确认 resume(approve)
    replenishment_hitl --> agent_reasoning : 用户前端取消/修改 resume(cancel/edit)
    execute_write_action --> chart_builder : 落库成功并刷新缓存
    agent_reasoning --> chart_builder : 数据收集完毕
    chart_builder --> finalize_response : 生成文字结论 + ECharts 结构化图表 Payload
    finalize_response --> [*]
```

### 5.2 核心工程机制
1. **上下文与 Checkpoint 严格隔离**：
   - 使用官方 `langgraph-checkpoint-redis`（`AsyncRedisSaver`）。
   - `thread_id` 强制采用复合命名空间：`tenant:{region_id}:{store_id}:{role}:{session_id}`，杜绝跨角色/跨门店会话串线。
2. **异步分布式锁防连点冲突**：
   - 同一 `thread_id` 收到并发请求时，网关通过 `redis.asyncio.lock.Lock(name=f"lock:thread:{thread_id}", timeout=60, blocking=False)` 抢锁；抢锁失败立即返回 `409 Conflict`（友好提示“上一轮分析仍在执行中，请稍候”），避免并发写入破坏 LangGraph Checkpoint 状态。
3. **Human-in-the-loop（跨店补货审批中断与恢复）**：
   - 当 Agent 决定执行 `create_replenishment_request` 或 `approve_replenishment_request` 时，进入 `replenishment_hitl` 节点调用 LangGraph 原生 `interrupt(payload)`，向前端推送 `event: interrupt` 结构化确认卡片（含调出门店、食材、数量、损耗归因摘要）。
   - 用户点击「确认提交」或「取消」后，前端调用 `POST /api/v1/chat/resume`，后端通过 `graph.astream(Command(resume={"action": "approve", ...}), config=...)` 恢复图执行并继续 SSE 流式返回最终结果。

---

## 6. FastAPI + SSE 流式推送协议与接口清单

### 6.1 SSE 事件契约（`/api/v1/chat/stream` & `/api/v1/chat/resume`）
响应头必须包含：`Content-Type: text/event-stream`、`Cache-Control: no-cache`、`Connection: keep-alive`、`X-Accel-Buffering: no`。

| Event 名称 | Payload 示例 | 前端行为 |
| :--- | :--- | :--- |
| `thinking` | `{"step": "classify_intent", "message": "正在解析门店查询意图并加载权限范围内的 MCP 工具..."}` | 更新实时思考进度条 |
| `tool_call` | `{"tool": "analyze_loss_attribution", "args": {"ingredient_name": "谷饲肥牛"}, "masked_context": {"store": "S001", "role": "store_manager"}}` | 渲染 MCP 工具调用轨迹卡片 |
| `tool_result` | `{"tool": "analyze_loss_attribution", "rows": 6, "cached": false, "duration_ms": 42}` | 展示工具返回摘要与耗时 |
| `token` | `{"delta": "近 3 天上海静安旗舰店谷饲肥牛损耗率升至 8.6%..."}` | 流式追加 Markdown 回复 |
| `chart` | `{"chart_type": "bar_line", "title": "近7日谷饲肥牛理论耗用 vs 实际损耗", "echarts_option": {...}}` | 内嵌渲染交互式 ECharts 图表 |
| `interrupt` | `{"interrupt_id": "...", "type": "replenishment_confirm", "draft": {"from_store": "上海徐汇店", "to_store": "上海静安旗舰店", "ingredient": "谷饲肥牛", "qty": 25, "unit": "kg", "reason": "..."}}` | 渲染液态金属确认/驳回卡片 |
| `heartbeat` | `{"ts": "2026-12-12T02:30:00Z"}` | 每 **15 秒** 发送一次保活帧，防止代理超时断链 |
| `error` | `{"code": "LOCK_CONFLICT", "message": "..."}` | 展示可理解错误提示 |
| `done` | `{"thread_id": "...", "usage": {...}}` | **显式终止事件**：前端收到后立即 `close()` 连接，彻底规避客户端断线重连风暴 |

### 6.2 核心 REST API 列表
- **认证与角色切换**：
  - `POST /api/v1/auth/demo-login`（支持 3 个演示角色一键登录签发 JWT）
  - `GET /api/v1/auth/me`（返回当前身份 + 从 MCP `auth://current/capabilities` 获取的动态可见工具清单）
- **AI 对话与中断恢复**：
  - `POST /api/v1/chat/stream`（SSE 流式对话）
  - `POST /api/v1/chat/resume`（SSE 流式恢复 `interrupt` 审批）
  - `GET /api/v1/chat/sessions` / `GET /api/v1/chat/sessions/{session_id}/history`
- **B 端经营看板与协同模块**：
  - `GET /api/v1/dashboard/overview`（消费 Redis 预聚合日汇总指标）
  - `GET /api/v1/alerts/loss`（异常损耗巡检列表）
  - `GET /api/v1/replenishment/requests`（跨店补货单列表与状态流转）
  - `POST /api/v1/replenishment/requests/{id}/decision`（区经理/总部直接审批接口）
- **C 端扫码点餐与会员预览联动**：
  - `GET /api/v1/c-client/menu?store_code=S001`（门店菜单、热销标识、实时库存状态）
  - `GET /api/v1/c-client/member/{member_id}`（黑金会员积分、储值余额、优惠券）
  - `POST /api/v1/c-client/orders`（提交点餐订单：原子写入订单/订单明细、按菜品 BOM 扣减食材库存、累加会员积分/扣减储值，并实时失效该店 Redis 预聚合缓存）
- **钉钉 & 飞书机器人预留接入接口**：
  - `POST /api/v1/integrations/dingtalk/webhook`（预留钉钉官方 HmacSHA256 签名验证 + 机器人事件解析 + 调用 LangGraph + 返回 ActionCard JSON）
  - `POST /api/v1/integrations/feishu/events`（预留飞书官方 `url_verification` challenge 响应 + Token/签名校验 + 调用 LangGraph + 飞书交互卡片结构）
  - `GET /api/v1/integrations/status`（返回钉钉/飞书配置就绪状态与 Webhook 接入说明，供用户快速配置）
  - `POST /api/v1/integrations/mock-im/send`（本地免账号模拟钉钉/飞书机器人消息触发与卡片预览）

---

## 7. 前端页面规划与双端体验（严格对齐 `code.html` 主题）

### 7.1 导航与布局
- 顶部全局玻璃顶栏（`.glass-panel`）：
  - 左侧：品牌 Logo（`橙色玻璃餐饮数据分析图标.png`）+ 「餐饮智脑 AI · 连锁门店运营系统」
  - 中部主模式切换：
    1. **AI 运营助手**（核心对话 + 流式图表 + 补货审批卡片 + 预设快捷提问芯片）
    2. **经营看板**（KPI 卡片 + 营收趋势/菜品排行/会员构成 ECharts 图表 + 实时缓存命中标识）
    3. **异常损耗 & 跨店补货**（损耗预警列表、一键「AI 归因」跳转、补货单审批流）
    4. **C 端点餐演示**（嵌入/切换至复刻 [code.html](./code.html) 的移动端仿真视图，下单后顶部提示「已实时写入上海静安旗舰店经营数据，可切回 B 端查数验证」）
  - 右侧：
    - **角色一键切换器**（店长 / 华东区经理 / 总部总监）
    - **零信任 MCP 权限透视抽屉**（点击展开，实时展示旁路注入的 Context 与动态过滤前后的 MCP Tools 对比）
    - **钉钉/飞书接入配置状态弹窗**（查看预留 Webhook 地址与模拟发送测试）
    - 亮/暗主题切换按钮

---

## 8. 种子数据与端到端演示剧本

系统启动时自动初始化真实感强的连锁餐饮业务数据集（幂等导入，支持重置）：

- **5 家门店**：`S001 上海静安旗舰店`（华东）、`S002 上海徐汇美罗店`（华东）、`S003 杭州西湖银泰店`（华东）、`S004 南京新街口店`（华东）、`S005 北京国贸旗舰店`（华北）。
- **12+ 核心菜品**（含 [code.html](./code.html) 同款菜品：`招牌鲜切肥牛锅 ¥98`、`黄金脆皮鸡块 ¥36`、`冰摇柚子气泡茶 ¥22` 等）及精确 **菜品-食材 BOM 配方表**。
- **核心预设演示剧本**：
  1. **零信任越权拦截**：切换为「上海静安旗舰店店长」，尝试问「对比一下全国各门店和北京国贸店的营业额」→ 系统因动态工具过滤无跨店对比工具且上下文强制锁定 `S001`，礼貌拒绝越权并仅提供本店数据；切换为「总部经营分析总监」后再问，立即输出全国 5 店对比 ECharts 柱状图。
  2. **异常损耗归因 + 跨店补货 HITL 闭环**：店长提问「帮我排查静安店最近 3 天肥牛损耗为什么偏高，库存不够的话帮我找附近门店调拨 25kg」→ AI 依次调用 `analyze_loss_attribution`（识别出冷链温控波动+切配损耗偏高，损耗率 8.6% 远超 3.0% 基准）与 `find_replenishment_sources`（定位徐汇店库存盈余 68kg、距 4.2km）→ 触发 `interrupt()` 弹出液态金属补货确认卡 → 店长点击确认 → 正式生成待审批补货单 → 切换「华东区运营经理」一键审批通过。
  3. **C 端下单实时联动 B 端**：在「C 端点餐演示」页以「黑金会员·林先生」身份加购 2 份「招牌鲜切肥牛锅」下单 → 切回 B 端问 AI「上海静安旗舰店今天招牌鲜切肥牛锅卖了多少份？肥牛库存还剩多少？」→ 实时返回刚刚更新后的精确数字。

---

## 9. 验收标准与里程碑

- **Round 1（本轮）**：产出 `AGENTS.md`、`prd.md`、`.gitignore`；安装 `ui-ux-pro-max` 与 `magicui` 两个项目级前端 Skill；验证 `antigravity`、`codex`、`opencode` 三名员工均可经 Orca 正常唤醒与回报。
- **Round 2（后端 & MCP & Agent 原型）**：`antigravity` 落地 Docker Compose（MySQL 8 + Redis 7）、种子数据、独立 MCP Server、LangGraph 状态图与 HITL、FastAPI SSE 网关、C 端下单接口及钉钉/飞书预留接口。
- **Round 3（前端工作台 & C 端联动）**：`codex` 基于 `code.html` 主题与两个前端 Skill 落地完整的 B 端运营工作台 + C 端扫码点餐预览页，并完成 SSE 流式图表与 HITL 审批联调。
- **Round 4（全链路测试与容器化交付）**：`opencode` 编写并执行自动化测试套件（零信任越权、工具动态过滤、分布式锁、SSE 心跳/done、HITL 恢复、B/C 联动），全栈 `docker compose up` 一键启动验收。
