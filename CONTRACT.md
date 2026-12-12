# CONTRACT.md — 前后端 & MCP & 测试冻结接口契约（v1.0）

本文件由 Commander 冻结，作为 `antigravity`（后端/Agent）、`codex`（前端）、`opencode`（测试）并行开发的**唯一权威接口契约**。所有端点路径、请求体、响应字段与 SSE 事件名必须严格一致。

---

## 1. 服务端口与路由约定

| 服务 | 本地开发地址 | Docker 内部地址 | 健康检查 |
| :--- | :--- | :--- | :--- |
| MySQL 8 | `127.0.0.1:3307`（避开本机 3306） | `mysql:3306` | `mysqladmin ping` |
| Redis 8（含 RedisJSON & RediSearch） | `127.0.0.1:6380` | `redis:6379` | `redis-cli ping` |
| 独立 MCP Server（FastMCP Streamable HTTP） | `http://127.0.0.1:8001/mcp` | `http://mcp-server:8001/mcp` | `GET http://127.0.0.1:8001/health` |
| FastAPI 后端网关 | `http://127.0.0.1:8000` | `http://backend:8000` | `GET http://127.0.0.1:8000/health` |
| Frontend Vite Dev | `http://127.0.0.1:5173`（`/api` 代理至 `8000`） | `http://frontend:80` | `GET /` |
| Nginx 统一反代入口 | `http://127.0.0.1:8080` | `nginx:80` | `GET /health` |

---

## 2. 认证与零信任权限透视

### 2.1 `POST /api/v1/auth/demo-login`
- **Request**:
  ```json
  { "role": "store_manager" }
  ```
  可选值：`"store_manager"` | `"region_manager"` | `"hq_director"`。
- **Response (`200 OK`)**:
  ```json
  {
    "access_token": "<jwt>",
    "token_type": "bearer",
    "user": {
      "user_id": "U001",
      "username": "lin_zhiyuan",
      "display_name": "林志远",
      "title": "上海静安旗舰店 · 店长",
      "role": "store_manager",
      "store_code": "S001",
      "store_name": "上海静安旗舰店",
      "region_code": "EAST",
      "region_name": "华东大区"
    }
  }
  ```

### 2.2 `GET /api/v1/auth/me`（需 `Authorization: Bearer <jwt>`）
- 网关向独立 MCP Server 旁路注入签名身份上下文，拉取 `list_tools` 与 `auth://current/capabilities` 后返回。
- **Response (`200 OK`)**:
  ```json
  {
    "user": {
      "user_id": "U001",
      "username": "lin_zhiyuan",
      "display_name": "林志远",
      "title": "上海静安旗舰店 · 店长",
      "role": "store_manager",
      "store_code": "S001",
      "store_name": "上海静安旗舰店",
      "region_code": "EAST",
      "region_name": "华东大区"
    },
    "mcp_capabilities": {
      "injected_context": {
        "role": "store_manager",
        "store_code": "S001",
        "region_code": "EAST",
        "context_transport": "hmac_signed_header_bypass"
      },
      "visible_tools": [
        { "name": "query_store_revenue", "description": "查询营收与客单价趋势", "category": "analytics" }
      ],
      "blocked_tools": [
        { "name": "query_multi_store_comparison", "reason": "需区域运营经理或总部经营分析总监权限" },
        { "name": "approve_replenishment_request", "reason": "需区域运营经理或总部经营分析总监权限" },
        { "name": "query_hq_region_overview", "reason": "仅总部经营分析总监可见" }
      ],
      "resources": [
        "store://summary/daily",
        "store://inventory/alerts",
        "auth://current/capabilities"
      ]
    }
  }
  ```

---

## 3. AI 流式对话与 HITL 审批恢复（SSE 协议）

### 3.1 `POST /api/v1/chat/stream`（需 JWT）
- **Request**:
  ```json
  {
    "session_id": "sess_default_001",
    "message": "帮我排查静安店最近3天肥牛损耗为什么偏高，库存不够的话帮我找附近门店调拨25kg"
  }
  ```
- **并发防连点冲突**：同一 `thread_id` 分布式锁占用时返回 `409 Conflict`：
  ```json
  { "detail": { "code": "LOCK_CONFLICT", "message": "上一轮智能分析仍在执行中，请稍候完成后再发送。" } }
  ```
- **Response**：`text/event-stream`（`EventSourceResponse`），必须包含响应头 `X-Accel-Buffering: no`、`Cache-Control: no-cache`。

### 3.2 `POST /api/v1/chat/resume`（需 JWT）
- 用于用户对 `interrupt` 跨店补货确认卡点击「确认提交」或「驳回/取消」后恢复 LangGraph 执行。
- **Request**:
  ```json
  {
    "session_id": "sess_default_001",
    "action": "approve",
    "comment": "同意紧急跨店调拨",
    "edited_quantity": 25.0
  }
  ```
  `action`: `"approve"` | `"reject"`；`edited_quantity` 可选。
- **Response**：同为 `text/event-stream`，推送恢复后的进度、落库结果与显式 `done` 事件。

### 3.3 标准 SSE 事件集
| `event` | `data` (JSON) |
| :--- | :--- |
| `thinking` | `{"step": "classify_intent", "message": "正在分析意图并加载权限内的 MCP 工具..."}` |
| `tool_call` | `{"call_id": "tc_1", "tool": "analyze_loss_attribution", "args": {"ingredient_name": "谷饲肥牛"}, "injected_context": {"role": "store_manager", "store_code": "S001", "region_code": "EAST"}}` |
| `tool_result` | `{"call_id": "tc_1", "tool": "analyze_loss_attribution", "rows": 5, "cached": false, "duration_ms": 38, "summary": "近3天谷饲肥牛损耗率 8.6%，超基准 3.0%"}` |
| `token` | `{"delta": "增量 Markdown 文本..."}` |
| `chart` | `{"chart_id": "ch_1", "chart_type": "bar_line", "title": "...", "subtitle": "...", "echarts_option": { ... }}` |
| `interrupt` | `{"interrupt_id": "int_1", "session_id": "sess_default_001", "thread_id": "...", "type": "replenishment_confirm", "title": "跨店补货申请人工确认", "draft": {"source_store_code": "S002", "source_store_name": "上海徐汇美罗店", "target_store_code": "S001", "target_store_name": "上海静安旗舰店", "ingredient_code": "ING001", "ingredient_name": "谷饲肥牛", "quantity": 25.0, "unit": "kg", "reason": "...", "estimated_distance_km": 4.2, "source_available_qty": 68.0}}` |
| `heartbeat` | `{"ts": "2026-12-12T03:00:00Z"}`（每 **15 秒** 保活） |
| `error` | `{"code": "AGENT_ERROR", "message": "..."}` |
| `done` | `{"session_id": "sess_default_001", "thread_id": "...", "interrupted": false, "finished_at": "..."}`（前端收到后立即断开，规避重连风暴） |

### 3.4 `GET /api/v1/chat/sessions` & `GET /api/v1/chat/sessions/{session_id}/history`（需 JWT）
- `GET /api/v1/chat/sessions` 返回：`{"sessions": [{"session_id": "...", "title": "...", "updated_at": "...", "has_pending_interrupt": false}]}`
- `GET /api/v1/chat/sessions/{session_id}/history` 返回：`{"session_id": "...", "messages": [{"id": "...", "role": "user"|"assistant", "content": "...", "tool_traces": [...], "charts": [...], "interrupt": null|{...}, "created_at": "..."}]}`

---

## 4. B 端经营看板、异常损耗与跨店补货

### 4.1 `GET /api/v1/dashboard/overview?days=7`（需 JWT）
- **Response (`200 OK`)**:
  ```json
  {
    "scope": { "role": "store_manager", "label": "上海静安旗舰店", "store_codes": ["S001"] },
    "cache_meta": { "cached": true, "source": "redis_preagg", "updated_at": "2026-12-12T03:00:00Z" },
    "kpis": {
      "today_revenue": 28640.0,
      "revenue_mom_pct": 12.4,
      "today_orders": 218,
      "avg_ticket": 131.38,
      "avg_loss_rate_pct": 4.8,
      "alert_count": 3,
      "member_revenue_share_pct": 64.2
    },
    "revenue_trend": [
      { "date": "2026-12-06", "revenue": 25400.0, "orders": 195, "avg_ticket": 130.26 }
    ],
    "top_dishes": [
      { "dish_code": "D001", "dish_name": "招牌鲜切肥牛锅", "category": "招牌必点", "sales_qty": 86, "revenue": 8428.0 }
    ],
    "member_tiers": [
      { "tier": "黑金会员", "count": 420, "revenue": 168200.0 }
    ],
    "store_comparison": [
      { "store_code": "S001", "store_name": "上海静安旗舰店", "region_name": "华东大区", "revenue": 182400.0, "orders": 1380, "loss_rate_pct": 4.8 }
    ]
  }
  ```

### 4.2 `GET /api/v1/alerts/loss`（需 JWT）
- **Response (`200 OK`)**:
  ```json
  {
    "items": [
      {
        "alert_id": "ALT-S001-ING001",
        "store_code": "S001",
        "store_name": "上海静安旗舰店",
        "ingredient_code": "ING001",
        "ingredient_name": "谷饲肥牛",
        "current_stock_kg": 8.5,
        "safety_stock_kg": 20.0,
        "actual_loss_rate_pct": 8.6,
        "baseline_loss_rate_pct": 3.0,
        "excess_loss_kg": 11.2,
        "primary_cause": "冷链温控波动与切配损耗偏高",
        "severity": "high",
        "recommended_prompt": "帮我排查上海静安旗舰店最近3天谷饲肥牛损耗偏高的原因，并查询附近库存盈余门店申请跨店调拨25kg",
        "detected_at": "2026-12-12T02:00:00Z"
      }
    ]
  }
  ```

### 4.3 `GET /api/v1/replenishment/requests`（需 JWT）
- **Response (`200 OK`)**:
  ```json
  {
    "items": [
      {
        "id": 1,
        "request_no": "REP-20261212-001",
        "source_store_code": "S002",
        "source_store_name": "上海徐汇美罗店",
        "target_store_code": "S001",
        "target_store_name": "上海静安旗舰店",
        "ingredient_code": "ING001",
        "ingredient_name": "谷饲肥牛",
        "quantity": 25.0,
        "unit": "kg",
        "reason": "近3天损耗异常且现存量低于安全水位",
        "status": "pending",
        "created_by": "林志远",
        "approved_by": null,
        "approval_comment": null,
        "created_at": "2026-12-12T02:30:00Z",
        "updated_at": "2026-12-12T02:30:00Z"
      }
    ]
  }
  ```

### 4.4 `POST /api/v1/replenishment/requests/{request_id}/decision`（需 JWT，仅 `region_manager` / `hq_director`）
- **Request**: `{"decision": "approved" | "rejected", "comment": "同意调拨"}`
- 权限不足（如 `store_manager`）返回 `403 Forbidden`。
- **Response (`200 OK`)**: 更新后的补货单对象（结构同上）。

---

## 5. C 端扫码点餐与会员预览联动（无需 B 端 JWT）

### 5.1 `GET /api/v1/c-client/menu?store_code=S001`
- **Response (`200 OK`)**:
  ```json
  {
    "store": { "store_code": "S001", "store_name": "上海静安旗舰店", "table_no": "A12 桌", "distance_text": "堂食扫码点餐 · 距您 120m" },
    "stores": [
      { "store_code": "S001", "store_name": "上海静安旗舰店" },
      { "store_code": "S002", "store_name": "上海徐汇美罗店" }
    ],
    "categories": ["招牌必点", "鲜切肉类", "酥脆小吃", "特调饮品"],
    "dishes": [
      {
        "dish_code": "D001",
        "dish_name": "招牌鲜切肥牛锅",
        "category": "招牌必点",
        "price": 98.0,
        "description": "每日冷链鲜切谷饲肥牛，配金汤菌菇锅底",
        "badge": "销量第1",
        "today_sales_qty": 86,
        "in_stock": true
      }
    ]
  }
  ```

### 5.2 `GET /api/v1/c-client/member/{member_code}`（默认 `M001`）
- **Response (`200 OK`)**:
  ```json
  {
    "member_code": "M001",
    "name": "林先生",
    "tier": "黑金会员",
    "points": 2480,
    "balance": 360.0,
    "coupons_count": 2,
    "ai_recommendation": "根据您的黑金口味偏好，推荐“招牌鲜切肥牛锅 + 冰摇柚子气泡茶”双人套餐。"
  }
  ```

### 5.3 `POST /api/v1/c-client/orders`
- **Request**:
  ```json
  {
    "store_code": "S001",
    "table_no": "A12",
    "member_code": "M001",
    "use_coupon": true,
    "items": [
      { "dish_code": "D001", "quantity": 2 },
      { "dish_code": "D003", "quantity": 1 }
    ]
  }
  ```
- **Response (`201 Created` / `200 OK`)**:
  ```json
  {
    "order_no": "ORD-20261212-0001",
    "store_code": "S001",
    "store_name": "上海静安旗舰店",
    "gross_amount": 218.0,
    "discount_amount": 15.0,
    "paid_amount": 203.0,
    "points_earned": 203,
    "updated_member": {
      "member_code": "M001",
      "name": "林先生",
      "tier": "黑金会员",
      "points": 2683,
      "balance": 157.0,
      "coupons_count": 1
    },
    "inventory_deductions": [
      { "ingredient_code": "ING001", "ingredient_name": "谷饲肥牛", "deducted_kg": 0.6, "remaining_kg": 7.9 }
    ],
    "cache_invalidated": true
  }
  ```

---

## 6. 钉钉 & 飞书机器人预留接入层

- `GET /api/v1/integrations/status`：返回钉钉与飞书配置状态、Webhook URL 模板、签名算法说明、需要填入的 `.env` 键名。
- `POST /api/v1/integrations/dingtalk/webhook`：支持钉钉 `timestamp` + `sign`（HmacSHA256）校验，复用 LangGraph + MCP 返回标准钉钉 ActionCard JSON。
- `POST /api/v1/integrations/feishu/events`：支持飞书 `url_verification` challenge 回应及事件消息路由至 LangGraph，返回标准飞书交互卡片 JSON。
- `POST /api/v1/integrations/mock-im/send`（需 JWT）：入参 `{"channel": "dingtalk"|"feishu", "message": "..."}`，经同一适配层调用 LangGraph 并返回平台卡片 JSON 供前端实时预览。
