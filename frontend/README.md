# 餐饮智脑 AI 前端

React 19 / Vite / TypeScript / Tailwind CSS 3 / Apache ECharts / Lucide React。

```powershell
cd frontend
npm install
npm run dev
```

开发地址为 http://127.0.0.1:5173，`/api` 代理到 http://127.0.0.1:8000。首次进入以门店店长登录；右上方角色选择器会重新签发 JWT 并读取 `/auth/me`。JWT 仅存于当前标签页的 sessionStorage。后台未启动时会显示真实错误，可重新连接或打开无需 JWT 的 C 端页面。

页面支持 hash 地址：`#assistant`、`#dashboard`、`#alerts`、`#client`。权限抽屉只呈现后端返回的上下文、工具与 Resources。C 端的结算、优惠与库存变化均使用真实接口结果，无模拟经营数据。

```powershell
npx tsc --noEmit
npm run build
node scripts/verify-stream.mjs
```

SSE 验证覆盖 CRLF、多字节 UTF-8 分片、注释保活帧、`done` 后主动取消 reader、忽略后续 token、409 原始提示及提前 EOF。聊天使用 fetch POST，不自动重连。会话仅在首次发送时由后端建立；确认补货草案通过 `/chat/resume` 恢复。实际后端服务、MCP、MySQL、Redis 与 LLM 完整联调由集成环境完成。

生产构建通过 `Dockerfile` 的 Node 22 构建阶段复制到 `nginx:alpine`。`nginx.conf` 包含 SPA fallback 和 `/api` 代理，并关闭 SSE 缓冲；容器后端服务名为 `backend`。

目录：`src/App.tsx` 全局导航、角色登录、权限抽屉和 IM 接入；`src/Chat.tsx` 会话与 SSE/HITL；`src/Operations.tsx` 看板和损耗补货；`src/Client.tsx` 点餐与联动；`src/components.tsx` 图表、原生对话框和确认卡；`src/api.ts` HTTP/SSE；`src/types.ts` 契约类型；`src/styles.css` 双主题与响应式材质；`public/logo.png` 品牌图标。

菜品示意图片来自 Unsplash，已下载到 `public/` 并压缩至 360px：`photo-1547592180-85f173990554`、`photo-1562967914-608f82629710`、`photo-1544145945-f90425340c7e`。参考 `code.html` 的原图片地址返回登录页，故未使用；品牌 Logo 保留原始资产。
