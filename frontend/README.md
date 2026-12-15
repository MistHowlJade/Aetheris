# Aetheris 前端

React 19 + TypeScript + Vite 6 + Tailwind CSS v4，Liquid Glass 毛玻璃界面，深浅双主题。

## 开发与构建

```bash
npm install
npm run dev     # 开发服务器 :5173，/api 代理到 127.0.0.1:8765
npm run build   # tsc 类型检查 + 构建到 dist/
```

`dist/` 随仓库发布，由本地 Python 服务同源托管静态文件；`node_modules/` 不入库（见 `.gitignore`）。
构建产物使用相对路径（`base: './'`），可挂在任意路径下。

## 与后端的约定

- API 同源调用，路径见 `src/api.ts` 与各页面；响应为 JSON，错误格式 `{ error: { code, message } }`。
- 鉴权：页面 URL 带 `?token=xxx` 时前端存入 `sessionStorage` 并从地址栏移除；之后每个请求带请求头 `X-Aetheris-Token`，SSE 用 `GET /api/events?token=xxx`。
- SSE 事件：`{ type, task_id, label, percent(0-100), detail, status }`，`status` 取 `running/done/error/cancelled`；字段命名有宽容归一化（见 `src/hooks.tsx` 的 `normalizeTask`），但请尽量按此格式发。
- 前端对列表响应做宽容处理：直接数组或 `{ items/versions/instances/...: [] }` 均可；字段名优先用契约名（`id/name/version/type/enabled/size` 等）。
- 截图图片：`/api/screenshots` 每项给 `url` 优先；只有 `name` 时前端按 `/api/screenshots/<name>` 取图。
- 主页公告：`GET /api/config` 的 `announcement` 字段，有值才显示。
- 账户：`GET /api/accounts` 可返回数组或 `{ accounts: [], current: {...} }`；Microsoft 登录 `POST /api/accounts/login/microsoft` 返回 `{ device_code, user_code, verification_uri }`，前端每 3 秒轮询 `GET /api/accounts/login/status?device_code=...`，`status` 为 `done/success` 视为完成。
- 契约外但前端已预留调用（后端未实现时前端会友好报错，不影响其他功能）：`POST /api/content/install {kind, project, source}`（Modrinth 添加 Mod/资源包/光影）、`POST /api/accounts {name, type:'offline'}`（离线账户）、数据包开关/删除走 `POST /api/content/toggle|delete` 并带 `kind:'datapacks', world`、加入服务器/局域网走 `POST /api/launch {server: 地址}`、整合包安装走 `POST /api/instances {name, modpack: slug, source:'modrinth'}`。
- 任意端点失败时页面显示错误与重试按钮，不会白屏；后端未实现的端点可以先返回 404 + 上述错误格式。

## 结构

```
src/
  api.ts            API 客户端、token、字段归一化工具
  hooks.tsx         useApi、Toast、SSE 任务进度上下文
  nav.ts            页面 id 与导航上下文
  components/       Background（像素风景）、ui（玻璃组件库）
  pages/            Home / Launch / Content / Instances / Network / Settings
  index.css         设计系统：主题变量、毛玻璃材质、控件
```

主题偏好（跟随系统/浅色/深色）存 `localStorage` 的 `aetheris-theme`。
