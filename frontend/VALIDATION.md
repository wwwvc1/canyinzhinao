# Round 2 前端交付验证

全部创建与修改均在 `frontend/` 内。目录包含 Vite/React/TypeScript/Tailwind 配置、Dockerfile、关闭 SSE 缓冲的 Nginx 配置、`src/` 四个业务页面及共享组件、`public/` 品牌与菜品图片、`scripts/verify-stream.mjs`。

在 `frontend/` 执行：

```text
npm install
added 236 packages in 1m
退出码 0
```

安装提示 esbuild postinstall 未在 npm allowScripts 中预先登记，实际 Vite 开发与生产构建均成功。

```text
npx tsc --noEmit
无输出，退出码 0

npm run build
> culinary-brain-workbench@1.0.0 build
> tsc --noEmit && vite build
vite v6.4.6 building for production...
✓ 2421 modules transformed.
dist/index.html                     1.12 kB │ gzip:   0.60 kB
dist/assets/index-CaeFuytV.css     35.01 kB │ gzip:   8.22 kB
dist/assets/markdown-Donq0Jt8.js  177.06 kB │ gzip:  54.24 kB
dist/assets/index-Bzo8tnsH.js     271.05 kB │ gzip:  84.18 kB
dist/assets/charts-XUmVg8ce.js    562.95 kB │ gzip: 192.78 kB
✓ built in 5.48s
退出码 0
```

存在 Vite 的 500 kB 分包体积警告（ECharts chunk 562.95 kB），无 TypeScript 或打包错误。图表已按需注册 Bar/Line/Pie，而非导入 ECharts 全量运行时。

```text
node scripts/verify-stream.mjs
PASS: CRLF frames, fragmented UTF-8, comment heartbeat, explicit done, reader cancellation, no post-done tokens
PASS: HTTP 409 LOCK_CONFLICT preserves server message
PASS: premature EOF reports interrupted stream without reconnecting
退出码 0
```

开发服务验证：`npm run dev` 输出 `VITE v6.4.6 ready in 305 ms`；HTTP 访问首页与 `/logo.png` 均返回 200，Logo 1,689,476 bytes。Logo 与根目录资产 SHA256 均为 `52A4154D7FC6EB131A7C088723CC48F35EA73D363B41CD0481864A5D9AA77408`，顶栏和 C 端店铺栏均引用 `/logo.png`。

开发过程中首次 TypeScript 检查发现会话 ID 被推断为 UUID 模板字面量，已显式改为 `string` 后通过。一次开发命令从仓库根目录执行导致缺少 package.json，已改在 frontend 执行成功。原参考图片实际返回 Google 登录 HTML，已替换为经 Pillow 校验并压缩的本地菜品示意图片。

验证限制：`Test-NetConnection 127.0.0.1 -Port 8000` 返回 False，真实后端未运行，未宣称完成真实 LLM/MCP/MySQL/Redis 的全链路联调。CUA 浏览器服务返回 `The browser access host is unavailable`，因此未完成截图或浏览器视觉验收。完整集成需启动后端后验证三角色权限、真实 SSE/HITL、审批落库及 C 端下单对 B 端数据的影响。
