# Parley Monorepo 架构

更新于 2026-12-02。项目使用 npm workspaces 管理前端包，后端采用 Python `src` layout + FastAPI；所有日常操作统一从仓库根目录的 `./parley` 进入，不依赖 `make`、`just` 或外部模板。

更细的请求生命周期、依赖规则和新功能落点见 [`ARCHITECTURE.md`](ARCHITECTURE.md)。

## 目录职责

```text
apps/api/                  Python 后端应用
  pyproject.toml           后端依赖与 parley-api 入口
  run.py                   本地直接启动 uvicorn 的辅助入口
  src/parley/
    main.py                create_app() / FastAPI lifespan
    api/                   路由、依赖、错误处理、中间件、SSE 适配
    schemas/               Pydantic v2 请求模型
    services/              业务用例与事务边界
    providers/             LLM、TTS、价格
    core/                  配置、上下文、安全、设置
    db/                    SQLite schema、迁移和连接
    content/               提示词、语法、连续剧、演示内容
    web/                   静态资源解析、ETag/gzip、开发刷新
  tests/                   Pytest + TestClient 回归测试
apps/web/                  React 19 + Vite 前端
  src/pages/               页面级功能
  src/components/          Parley 专用组件
                           图表统一通过 EChart.jsx 使用 ECharts 6.1
  dist/                    生产构建产物，不提交
packages/ui/               跨页面 UI 组件与前端基础 hooks
packages/theme/            主题预设、CSS 变量与 AI 自定义主题
tools/                     ./parley 的编排、测试、诊断与打包
data/                      本机账户与练习数据，不进入发布包
docs/                      架构与产品文档
```

前端依赖方向为 `apps/web -> packages/ui|theme`。后端不导入前端源码；生产运行时只读取 `apps/web/dist`。

## 开发命令

```sh
npm install                    # 首次安装前端工作区依赖
./parley setup                 # 创建 apps/api/.venv 并安装后端依赖
./parley dev                   # API 8780 + Vite 5173
./parley dev api               # 只启动后端，Python 改动自动重启
./parley dev web               # 只启动前端，代理到 8780
./parley dev web --with-api    # 只开发前端，同时拉起后端
./parley build                 # 构建 apps/web/dist
./parley test                  # 构建 + 全部测试
./parley test api              # 只跑 Pytest
./parley start                 # 生产模式，8780 托管 dist
./parley package               # 构建、测试并生成干净 ZIP
./parley doctor                # 检查环境、依赖和端口
./parley clean --deps --api-deps
```

前后端可独立启动。`./parley dev web` 只负责 Vite，`/api` 代理到 `PARLEY_API_PORT`；后端未启动时前端仍可打开并调试界面。

## 热更新

| 修改位置 | 运行时行为 |
| --- | --- |
| `apps/web/src`、`packages/ui`、`packages/theme` | Vite HMR，通常保留页面状态 |
| `apps/api/src/parley/**.py` | Uvicorn `--reload` 自动重启 |
| `apps/web/index.html` | Vite 整页刷新 |
| 生产模式 | 需要重新 `./parley build` 并重启 `./parley start` |

`tools/dev.py` 让 API 与 Vite 各自运行在独立进程组中；终止开发命令时会整组回收，避免残留监听端口。

## 扩展方式

- 新增页面：放在 `apps/web/src/pages/`，在 `apps/web/src/main.jsx` 注册路由和导航。
- 新增通用组件：优先放 `packages/ui/src/`，通过 `@parley/ui` 导入。
- 新增主题：修改 `packages/theme/src/index.js` 的预设与 CSS 变量映射，再在 `apps/web/src/styles.css` 补对应变量。
- 新增接口：在 `api/routes/` 增薄路由，在 `schemas/` 定义请求模型，业务逻辑放 `services/`。
- 新增模型或语音服务：实现 `providers/` 适配，不要把 HTTP 调用写进路由。
- 新增 Python 依赖：写进 `apps/api/pyproject.toml`，再运行 `./parley setup`。
- 新增工作区包：放进 `packages/<name>/`，根 `package.json` 的 `packages/*` 会自动纳入。

## 构建与发布

`./parley build` 固定生成：

```text
apps/web/dist/index.html
apps/web/dist/app.js
apps/web/dist/app.css
apps/web/dist/favicon.svg
apps/web/dist/fonts/*.woff
apps/web/dist/assets/*.js
```

页面入口保持固定的 `app.js`，各页面、语法模块和依赖按路由拆成 `assets/*.js` 懒加载；`vendor-react`、`vendor-motion`、`vendor-ui`、`vendor-icons` 分开缓存。首屏只加载壳层和当前页面。

`./parley package` 会先构建并跑测试，再生成 `dist/parley-YYYY-MM-DD.zip`。发布包不包含 `data/`、`node_modules/`、`apps/api/.venv`、`__pycache__`、`.pytest_cache` 和根目录构建缓存，包含已构建前端、后端源码、测试、文档和启动入口。

## 运行配置

| 变量 | 默认值 | 作用 |
| --- | --- | --- |
| `PARLEY_PORT` | `8780` | 生产与后端默认端口 |
| `PARLEY_API_PORT` | `8780` | 开发编排和 Vite 代理目标 |
| `PARLEY_WEB_PORT` | `5173` | Vite 开发端口 |
| `PARLEY_DATA_DIR` | `data/` | 账户与练习数据 |
| `PARLEY_DB` | `data/parley.sqlite3` | 全局数据库覆盖 |
| `PARLEY_STATIC_DIR` | `apps/web/dist` | 生产静态文件目录 |
| `PARLEY_DEV` | 未设置 | `1` 时开放 `/__dev/events` 并注入刷新脚本 |
