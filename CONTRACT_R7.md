# CONTRACT_R7.md — Round 7 三路 Git Worktree 并行开发接口契约

本文件冻结 Round 7 三个并行 Git Worktree（`wt-auth`、`wt-org-admin`、`wt-store-map`）的独占文件边界与接口契约。每个 Worktree 严禁修改其他 Worktree 的文件，也不修改 `backend/app/main.py` 和 `frontend/src/App.tsx`（由 Commander 合并三分支后统一接线）。

---

## 角色职责划分
- `store_manager`（门店店长）：仅查本店数据、发起补货申请。
- `region_manager`（区域运营经理）：查名下管辖门店、多店对比、审批补货。
- `hq_director`（总部经营分析总监）：全局经营看板 + **全国店铺地图** + **门店扩店与旗下员工人事权限管理**。
- `system_admin`（系统管理员）：**系统运行情况监控**（服务健康探活、缓存刷新、用户账号启停、全站操作审计日志）。

---

## Worktree 1 (`wt-auth`) — 账号密码 + 手机验证码登录与注册
**独占修改/新增文件**：`backend/app/services/sms_service.py`、`backend/app/api/auth.py`、`frontend/src/AuthPage.tsx`、`tests/test_auth_and_sms.py`

### 后端接口（前缀 `/api/v1/auth`）
1. `POST /api/v1/auth/login`（账号密码登录）：
   - Request: `{"identifier": "用户名或手机号", "password": "..."}`
   - 查数据库 `users` 表（匹配 `username == identifier` 或 `phone == identifier`），验证 `is_active == True` 且 `verify_password(password, user.password_hash)`；失败返回 `401`（账号停用返回 `403`）。写入 `AuditLog(action="user_login")` 并返回 `{access_token, token_type: "bearer", user}`。
2. `POST /api/v1/auth/sms/send`（发送手机验证码）：
   - Request: `{"phone": "13800138001", "purpose": "login" | "register"}`
   - 校验 11 位大陆手机号；使用 Redis key `sms:rate:{phone}` 做 60 秒防刷频控（重复请求返回 `429`）；生成 6 位数字验证码写入 Redis `sms:otp:{purpose}:{phone}`（TTL 300s，测试/无 Redis 时带进程内 TTL fallback）。
   - Response: `{"sent": true, "expires_in": 300, "cooldown_seconds": 60, "dev_code": "123456" | null}`（仅当 `SMS_DEV_ECHO=true` 返回 `dev_code`）。
3. `POST /api/v1/auth/login/sms`（手机验证码登录）：
   - Request: `{"phone": "13800138001", "code": "123456"}`
   - 校验 Redis 验证码（校验成功后立即删除防重放），查 `users.phone == phone` 且 `is_active == True`，写审计日志并签发 JWT。
4. `POST /api/v1/auth/register`（账号密码 + 手机验证码注册）：
   - Request: `{"username": "...", "password": "...", "phone": "...", "code": "123456", "display_name": "..."}`
   - 校验密码 >= 6 位、验证码正确、username 与 phone 未冲突；创建新 `UserAccount`（默认 `role="store_manager"`、`store_code="UNASSIGNED"`、`region_code="EAST"`、`title="待分配门店 · 见习店长"`，方便总监在组织管理页为其分配门店或提拔！）；写审计日志并签发 JWT。
5. 保持原有 `POST /api/v1/auth/demo-login`（现支持 4 角色含 `system_admin`，且优先读取数据库中最新 `UserAccount` 的角色/门店信息！）与 `GET /api/v1/auth/me` 完全兼容！

### 前端组件导出（`frontend/src/AuthPage.tsx`）
- 导出组件 `AuthPage({ initialAdminMode, dark, onToggleDark, onAuthenticated }: { initialAdminMode?: boolean; dark: boolean; onToggleDark: () => void; onAuthenticated: (token: string, user: User) => Promise<void> | void })`
- 暖瓷赤陶毛玻璃风格登录/注册页，含 3 个 Tab（账号密码登录 / 手机验证码登录 / 注册新账号），本地开发模式发送验证码后在安全提示条回显 6 位验证码方便直接填入；底部提供「演示账号快捷登录（4 角色）」方便体验；`initialAdminMode=true` 时（`/admin` 入口）高亮管理员运维入口提示。

---

## Worktree 2 (`wt-org-admin`) — 总监门店与人事管理 + 系统管理员运行监控
**独占修改/新增文件**：`backend/app/api/org_admin.py`、`backend/app/api/sys_monitor.py`、`frontend/src/OrgAdminView.tsx`、`frontend/src/SysAdminView.tsx`、`tests/test_org_and_sysadmin.py`

### A. 总监门店与人事管理（`backend/app/api/org_admin.py`，前缀 `/api/v1/org`，严格仅 `hq_director` 可访问，其他角色含 `system_admin` 返回 `403`）
1. `GET /api/v1/org/overview`：返回 `{"regions": [...], "stores": OrgStoreItem[], "staff": OrgStaffItem[], "recent_audits": AuditLogItem[]}`。
2. `POST /api/v1/org/stores`（**扩店**）：
   - Request: `{"store_code": "S006", "store_name": "深圳南山万象城店", "region_code": "SOUTH", "region_name": "华南大区", "city": "深圳", "address": "...", "latitude": 22.5176, "longitude": 113.9430, "manager_user_id": "U004"?, "region_manager_user_id": "U002"?}`
   - 自动创建不存在的 `Region`、写入新 `Store`、为其初始化核心食材默认安全库存（`StoreInventory`）、若指定店长则更新店长 `store_code`/`region_code`/`title`、写 `AuditLog(action="store_create")`、刷新 Redis 预聚合缓存。
3. `POST /api/v1/org/stores/{store_code}/assign-manager`（**店铺移交给对应店长**）：
   - Request: `{"manager_user_id": "U004", "note": "..."}`
   - 校验目标员工存在且为在职账号，将 `Store.manager_user_id` 移交至新店长，同步更新新店长的 `role="store_manager"`、`store_code`、`region_code`、`title`（旧店长如无其他门店铺位则标记为 `UNASSIGNED`），写 `AuditLog(action="store_transfer_manager")`。
4. `POST /api/v1/org/staff/{user_id}/promote`（**把店长提拔为区域经理 / 调整职级**）：
   - Request: `{"target_role": "region_manager" | "store_manager", "region_code": "EAST", "assign_store_codes": ["S003", "S004"]?}`
   - 将目标员工角色升级为 `region_manager`（同步更新 `title`、`region_code`、`store_code=f"{region_code}_ALL"`），若指定了 `assign_store_codes`，自动将这些门店的 `region_manager_user_id` 归属至新晋升经理，若原为某店店长则清空原店的 `manager_user_id`（提示移交），写 `AuditLog(action="user_promote")`。
5. `POST /api/v1/org/managers/transfer-stores`（**去除某经理名下的门店并转移给新经理管理**）：
   - Request: `{"from_manager_user_id": "U002", "to_manager_user_id": "U008", "store_codes": ["S003", "S004"], "note": "..."}`
   - 校验 `from` 与 `to` 均为 `region_manager` 且 `store_codes` 归属于 `from_manager_user_id`；将这些门店的 `region_manager_user_id` 原子转移至 `to_manager_user_id`（同步更新门店 `region_code`/`region_name` 如跨区），写 `AuditLog(action="manager_reassign_stores")` 并失效缓存！

### B. 系统管理员运行监控（`backend/app/api/sys_monitor.py`，前缀 `/api/v1/admin`，严格仅 `system_admin` 可访问，其他角色返回 `403`）
1. `GET /api/v1/admin/health`：返回 `SystemHealthSnapshot`（真实异步探活 MySQL RW/RO、Redis 8、MCP Server `/health`、统计表规模与 Redis 缓存键、LLM/IM/SMS 配置状态，绝不泄露任何密钥！）。
2. `GET /api/v1/admin/audit-logs?limit=50`：返回 `{"items": AuditLogItem[]}`。
3. `GET /api/v1/admin/users`：返回全部系统账号列表（不含 `password_hash`）。
4. `POST /api/v1/admin/users/{user_id}/toggle-active`：启用/停用非自身账号（禁止停用当前管理员自己），写审计日志。
5. `POST /api/v1/admin/cache/refresh`：触发 `refresh_all_preaggregated_caches()` 并写审计日志返回结果。

### 前端组件导出
- `frontend/src/OrgAdminView.tsx`：导出 `OrgAdminView({ notify }: { notify: (s: string) => void })`（总监专属：扩店表单弹窗/卡片、门店列表与「移交店长」操作、员工列表与「提拔为区域经理」操作、「经理名下门店划转」双栏穿梭/勾选面板、组织变更审计记录）。
- `frontend/src/SysAdminView.tsx`：导出 `SysAdminView({ notify }: { notify: (s: string) => void })`（系统管理员专属：服务探活状态卡片、系统运行指标卡、一键刷新 Redis 预聚合缓存、全站账号启停管控表、实时审计日志流）。

---

## Worktree 3 (`wt-store-map`) — 总监「全国店铺经营地图」页面
**独占修改/新增文件**：`backend/app/api/store_map.py`、`frontend/src/chinaGeo.ts`、`frontend/src/StoreMapView.tsx`、`tests/test_store_map.py`

### 后端接口（`backend/app/api/store_map.py`，前缀 `/api/v1/map`，严格仅 `hq_director` 可访问，其他角色返回 `403`）
1. `GET /api/v1/map/stores?days=7`：
   - 返回 `StoreMapResponse`（全部门店经纬度、城市、地址、营业状态、负责店长、所属区域经理、周期营收、今日营收、订单量、客单价、损耗率、预警数、Top1 菜品、经营健康度分级）：
     - `critical`（高风险红 `#BA1A1A`）：`loss_rate_pct >= 6.0` 或 `alert_count >= 2`
     - `warning`（关注琥珀 `#D97706`）：`loss_rate_pct >= 4.0` 或 `alert_count == 1`
     - `healthy`（健康绿 `#15803D`）：其余正常经营门店

### 前端组件导出
- `frontend/src/chinaGeo.ts`：内置完整离线可用的标准中国省级轮廓 GeoJSON（支持 `echarts.registerMap("china", chinaGeoJson)`，零外部网络与 API Key 依赖！）。
- `frontend/src/StoreMapView.tsx`：导出 `StoreMapView({ dark, notify, onOpenStoreDashboard, onDiagnoseStore }: { dark: boolean; notify: (s: string) => void; onOpenStoreDashboard: (storeCode: string) => void; onDiagnoseStore: (prompt: string) => void })`
  - 左侧/主体：大尺寸交互式 Apache ECharts 中国地图（`geo` + `effectScatter` 呼吸涟漪高危红点 + `scatter` 绿/琥珀点位，按营收映射点位大小，支持缩放拖拽、健康度筛选芯片：全部 / 健康绿 / 预警琥珀 / 高风险红、周期切换 `近7天 / 近30天`）；
  - 右侧：选中门店经营档案卡（展示该店地理坐标、店长、所属经理、营收/客单价/损耗率/热销 Top1，提供「查看单店看板」与「一键 AI 诊断该店」跳转按钮）+ 全国门店健康度排行列表。
