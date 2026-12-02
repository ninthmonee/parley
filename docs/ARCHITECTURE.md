# Parley 后端架构

更新于 2026-12-02（含版本化迁移、WAL、全文搜索与分层检查）。本文件描述 FastAPI 迁移后的企业级后端边界、请求生命周期和扩展规则。

## 设计目标

- 单机优先：默认只监听 `127.0.0.1`，数据和密钥留在本机。
- 清晰分层：HTTP 适配、请求校验、业务用例、外部服务、存储互不混杂。
- 可独立开发：前端 Vite 与后端 Uvicorn 可分别启动，也支持一起热更新。
- 可演进：新增路由、模型服务、语音服务和工作区包不需要改启动脚本。
- 可验证：关键流程由 Pytest + FastAPI `TestClient` 覆盖，不依赖真实外网模型。

## 技术选型

| 领域 | 选型 | 原因 |
| --- | --- | --- |
| HTTP | FastAPI + Uvicorn | 类型化请求模型、OpenAPI、SSE 与依赖注入 |
| 校验 | Pydantic v2 | 路由层输入校验与结构化错误 |
| 存储 | SQLite | 单机零运维；每个账户独立数据库 |
| 测试 | Pytest + TestClient | 同进程验证 HTTP、流式响应和账户隔离 |
| 前端 | React 19 + Vite | 页面内 HMR，独立开发与构建 |
| 图表 | ECharts 6.1（按需模块） | 统一主题跟随、响应式缩放和可访问的交互提示 |
| 编排 | 自定义 `./parley` | 统一安装、开发、测试、诊断和打包 |

## 目录与依赖方向

```text
api/routes  ->  schemas
     |
     v
  services  ->  providers / content
     |
     v
    core  ->  db / web
```

规则：

- `api/routes` 只处理 HTTP 参数、状态码、Cookie、SSE 和响应转换。
- `schemas` 只描述请求体，不放业务逻辑。
- `services` 是业务用例层，负责事务、权限后的数据访问和外部服务编排。路由需要数据库时只调用 `services/usecases.py`，每个用例自己开一个事务；领域模块（`catalog`、`review`、`stats` 等）的函数接收已打开的 `db`，便于在同一事务里组合。
- `providers` 封装 LLM、TTS、价格等外部能力，路由不得直接发 HTTP 请求。
- `core` 提供配置、用户上下文、安全和设置；不得依赖 `api`、`services`、`db`。下层需要在重设数据目录时清缓存，就用 `config.on_reconfigure` 注册回调。
- `db` 只负责连接、schema、迁移和事务，不包含产品流程。
- `providers` 的异常继承 `core.errors.UpstreamError`，`api/errors.py` 统一转成 502，路由不需要认识具体服务商。

这些规则由 `tests/test_architecture.py` 自动检查：违反依赖方向、或在 `api/` 里打开数据库连接，测试就会失败。
- `web` 只负责静态资源与开发刷新，不参与 API 业务。

### 为什么保留 `src/parley` 这一层

`apps/api/src` 与 `apps/api/tests`、`.venv`、`pyproject.toml` 分离，是 Python 的标准 `src` layout；`parley` 是可导入包名，入口稳定为 `parley.main:app`。如果直接使用 `src/main.py`、`src/services/`，这些顶层模块容易与第三方包或后续新增目录重名，打包时也不容易精确收集源码。因此这里的两层分别承担“源码根”和“包根”，并不是重复嵌套。

## 请求生命周期

1. `LocalOnlyMiddleware` 拒绝非本机 Host/Origin，并限制超大请求体。
2. FastAPI 匹配 `api/router.py` 中的路由。静态与 SPA fallback 始终最后挂载。
3. `Depends(require_user)` 读取 `parley_session` Cookie，查询账户并调用 `set_user()`。
4. `contextvars` 把当前账户传给同步服务；SQLite、设置和用量都按该账户路由到 `data/users/<id>/`。账户数据库在第一次 `connect()` 时创建或升级（见下文“数据库迁移”）。
5. 路由调用 `services`。模型与语音用量通过上下文中的 usage sink 自动归属到当前请求和相关对话。
6. 依赖生成器的 `finally` 恢复上一个用户上下文，避免线程池复用时串账户。

流式接口 `/api/conversations/{id}/say` 会复制当前上下文到独立事件生成器；即使响应迭代发生在其他线程，用户数据库和用量归属仍然正确。客户端断开或模型失败时，未完成的用户消息会回滚，不留下孤儿轮次。

## 数据库迁移

每个账户库的结构由 `db/migrations.py` 管理，`PRAGMA user_version` 记录已经执行到第几步：

- 迁移按编号顺序执行，每一步在自己的事务里完成；失败会整体回滚，数据库停在上一个版本，不会半迁移。
- 第 1 步 `baseline` 接管版本化之前的所有旧库：建缺失的表、补缺失的列，然后记为版本 1。
- 第 2 步 `items_search` 为笔记本建立 FTS5 全文索引（见下文“笔记本搜索”）。
- **已经发布的迁移不能修改**；要改结构就追加下一步，数据转换也写在迁移里，不要写在请求处理代码中。
- 由更新版本 Parley 写过的库（版本号大于当前代码的 `LATEST`）不会被改动。

所有数据库运行在 WAL 模式：读不再等待写（例如后台生成场景写库时页面照常读取），`synchronous=NORMAL` 在 WAL 下仍然崩溃安全。备份恢复替换文件前会先做 checkpoint，并删除旧的 `-wal`/`-shm` 文件，避免新旧数据混读。

## 笔记本搜索

`items_fts` 是 trigram 分词的 FTS5 表，由触发器随 `items` 的新增、修改、删除同步：

- 只索引条目 JSON 里的文字内容和错误类型，不索引 JSON 键名，所以搜 `headword` 这类字段名不会命中全部条目；中文也按解码后的文字匹配。
- 3 个字符及以上走全文索引；更短的查询（大部分两字中文词）在同一份索引文字上做 LIKE 匹配；`%`、`_` 会被转义，不再当通配符。
- SQLite 不支持 FTS5 trigram 时迁移会跳过建表，搜索自动退回原来的 LIKE 扫描。

## 评分校准

复盘分数不是直接信任模型输出：

- 提示词定义统一的 0–29 / 30–49 / 50–64 / 65–79 / 80–89 / 90–100 分档，并要求模型给出四项 `score_evidence` 和 1–5 的 `score_confidence`。
- `prompts.clean_debrief` 会结合本轮学习者轮数、词数、纠错数量、升级建议、语气问题和完成标准比例，对任务、语法、地道度和语气分做确定性上下限约束。
- “目标未达成”不可能得到高任务分；声称达成但完成标准不足三分之二会压在 70 以下；零纠错且至少三轮时语法有最低分，纠错密度过高则有上限。
- 每次复盘保存 `score_meta`，包括 rubric 版本、信号、证据和所有校准动作，前端可展开查看。

这样同类表现在不同模型、不同场次下更可比，挑战解锁也建立在更稳定的任务分上。

## 上下文预算

角色对话、提示和复盘都通过 `services/context_budget.py` 控制 token：

- 最近原文优先保留；单条消息过长会截断到安全长度。
- 超预算的较早轮次合并为滚动摘要，写入 `conversations.summary` 和 `summary_upto`，下次直接复用，不重复总结。
- 摘要使用分析模型，记录为 `context_summary` 用量；摘要失败时降级为只保留最近原文，不阻断对话。
- 角色对话把摘要注入角色系统提示；复盘把摘要放在转写前；重练复盘也会压缩上一次对话。

## 复习调度

复习是可离线、可重复的本地流程，不依赖模型：

- `items.entry_type` 把收藏内容分成 `word` 和 `sentence`；查询、到期计数和前端筛选都以该字段为准。
- 旧数据在迁移时按内容推断类型，之后新增条目自动写入明确类型。
- 复习代码在 `services/review/` 包里按职责拆分：`matching`（文本归一化与比对）、`cards`（题型与提示）、`fsrs`（排程）、`queue`（每日上限与到期队列）、`notebook`（收藏、补齐、去重）、`checking`（判分）；`from parley.services import review` 的用法不变。统计同理拆在 `services/stats/`（`overview`、`trends`、`transfer`、`practice_calendar`）。
- `review.check` 只做确定性对比：先把缩写、英式拼写和常见口语写法归一化，再让单词走编辑距离、句子走 token 覆盖/漏词/多词/SequenceMatcher 阈值判分。
- 错句按 `stage` 推进：`0` 改错（原错句 → 正确句），`1` 中译英（中文提示 → 新句子），`2+` 从遮词补全、情境输出和口头输出中随机选择；缺少中文提示时自动跳过第二阶段。每阶段都可以带一组 `practice.answers` 作为可接受表达。
- 没有中文提示的句子使用遮词补全，遮住一个实词，避免直接暴露参考原文。
- 评分使用 FSRS v5 的 `again / hard / good / easy` 四档，保存 stability、difficulty、reps、lapses 和 state；`again` 约 10 分钟后到期，其余间隔随历史表现增长。
- 连续 lapse 达到 8 次的卡片会写入 `suspended=1`，从到期队列中移除；用户在笔记本里恢复后清除暂停并重新排期。
- 复习判分和排程不写 `usage_events`，因此不会产生模型费用。

## 后台生成任务

场景生成是耗时请求，任务状态独立于 HTTP 连接：

- `generation_jobs` 保存任务 id、账户、状态、阶段、进度、消息、错误和结果。
- 前端通过 `/api/jobs/active` 恢复未完成任务并轮询阶段进度，离开页面不会丢任务。
- 任务产生的模型用量带 `job_id`，可以归入“后台生成”成本。
- 进程启动时 `recover_generation_jobs` 会把遗留的 running 任务标记为中断；当前只保证状态一致，不支持从中断处继续生成。

## 用量和成本

`usage_events` 是唯一的调用账本，写入时完成归属和定价：

- 每条记录区分 `llm` / `tts`，保存 provider、model、token、字符、任务、对话和后台任务 id。
- 汇总使用 SQL 聚合，不再把全部记录读进内存；文本和语音成本分开统计。
- 没有价格表的调用保持 `priced=0`，前端显示“未定价”，不会伪装成零成本。
- 语音缓存命中时不重复记账；后台生成和上下文摘要也使用同一套归属逻辑。
- 每条记录带 `request_id`（迁移 v3），能从一次失败的请求查到它发出的全部模型和语音调用。

### 超出预算后停止

`core.errors.SpendGuard` 是服务商层的“调用前检查”挂钩：服务商不能依赖 services，所以由 `services/usage.py` 在导入时把 `budget_refusal` 装进去。开启 `budget_hard_stop` 后，每次真正调用付费模型（`llm.complete` / `llm.stream`）或语音（`tts.synthesize`）前都会查今日和本月已定价花费，超出就抛 `LLMBudgetExceeded` / `TTSBudgetExceeded`（HTTP 402，`code=budget_exceeded`，流式对话里是 `error` 事件并撤回本轮发言）。demo 模型、浏览器朗读和语音缓存命中不经过检查；未定价的调用不计入花费，因此不会因自定义模型而误停。

## 请求追踪与日志

`RequestContextMiddleware` 是最外层中间件：

- 每个请求生成 16 位 ID（客户端传来的合法 `X-Request-ID` 会沿用），通过 contextvars 传到线程池和流式生成器，写进响应头 `X-Request-ID`。
- 每个 `/api/` 请求记一行 `parley` 日志：`request id=… method=GET path=/api/today status=200 ms=91.2`。查询参数不写入日志，避免记录搜索词等个人内容；uvicorn 自带的访问日志已关闭，避免重复。日志级别用 `PARLEY_LOG_LEVEL` 调整。
- 未预料的异常会记录完整堆栈，并返回 JSON 500：`{"error": "服务器出错了，请稍后再试（编号 …）", "request_id": "…"}`；前端遇到 5xx 会把编号显示出来，便于对照日志。
- 用量记账失败不再静默吞掉，而是写一条带请求 ID 的错误日志。

## 性能基准

`tools/benchmark.py` 用 demo 模型走几场真实对话，再把数据按日期复制出约两年的练习记录，然后逐个请求页面接口、报告中位数和最大耗时；不会碰 `data/`。改动统计、复习或今日页之后先跑一遍：

```sh
apps/api/.venv/bin/python tools/benchmark.py /tmp/parley-bench
```

2026-12-02 的基线（约 1900 场对话、1.3 万条发言、7500 条笔记、1.5 万次复习）：今日页 91 ms、进步页 114 ms、复习页 32 ms、笔记本 10 ms，其余页面接口都在 60 ms 以内。

- 表达复用、错误复发原先是“表达 × 发言”“复习 × 错误”的两两比对，现在用倒排索引和按时间排序的二分查找；`tests/test_performance.py` 用最朴素的定义做随机对照，保证结果不变。
- 今日页只计算连续天数（`stats.practice_streak`），不再调用整页统计。
- 复习卡只带一份排程预览（`item.preview`），进步页只返回最近 20 场（另附 `sessions_total`）。

## 反馈一致性

即时纠错（`check`，对话中逐句）和复盘（`debrief`，结束后整场）是两次模型调用。为了不让学习者看到互相矛盾的判断：

- 复盘提示词里的对话记录带着每句当时显示的即时纠错结果，并要求保持一致；学习者申诉过的纠错（`items.data.disputed`）也会作为“不要再这样纠正”传给即时纠错和复盘。
- `services/conversations.reconcile_with_live` 在模型返回后做确定性合并：按原文把每条纠错定位到真实轮次；复盘遗漏的即时纠错补进来（`source='live'`）；复盘在即时纠错判为没问题的句子上新增的纠错标 `revises_live`。只标为“不够地道”的即时提示不会变成语法纠错。
- 复盘还会生成最多 2 道听力理解题（`listening`），`prompts._listening` 会丢弃引用了对方没说过的话、或答案越界的题目。

## 语音识别

默认用浏览器自带的 Web Speech API。设置 `asr_provider` 为 `siliconflow` / `openai` / `custom` 后，对话页改用 `useServerDictation`：每句话由 `useVoiceRecorder` 录下，说完后 `POST /api/asr`，服务端经 `providers/asr.py` 调用 OpenAI 兼容的 `/audio/transcriptions`（multipart 上传 `file` 和 `model`）。好处是国内网络可用、保留说错的原话；代价是没有边说边出字的实时文本。识别调用记为 `task='asr'` 的用量，也受“超出预算后停止”约束。key 与模型、语音一样按服务地址分开保存，也可用 `PARLEY_ASR_API_KEY` 注入。

## 录音保留

录音只存在本机（`data/users/<id>/speech/`）。设置项 `recording_retention_days`（0 / 7 / 30 / 90 / 365）决定保留多久，启动时对所有账户、保存新录音时对当前账户清理过期文件。删除（单条、清空或过期）只移除音频文件并清空 `audio_path`，语速、停顿等统计保留给趋势图用。

## 引导与主题

- 首次引导在真实页面元素上高亮，按目标位置计算遮罩和卡片位置，高亮区域外扩留出空隙；不再用弹窗承载操作。
- 主题变量由 `packages/theme` 统一提供，对话页与其他页面共用同一套 CSS 变量，避免暗色对话页和亮色主页面割裂。
- AI 自定义主题仍走设置接口，生成结果与预设主题使用同一套变量契约。

## 数据边界

```text
data/
  accounts.sqlite3              账户、密码哈希、登录会话
  config.json                   所有账户共享的模型/语音配置与按域名保存的 key
  users/<id>/parley.sqlite3     该账户的场景、对话、复盘、复习、语法、连续剧和用量
  users/<id>/settings.json      该账户的个人设置
```

- 密码只保存加盐哈希；会话 Cookie 为 `HttpOnly; SameSite=Strict`。
- 每个账户使用独立数据库，跨账户访问对话或条目会返回 404。
- 自动复盘的条目带 `origin='debrief'`；用户收藏后改为 `origin='user'`。
- 重新复盘只清理“自动生成、未收藏、未复习”的条目，并按原文去重，避免数据丢失或重复。

## 错误模型

| 场景 | 状态码 | 响应 |
| --- | --- | --- |
| 未登录 | 401 | `{"error":"请先登录","auth":true}` |
| 业务校验失败 | 400/409 | `{"error":"..."}` |
| Pydantic 校验失败 | 400/422 | `{"error":"字段: 原因","detail":[...]}` |
| 模型服务失败 | 502 | `{"error":"..."}` |
| 不存在或跨账户资源 | 404 | `{"error":"..."}` |

路由和服务层统一抛出 `ApiError`；`LLMError` 与请求校验错误在 `api/errors.py` 中集中转换。

## 扩展指南

### 新增一个 API

1. 在 `schemas/` 定义请求模型。
2. 在 `services/` 实现业务函数，保持可被测试直接调用；需要数据库事务的入口加在 `services/usecases.py`。
3. 在 `api/routes/` 添加薄路由并声明 `Depends(require_user)`；路由里不要 `connect()`，也不要导入 `db`、`providers`。
4. 在 `api/router.py` 注册；静态路由必须保持最后。
5. 在 `apps/api/tests/` 用 `TestClient` 覆盖成功、失败和账户隔离。
6. 前端调用新接口后，`tests/test_web_contract.py` 会核对前端代码里每个 `/api/...` 地址（以及经 `api()` 发出的请求方法）都在 OpenAPI 里存在。

### 修改数据库结构

在 `db/migrations.py` 末尾追加 `mNNN_xxx(db)` 并加入 `MIGRATIONS`，不要改已有的步骤。用 `tests/test_architecture.py` 里的旧库用例验证老数据能升级。

### 新增模型或语音服务

在 `providers/` 增加适配器和预设，不要改动路由。需要计费时在调用处使用 `llm.capture_usage` 或 TTS 用量事件，让 `services/usage.py` 统一记账。

### 新增前端页面

页面放 `apps/web/src/pages/`，路由和导航在 `apps/web/src/main.jsx` 注册；可复用组件优先放到 `packages/ui`。

## 开发与生产

```sh
./parley setup
./parley dev              # API + Vite 热更新
./parley dev api          # 只开发后端
./parley dev web          # 只开发前端
./parley test             # 构建 + Pytest
./parley build            # 生成 apps/web/dist
./parley start            # Uvicorn 托管构建产物
./parley package          # 生成干净 ZIP
```

后端 OpenAPI 文档在 `http://127.0.0.1:8780/api/docs`。生产模式由 FastAPI 直接托管 `apps/web/dist`，未知的 `/api/*` 始终返回 JSON 404，不会被 SPA fallback 吞掉。

## 密钥与本机数据

- 启动时把 `data/` 目录权限设为 700，配置文件写入后为 600，同一台电脑上的其他系统用户读不到练习记录、录音和密钥。
- 设置了环境变量 `PARLEY_API_KEY` / `PARLEY_TTS_API_KEY` 时，模型和语音调用使用环境变量里的 key，并且**不会写入磁盘**；设置页显示 `*_from_env`。这样 key 可以放在密码管理器或 shell 配置里，而不是 `data/config.json`。
- 同步路由跑在 AnyIO 线程池里，模型和语音调用可能占用一个线程几十秒，因此启动时把线程池上限从默认 40 调到 100。

## 已知取舍

- SQLite 适合单机与低并发；多实例部署需要改为 PostgreSQL，并把会话和锁移出进程内。
- 账户共享模型与语音 key，个人练习数据隔离；这符合本机多账户场景，但不适合公网 SaaS。
- 服务层仍是同步代码 + 线程池，没有改成全异步；对单机足够，多人同时使用需要改为异步 HTTP 客户端。
- 还没有接入 macOS 钥匙串；没设环境变量时 key 仍保存在权限为 600 的 `data/config.json`。
- 前端没有浏览器级端到端测试，目前由生产构建和接口契约测试兜底。
- 真正发音评估、同义词/可接受答案识别和生成任务断点续跑仍是后续能力，不在本次范围内。
