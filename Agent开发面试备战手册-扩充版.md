# Agent 开发岗 · 面试备战手册（前因后果深入版）

> 依据当前简历（`吉子逸的简历-agent开发-优化版.docx`）逐条整理，结合两份内部方案/学习文档（ERA 多模态技术方案、ERA Trace 学习笔记）。
> 每个知识点按统一链路讲：**【现状/背景】→【要解决的问题】→【方案与取舍】→【复述要点】→【小白术语】→【高频追问】**。
> 代码事实对照本地项目 `dataops-copilot`（FastAPI + LangGraph + Celery + PostgreSQL/pgvector + Redis + OTel）。
> **红线**：没做过的不要说成独立实现；被追问到细节时，按"参与 / 了解 / 学习项目"的真实层级回答。

---

## 0. 事实边界与学习方法

### 0.1 简历事实边界（面试前必须背熟）

| 简历条目 | 你的真实层级 | 可以说 | 不要说 |
| --- | --- | --- | --- |
| 字节实习 · Agent SDK 研发 | 参与 Python 上报 SDK / 采集工具 / 多模态上传的客户端侧研发 | "参与了 Trace-Span 模型、框架埋点、上报可靠性、多模态采集与引用改写部分" | "独立设计了整个 SDK"；不要把 Go SDK、Eino 适配、服务端存储、前端回显说成自己实现 |
| 字节实习 · Agent 评测 | 使用平台评估器做离线评测、Case 整理、失败归因 | "参与评测集建设与离线评测，按维度归类失败原因" | "开发了评估器 / 训练了评判模型" |
| 字节实习 · 质量保障 | 测试用例、自动化、缺陷跟进 | "30+ 需求、220+ 用例、百+缺陷（数字以简历为准）" | 把测试成果包装成研发成果 |
| DataOps Copilot | 个人学习项目，工程化实践 | "个人学习项目，按生产级后端 + Agent 架构搭建" | 说成线上生产系统 / 团队项目 |
| MySQL | 了解通用语法与设计 | "了解 MySQL 常用语法，主力库是 PostgreSQL" | "精通 MySQL 调优" |
| Node/TypeScript / 分片上传 / 服务端三表 / 前端 | 方案侧了解，未参与编码 | "了解平台方案设计" | 声称自己实现 |

### 0.2 哪些是"我参与的 SDK 侧"，哪些是"平台/方案侧"

面试讲 ERA 时主动把这两层分开，能显著降低被追问穿帮的风险：

- **SDK 客户端侧（你参与的范围）**：Span 数据模型字段、框架回调埋点、上报队列/批量/重试/退避、采集脱敏裁剪采样、Hook/CLI 归一、多模态的识别→去重→并发上传→引用改写。
- **平台 / 方案侧（你理解、未直接编码）**：服务端引用校验与元数据持久化、`media_object / trace_media_ref / trace_summary` 三表、Trace 列表/详情查询投影、媒体 resolve 短期 URL、前端懒加载与状态机、大文件分片上传协议、生命周期引用计数与 GC、Go/Eino/Java/Node 其他语言 SDK。
- 被问平台侧细节时的标准答法："这部分是服务端/前端同学负责的，我从 SDK 接入和方案文档侧理解它的契约：……"。

### 0.3 全局名词扫盲（先把基础词弄懂，后面不再展开）

- **LLM（大语言模型）**：理解和生成文字的模型，本身不访问数据库、不操作系统，靠"工具"扩展能力。
- **Agent（智能体）**：给 LLM 套上"自主决定下一步、调用工具、记住上下文"的程序；人给目标，它循环思考→调工具→看结果→再思考，直到给答案。
- **Prompt（提示词）**：喂给 LLM 的指令文本（问题、背景、可用工具说明、历史对话）。
- **Token**：模型处理文本的最小单位，计费、上下文长度、流式输出都按 Token 算。
- **Embedding（向量化）**：把文字转成向量，语义越近向量距离越近，是 RAG 语义检索基础。
- **Schema（结构定义）**：一个东西长什么样的约定——哪些字段、什么类型、是否必填；工具参数、LLM 结构化输出都靠它约束。
- **后端服务**：跑在服务器上、收请求、读写库、调内部能力的程序（项目里 FastAPI 就是）。
- **接口（API / 端点）**：后端对外的能力入口，调用方发 HTTP 请求、拿回 JSON 结果。
- **JSON**：通用数据文本格式（键值对、数组），接口、消息、埋点基本都用它。

---

## 1. 自我介绍（逐字稿）

### 1.1 一分钟版本（开场用）

> 面试官好，我是吉子逸，南京邮电大学计算机技术在读硕士，本科网络工程。求职方向是 **Python 后端 / Agent 应用研发**。
>
> 实习期间在字节跳动 Data 数据平台参与 Agent 运营分析平台的研发：一方面做 Agent 上报 SDK，封装 Trace-Span 模型和 LangGraph/LangChain、OpenAI、OTel 等框架埋点，负责上报队列、批量导出、失败重试、采集治理和多模态附件上传；另一方面参与 Agent 离线评测，做评测集整理、评估器配置和失败归因。
>
> 业余我独立做了一个数据任务故障诊断 Agent（DataOps Copilot）：用 LangGraph 搭 ReAct 编排，接本地工具和 MCP 工具，配 PostgreSQL Checkpoint 和人工审批；后端是 FastAPI + Celery + Redis，用 Outbox 保证消息一致性；RAG 走向量 + 关键词混合检索和 Rerank；并自研了分维度的规则评估器和 LLM 评判器，配套 370+ 测试用例和覆盖率门禁。
>
> 我对 Agent 的编排链路、工具调用可靠性、RAG 和评测闭环比较熟悉，希望能在 Agent 研发岗位上继续深入。

### 1.2 三分钟版本（面试官说"详细介绍一下自己"时）

在一分钟版本基础上补三段：

1. **实习细节**：SDK 覆盖 12 类执行 Span（agent/prompt/model/tool/retriever/skill/embedding 等），维护父子链路和跨服务 Context 传播；上报侧做了有界队列、批量打包、错误分类重试和退避，以及输入输出脱敏、payload 裁剪和采样；多模态侧支持 image/audio/video/file 附件，基于 sha256 去重缓存、有界并发和可取消重试完成上传与引用改写；采集脚本把 Hook 事件和标准输入 JSON 归一成统一 Span，失败本地落盘断点续传。
2. **项目架构**：一次用户请求从 API 进入，PostgreSQL 事务落任务和 Outbox，Celery Beat 分发，Redis 队列到 Worker，Worker 调 LangGraph Agent，Agent 做意图判断→模型决策→工具/审批节点→回传结果，全链路用 OTel 串联 Span。
3. **评测闭环**：评估维度分意图命中、工具选择、工具参数、证据引用、轨迹序列、答案质量；规则评估器做确定性比对，LLM 评判器做开放式答案打分，最后汇总成 Case 门禁和版本对比。

### 1.3 介绍项目的通用顺序（STAR）

- **S 背景**：数据运维任务多、人工排障成本高，希望 Agent 根据日志/上下文定位故障并给结论。
- **T 目标**：做一个可多轮对话、可接工具、可审批、可评测的诊断 Agent 后端。
- **R 做法**：按"编排 → 工具 → 任务一致性 → RAG → 评测可观测"五层讲。
- **R 结果**：31 个接口、102 个测试文件、370+ 用例、85% 覆盖率门禁；形成可回归的评测集。
- **反思**：哪些是学习中补齐的（Outbox、Advisory Lock），下一步想做什么（多 Agent、更细评测指标）。

> **STAR 扫盲**：背景、任务、行动、结果，避免一上来只堆技术名词。

---

## 2. 项目讲解主线（DataOps Copilot）

```text
用户请求
  → FastAPI API（鉴权、参数校验、任务创建/查询/取消/审批/重试/结果获取）
  → PostgreSQL 事务：写任务状态 + 写 Outbox 消息（同事务，保证一致）
  → Celery Beat 扫描 Outbox → Redis 队列 → Celery Worker
  → Worker 执行 Agent：
      intent 节点判断意图 → model 节点生成决策 →
      approval 节点（高危工具需人工审批）→ tools 节点执行工具 → 条件边回到 model 或结束
  → 工具：本地 Python Tool + MCP Tool，参数校验、白名单、权限、审计、错误分层恢复
  → RAG：切块 → Embedding → pgvector 语义召回 + BM25 关键词召回 → RRF 融合 → Rerank → 引用生成 / 无证据拒答
  → 结果落库，OTel 串联 API / Celery / LLM / Tool / RAG 全链路 Span
  → 评测：规则评估器 + LLM 评判器，分维度出报告，回归对比
```

**一句话概括**：这是一个"带任务可靠性保障和评测闭环的 LangGraph 诊断 Agent 后端"。

---

# 3. 实习专题：ERA Agent 运营分析平台（前因后果深入讲）

## 3.1 ERA 是什么、CozeLoop 底座与改造的前因后果

> 这一节是实习讲解的主线：先把开源 CozeLoop 的上报原理讲透，再讲 ERA 为什么要改、选了哪条改造路线、最终自有链路怎么跑通。面试顺着这条线讲，比上来堆模块名更有说服力。

### 3.1.1 ERA 平台定位与现状趋势

**【背景】** ERA 是面向 Agent 场景的 Trace 采集与上报平台。所谓 Trace，就是把一次 Agent 运行过程中每一步（模型调用、工具、检索、技能等）都记录下来，供线上排查、效果分析和评测回看。SDK 包名 `bytedance.tea_era`，Python 3.9+，通过 HTTP 直接写入 ERA ingest。

**【现状趋势】** 早期 Agent 输入输出基本是纯文本；随着多模态能力普及，输入输出扩展到图片、视频、音频、文件。这带来一整条新链路要解决：**采集 → 上传 → 持久化 → 查询 → 展示**，纯文本那套上报模型不够用了。

**【当时的主要缺口（现状问题，方案文档自陈）】**
1. 上传响应只返回成功/失败，没有返回服务端权威 `reference_id`，SDK 只能假设上传文件名就是最终对象 Key，需要服务端契约确认；
2. 大文件 Base64 解码成字节又转字符串，批次内一直持有，大视频会产生数倍内存峰值；
3. 缺少 `io.Reader` / 本地文件的显式上传接口，大媒体只能内联或依赖外部 URL；
4. 服务端 DTO、存储和查询投影还没用真实 Trace 完整验证过，存在"上传成功但查询回显不出来"的风险；
5. Trace 列表缺少预计算摘要和媒体预览 DTO，现场扫描所有 Span 分页成本不可控；
6. 缺少媒体实体状态、引用计数、孤儿清理和删除策略，长期可能产生无主对象或历史引用失效。

### 3.1.2 开源 CozeLoop 的上报链路是怎么跑起来的（原理扫盲）

要讲"基于开源改造"，先得把开源这套通用可观测 SDK 的内部结构讲清楚。CozeLoop 属于 OTel 风格的链路追踪 SDK，一条上报链路固定分六段，小白逐段理解：

**① 创建 Span 对象**
- 每次要记录一个环节（一次模型调用、一次工具执行），就 new 一个 Span：生成 `trace_id`（整次调用唯一）、`span_id`（本环节唯一）、`parent_span_id`（父环节），记下开始时间、名称、Span 类型。
- **小白理解**：Span 就是一张"环节卡片"，卡片上写着谁是父环节、什么时候开始、叫什么名字。

**② 上下文绑定（Context）**
- 当前正在执行的 Span 存在进程上下文里（Python 用 ContextVar，线程/协程隔离）；新建子 Span 时自动从上下文取当前 Span 当父，业务代码不用手动传父节点。
- **小白理解**：上下文像一张"现场工位牌"，当前环节是谁，子环节抬头就能看到。

**③ Span 结束（Finish）**
- 环节跑完，把输出、状态码、结束时间写回卡片；出错就写错误信息。然后把这张已完成的卡片交给处理器。

**④ Processor（处理器/调度队列）**
- 已结束的 Span 先进有界队列；处理器按数量阈值或时间窗口攒批，避免每个 Span 发一次 HTTP 请求。
- **小白理解**：Processor 是"打包员"，把零散卡片凑成一沓再发出去。

**⑤ Exporter（导出器）**
- 导出器把一沓 Span 序列化成 JSON/协议报文，HTTP POST 到后端 ingest 地址；带上鉴权 Token。
- **小白理解**：Exporter 是"快递员"，负责把打包好的卡片发到服务器。

**⑥ 结果判定与收尾**
- 看响应：2xx 算成功；可重试错误（408/429/5xx、网络超时）退避重试；不可重试错误（4xx 权限/参数、序列化失败）直接记失败丢弃。短生命周期进程退出前要 flush 把队列排空，最后关闭 HTTP 连接。

**通用名词补充**
- **Trace**：一次完整调用的全集；**Span**：全集中的一个环节。
- **Bounded queue（有界队列）**：队列长度/字节数有上限，积压到顶就拒绝新任务，防止内存被埋点撑爆。
- **Batching（批量）**：攒够一批或到时间再发，用少量大请求替代大量小请求。
- **Ingest**：后端接收并落库上报数据的入口接口。

### 3.1.3 为什么不能直接用开源：ERA 的改造动机（前因后果）

**【问题】** 开源 CozeLoop 解决的是"通用链路追踪"，但 ERA 是面向内部 Agent 运营分析的平台，有一套自己的租户、语义、合规和多模态要求。直接原样接入会在下面这些地方对不上：

| 改造点 | 开源默认情况 | ERA 需要什么 |
| --- | --- | --- |
| **租户与身份** | 没有 workspace/agent 概念，身份字段薄 | 每条 Trace 带 `workspace_id / agent_id / region`，业务身份字段 `user_id / thread_id / session_id / trace_id / message_id`，并做字段归一化与校验 |
| **Span 语义** | 通用 Span 类型有限 | ERA 12 类 Span（agent/prompt/model/tool/retriever/skill/embedding/cli/chain/graph/query/custom）和容器/动作分层、Agent/Chain/Skill 边界语义 |
| **采集治理与合规** | 默认尽量全量采集输入输出 | 输入输出开关、字段名/路径/正则脱敏、字符串匿名化、payload 字节预算裁剪、媒体省略、采样；日志禁记 Token/Authorization/Base64 |
| **跨服务传播** | 走标准 W3C 头 | 维护 W3C 传播 ID 的同时，用隔离 Header 注入/提取，避免污染业务已有链路；支持任意业务 Trace ID |
| **多模态** | 媒体转换逻辑不满足 ERA 场景 | 媒体识别、SHA-256 去重、有界并发上传、取消事件、失败分类重试、上传后把内联媒体引用改写进 Span |
| **上报结果判定** | 成功/失败较粗 | 回读 `ok / accepted / http_status / code / request_id / logid / error_type`，支持真实 ERA 回读验证和 trace 体积 benchmark |
| **运行时策略自主** | 批量、队列、重试节奏由开源控制 | 批量策略、队列上限、退避上限、事件统计要能按 ERA 要求调整，不受开源版本发布节奏约束 |

**【取舍判断】** 这些需求里，身份、语义、治理、传播、多模态、结果判定都是平台核心差异点，必须握在自己手里；而开源已验证的框架回调接口形状、部分数据实体和消息协议格式可以复用，避免从零造一遍轮子。

### 3.1.4 改造路线选型：Fork / Wrapper / 兼容适配 + 自有运行时

**【三条路线对比】**

| 路线 | 做法 | 优点 | 缺点 |
| --- | --- | --- | --- |
| A. Fork 后自己改 | 把开源代码复制进仓库，在副本上改 | 改得彻底，不受开源 API 限制 | 上游升级难合并；维护两套代码；依赖治理和版权包袱重 |
| B. 纯薄 Wrapper | 业务代码只包一层，内部全程调开源的类和方法 | 代码量最小 | 策略被开源绑定，开源没有的能力加不进去；依赖其内部 API，版本升级易碎 |
| C. 兼容适配 + 自有运行时（**实际选择**） | 运行时（Span 存储、编码、Dispatcher、Exporter）全部 ERA 自有；只继承开源公开类型、保留回调接口形状做兼容；adapter 层对外保留开源风格命名，内部委托自有组件 | 关键策略和扩展能力自主；复用开源已验证的接口形状；升级影响面可控 | 要自己维护序列化和调度器，前期工作量更大 |

**【源码层面的实际情况（已核对）】**
- 依赖仍声明 `cozeloop>=0.1.28,<2.0.0` + `httpx`；
- 基础包使用 **ERA 自有 Span、序列化器与 Dispatcher**，CozeLoop **仅保留公开类型和框架回调兼容**；SDK 层自行补齐 ERA 语义、身份字段、采集治理、跨服务传播和上报结果判定；
- `reporting.py` 注释原话："ERA-owned span storage and ingest encoding; no CozeLoop runtime policies"；
- `RawSpan` 继承 `cozeloop.span.Span` 只是为了让框架回调识别兼容，策略边界归 ERA 的采集治理层；
- `cozeloop_adapter.py` 是兼容命名层：对外暴露 cozeloop 风格的客户端类名，内部组装 ERA 自己的 `MediaUploader → EraHttpExporter → EraDispatcher`。

**面试标准表述**："SDK 在工程上保留了对 CozeLoop 公开类型和回调接口的兼容，降低从旧接入方式迁移的成本；但上报运行时——Span 存储、序列化、调度、导出和重试策略——是 ERA 自研的，这样平台的身份语义、合规治理和多模态扩展不受开源版本约束。"

### 3.1.5 ERA 自有上报链路逐环节拆解（结合代码模块）

下面这条链路是面试讲"SDK 怎么跑起来"的主干，每一步都对应仓库里的模块：

**① 初始化 Client**
- `Client(Config(workspace_id, agent_id, region, api_token, timeout))`：先校验配置；内部建 `httpx.Client`；通过 `cozeloop_adapter.new_client` 组装出上传器、导出器、调度器；注册为默认 Client。
- 模块：`client.py`、`config.py`、`cozeloop_adapter.py`、`media.py`、`dispatcher.py`。

**② 开启 Trace**
- `client.new_trace(TraceConfig(...))` 创建一次调用的 Trace；`TraceConfig` 含 `user_id / thread_id / session_id / trace_id / business_trace_id / message_id / tags / recording`；做字段归一化（thread 与 session 互等、trace 与 business_trace 互等）和校验，然后激活到上下文。
- 模块：`span.py`、`tracing/context.py`。

**③ 创建 Span**
- `trace.agent_span() / model_span() / tool_span()` 或 `client.start_span(...)`：生成 `span_id`（随机十六进制），继承 `trace_id`、从上下文取父 `span_id`、继承 baggage；记开始时间；挂到上下文。
- 模块：`span.py`、`tracing/context.py`、`tracing/propagation.py`。

**④ 写输入输出与标签**
- `set_input / set_output / set_model_name / set_token_usage / set_tags`；写入时经过 CapturePolicy：脱敏、字段路径正则、字符串匿名化、字节预算裁剪、媒体省略、采样判定。
- 模块：`span.py`、`capture.py`。

**⑤ 结束 Span 并入队**
- `finish()` 后回调 `on_span_end`：把 Span 交给 `dispatcher.enqueue(encode_span(span))`；序列化走 `schema.to_wire`，Pydantic 对象先 `model_dump(exclude_none=True)` 再压成紧凑 JSON；序列化异常记 `serialization_error` 事件，不让一条坏数据拖垮整体。
- 模块：`reporting.py`（`RawSpan / UploadSpan / encode_span / prepare_payload`）、`schema.py`、`dispatcher.py`。

**⑥ 调度打包（Dispatcher，对应 OTel 的 Processor 角色）**
- `EraDispatcher` 用有界 `deque` 缓存已结束 Span；按数量或时间窗口批量打包（队列长 1024、单批 ≤200、队列上限 64MB），批处理行为对齐 Go SDK；队列达上限拒绝入队并记事件。
- **Dispatcher/Processor 与 Exporter 的分工**：Processor/Dispatcher 管"攒不攒、凑够一批什么时候发"，不管报文格式和 HTTP；Exporter 管"这批怎么序列化、怎么发出去、失败算不算可重试"。序列化（`encode_span/prepare_payload`）在两者之间。

| 角色 | 标准名 | ERA 实现 | 管什么 |
| --- | --- | --- | --- |
| 调度处理器 | SpanProcessor | `EraDispatcher` | 入队、攒批、何时交导出、拒绝策略 |
| 导出器 | SpanExporter | `EraHttpExporter` | 组请求、鉴权、发网络、状态码归类、构造 `ExportError` |

- 模块：`dispatcher.py`。

**⑦ HTTP 导出与错误分类（Exporter）**
- `EraHttpExporter` POST 到 ERA ingest；`Authorization: Bearer <token>`；按配置超时；
- 响应分类：2xx 成功；408/429/5xx、网络失败 → `ExportError(retryable=True)`，解析 `Retry-After`（支持秒数和 HTTP-date），退避从 0.1s 起、上限 5s，有限一次重试；4xx 权限/业务错误、序列化错误不重试；响应体超 64KB 判 `invalid_response`。
- 模块：`dispatcher.py`（`EraHttpExporter / ExportError`）。

**⑧ 多模态前置处理**
- 导出器挂 `MediaUploader`：发批次前先完成媒体识别、指纹去重、有界并发上传和引用改写；媒体没 ready 不发当前批次（详见 3.8）。
- 模块：`media.py`。

**⑨ 结果回读与收尾**
- `client.report(trace)` 返回 `ReportResponse(ok, http_status, code, message, accepted, request_id, logid, error_type)`；短进程退出前 `flush()` 排空队列，最后 `close()` 关闭 HTTP client；close 超时会取消待处理上传。
- 模块：`client.py`。

**⑩ 租户标识是怎么带到服务端的（不只是 Trace 里加个字段）**

| 段 | 客户端/服务端 | 动作 |
| --- | --- | --- |
| 初始化配置 | 客户端 | `Config` 必填 `workspace_id`、`agent_id`，带 `region`、`api_token`；`validate()` 校验非空；region 推导 ingest 域名（CN/SG） |
| Span 继承 | 客户端 | 每个 Span 创建时把工作区带进（`space_id = workspace_id`）；`TraceConfig` 带 `user/thread/session/message` 身份字段，不是只在 Trace 顶层放一次 |
| 随报文上报 | 客户端 | 编码时 workspace/agent/身份字段进 ingest payload，请求头带 `Authorization: Bearer <token>`；OTel 路径在 Resource 属性写 `workspace.id/agent_id` |
| 服务端隔离 | 服务端 | 按 `workspace_id` 归属空间做数据隔离（跨空间互不可见），用 token 校验空间权限，再按 `agent_id` 区分空间下不同应用，聚合查询 |

边界：客户端只负责带上标识和令牌；"能不能看这个空间的数据"由服务端判定，客户端不能自己跨空间读数据。

**一张图记住整条链路**

```text
Client(Config) 初始化 → new_trace(TraceConfig) 激活上下文
  → start/xxx_span 建卡片（继承 trace_id/parent_id）
  → set_input/output/tags（过 CapturePolicy 治理）
  → finish → on_span_end → encode_span 序列化
  → EraDispatcher 有界队列 + 批量打包
  → EraHttpExporter POST ingest（错误分类 + Retry-After 退避 + 一次重试）
  → 结果回读 ReportResponse；退出前 flush / close 排空
```

> **复述要点**：先讲清"为什么要做"——Agent 走向多模态 + 过程需要可观测；再讲开源六段链路；然后讲七个对不上的改造点；接着讲三条路线对比和实际选择；最后按九个环节把自有链路走一遍。

## 3.2 为什么需要 Trace 可观测（可观测性基础）

**【问题】** Agent 输出不确定、链路长（API→模型→工具→检索→模型…），线上出问题时只看最终答案无法定位是哪一步出错。必须在每个环节留痕，才能回答"这次调用走了什么路径、哪个工具、输入输出是什么、耗时和 Token 多少、哪里失败"。

**【方案】** 用 Trace-Span 模型把过程结构化记录：

- **Trace（链路）**：一次完整调用的全过程，用 `trace_id` 标识；
- **Span（跨度）**：链路里的一个环节（Agent、Prompt、Model、Tool、Retriever、Skill、Embedding 等），有父子关系、开始/结束时间、输入输出、标签、状态；
- **身份字段**：`user_id / thread_id / session_id / trace_id`，用于串联用户、会话和单次请求；
- **Context 传播**：跨服务调用时通过 Header 把链路标识带下去。

**【取舍】** 不依赖业务方手写每段日志，而是框架自动埋点（见 3.5）；Span 只存必要字段和引用，大体积内容走外部存储（见 3.7、3.8）。

**小白术语**
- **可观测性**：出问题时能从链路、日志、指标看清系统内部发生了什么。
- **埋点（Instrumentation）**：在代码各环节插桩，把过程数据采集上报。
- **父子关系**：外层环节是父 Span，里面的子环节是子 Span，层层嵌套。

## 3.3 Span 模型与 Span 树层级

### 3.3.1 12 类 Span 与职责

SDK 定义 12 类 Span：`agent / prompt / model / tool / retriever / skill / embedding / cli / chain / graph / query / custom`。按职责分两组：

| 类别 | 回答的问题 | 典型类型 |
| --- | --- | --- |
| **容器 Span**（业务边界归属） | 这组动作属于什么业务过程，整体输入、输出、状态、耗时是什么 | Agent、Chain、Skill |
| **动作 Span**（执行事实） | 某一步具体调用了什么，参数、结果、错误、资源消耗是什么 | Model、Tool、Retriever、Prompt、Embedding、CLI |

**【设计取舍】** 容器 Span 的 input/output 只保存自身边界的初始输入和最终产物；模型 messages、工具结果、检索文档、CLI stdout 仍保存在各自子 Span，**容器不复制子 Span 内容**——否则同一份数据存多份，Trace 体积膨胀，还会出现"哪份是权威"的歧义。

### 3.3.2 树的基本规则

- 一条 Trace **有且只有一个 Root Span**，由 `parent_id="0"` 或为空判断；Root 是拓扑角色，不是固定的 `span_type`；Agent 运行入口推荐用 `agent`。
- **父子关系 ≠ 执行先后**：`parent_id` 表达执行归属和嵌套；`start_time` 表达时间顺序；`tool_call_id` 负责关联模型请求、工具执行和结果回填。不能因为 Model→Tool→Model 先后执行，就硬串成父子链。
- 简单对话可以只有 Agent Root + 一个 Model Span，**不为了树形整齐套无业务含义的空壳层**。

### 3.3.3 容器之间怎么区分（Agent / Chain / Skill）

| 比较项 | Agent | Chain | Skill |
| --- | --- | --- | --- |
| 本质 | 目标执行：拥有独立目标、上下文，能自主规划或委派 | 流程执行：按既定步骤、分支、循环、重试规则跑 | 能力契约：向上游暴露的可命名专业能力 |
| 关键判断 | 下一步能否根据中间结果动态选择动作 | 是否有稳定逻辑名、多步骤、整体状态和耗时 | 是否需要能力身份（id/version/source/trigger） |
| 典型例子 | 研究某个技术问题并形成结论 | `rag_pipeline`：改写 query→向量化→检索→重排→组装 | `code_review`：代码审查能力 |

- **Agent vs Chain**：上游给的是"开放目标"还是"既定流程"；能自主调整路线是 Agent，主要由代码/DAG/规则预先决定是 Chain。Agent 可以调用 Chain：Agent 判断要不要跑某个流程，Chain 按固定编排完成步骤。
- **Chain vs Skill**：Chain 面向流程结构（步骤、分支、重试、整体状态）；Skill 面向能力身份与契约（能力 ID、版本、来源、触发原因、交付物）。两者可同时存在：Skill 回答"为什么被调用、哪个版本、交付什么"，Chain 回答"流程经过哪些步骤、在哪失败或耗时"。
- **Skill 触发原因 `trigger`**：`user`（用户点名）、`rule`（规则匹配）、`model`（模型自主选择）、`system`（平台策略默认/强制）；记最直接的决定来源。

### 3.3.4 动作 Span 职责速记

- **Model Span**：一次真实模型 API 调用——收到什么 messages、返回什么 choices、用了多少 Token、为什么停止（finish_reason）。一条 Trace 可有多个 Model Span。
- **Tool Span**：一次真实工具/API 执行——参数、结果或错误。Model output 里的 `tool_calls` 只是调用意图，Tool Span 才是执行事实。
- **Retriever Span**：一次检索召回——用什么 query、什么方式（vector/keyword/hybrid/graph/web_search）、返回哪些文档和分数。
- **Embedding Span**：一次向量化调用——哪些内容被哪个模型转成多少维向量；不负责召回，也不生成答案。
- **Prompt Span**：模板组装和上下文拼接；完整模型上下文以 Model Span 的 messages 为准。
- **CLI Span**：一次短生命周期命令行进程——命令、参数、工作目录、必要环境变量、退出码、输出摘要。
- **Chain Span**：一套可命名 Workflow 的整体观测容器。

**追问：Model 里的 `input.tools` 和 `output.message.tool_calls` 有什么区别？**
- `input.tools[*].function` 是调用前提供给模型的**候选工具说明书**（名称、描述、参数 Schema），回答"有哪些工具可选"；
- `output.message.tool_calls[*].function` 是模型本次生成的**具体调用意图**（选中的工具名 + 实参），回答"这次实际选了哪个工具、传什么参"。前者是能力声明，后者是调用实例，Tool Span 记录真实执行。

## 3.4 两种数据模型：边界 Content 与 Model 协议

**【问题】** 业务视角看到的"用户发了文字 + 一张图"，和模型 API 实际收到的 system/user/assistant/tool 消息协议是两层东西；上报时必须同时表达清楚，既不能丢业务语义，也不能破坏模型协议。

### 3.4.1 边界 Span 的标准 Content

- **Content 是边界 Span 的一个有序内容单元，不是整个 Span**。整个边界 Span 还包含元数据、输入输出、时间、状态、拓扑和标签。
- Content 是一个 **discriminated union（判别联合）**：`content_type` 是判别字段，指明当前有效载荷位于哪个字段；一个实例只选一种载荷。

| content_type | 唯一有效字段 | 适合表达 |
| --- | --- | --- |
| text | text | 自然语言、说明文字 |
| image | image | 图片及元数据 |
| file | file | PDF、压缩包、普通文件 |
| audio | audio | 音频及时长 |
| video | video | 视频、分辨率和时长 |
| json | json | 面向读者的结构化内容 |

- **`contents[]` 数组顺序就是业务内容顺序**，文字和媒体可以交错；媒体上传后只在对应位置把 `url` 替换成 `reference_id`，**下标和位置不变**。位置由 JSON 树和数组顺序保存，不由 reference_id 编码。
- **AgentInput**：`contents`（有序业务内容）+ `arguments`（结构化调用参数）；**AgentOutput**：`contents` + `result`（机器消费的结构化结果）+ `summary`（列表预览摘要）+ `partial`（整体输出是否不完整）。
- 已有 `arguments` 或 `result` 时，不要把同一对象再复制进 JSON Content——重复保存会让人无法判断哪份是权威值，还增大 Trace 体积。

### 3.4.2 Media 字段与两个"截断"字段

```text
Media: url / reference_id / name / mime_type / suffix / duration_ms / width / height / truncated
```

- `url` 与 `reference_id` 至少存在一个；内联 Base64 上传成功后通常删除 `url`。
- **`truncated`**：只描述当前这一张媒体是否被截断；**`partial`**：描述整个 AgentOutput 是否不完整。二者作用范围不同，不能混用。

### 3.4.3 Model Span 忠实保留消息协议

- Model Span 不是 Agent 输入输出的副本，它记录模型真正看到的请求和返回。媒体位于 `messages[].parts[]` 和 `choices[].message.parts[]`，字段为 `image_url / file_url / audio_url / video_url`。
- **三层顺序不能丢**：`messages[]` 顺序决定对话上下文；每条消息的 `role`（system/user/assistant/tool）；`parts[]` 顺序决定同一条消息内文字和媒体的相对位置。
- **工具调用关联链**：Model 1 output 的 `tool_calls[*].id` = Tool Span 的 `tool_call_id` = Model 2 input 里 `role=tool` 消息的 `tool_call_id`，三个阶段靠这个 ID 串起来。
- **媒体改写的边界（重要）**：只改媒体对象内的地址字段（删 `url`、写 `reference_id`）；模型角色、消息边界、part 顺序、工具调用与结果关联、推理摘要、finish_reason、token usage、模型信息和响应元数据必须保持原样。

## 3.5 框架接入：Callback 与 OTel 两条路

### 3.5.1 Callback 机制（LangChain / LangGraph / Eino 风格）

**【问题】** 不想让业务方每次模型/工具调用都手写 StartSpan、SetInput、SetOutput、End，容易遗漏结束或错误路径。

**【先厘清两个概念：run 是框架的，Span 是我们的】**
- LangChain/LangGraph 侧的执行单元叫 **run**（一次 Runnable/Node 调用），框架回调传过来的是 run 的输入输出、`run_id`、`parent_run_id`；
- **Span 是 ERA 这侧的概念**：我们在回调里把一个 run 的信息投影、治理后，创建成自己的 Span；
- 所以流程不是"LangChain 把 Span 传给我们"，而是"LangChain 在 run 的生命周期节点回调我们的 Handler，我们用回调参数建自己的 Span"。

**【方案】** 利用框架的生命周期回调：组件开始时触发 `OnStart`（创建 Span、写 Input、记开始时间、建立 parent_id），结束时触发 `OnEnd`（写 Output、记结束时间、结束 Span），失败时 `OnError`。

**回调钩子对照表（源码 `langgraph.py` 实际实现）**

| 框架钩子 | 时机 | 对应 ERA Span |
| --- | --- | --- |
| `on_chain_start / end / error` | 一个 Chain / Graph / Node 开始、结束、报错 | chain / graph / agent |
| `on_chat_model_start`、`on_llm_end / error` | 一次模型调用开始、结束、报错 | model |
| `on_llm_new_token` | 流式吐出一个新 Token | 聚合进当前 model Span |
| `on_tool_start / end / error` | 一次工具执行开始、结束、报错 | tool |
| `on_retriever_start / end / error` | 一次检索开始、结束、报错 | retriever |

**一次调用的完整时序（源码对照）**

1. **开始钩子 `on_xxx_start`**：先调父类 `super().on_xxx_start(...)` 建/取 Span（从上下文继承父、生成 ID、记开始时间）；ERA 侧再做语义投影（框架原始输入 → ERA 结构）、过 CapturePolicy 捕获输入、`set_tags` 写入；用框架给的 `run_id` 把 Span 记进 `run_map`。
2. **过程钩子**：`on_llm_new_token` 逐段聚合流式 Token；模型名、provider、Token 用量从回调参数推断补充。
3. **结束钩子 `on_xxx_end`**：按 `run_id` 从 `run_map` 找回开始时存的那个 Span（start 和 end 是两次独立回调，靠 run_id 配对）；写输出 tags、Token 用量；根 Span 处理 `partial`、首个错误、最终失败判定。
4. **结束入队**：Span finish → adapter 的 `on_span_end` → `dispatcher.enqueue(encode_span(span))` → Dispatcher 攒批 → Exporter 发 HTTP。**开始时只建卡片挂上下文，不入队；入队只发生在结束后。**
5. **错误钩子 `on_xxx_error`**：记错误类型和脱敏消息，状态码置非 0；可恢复与最终失败在根 Span 区分标记。

**回调传过来的 run 到底带哪些字段（不只有 id 和输入输出）**

一个 run 的参数分四类，`run_id / parent_run_id` 只是第一类：

| 类别 | 字段 | 来源/用途 |
| --- | --- | --- |
| 身份 | `run_id`、`parent_run_id` | 本节点 ID、父节点 ID；start/end 两次回调靠 `run_id` 在 `run_map` 配对，`parent_run_id` 建父子树 |
| 节点描述 | `serialized`（类名/类路径/kwargs）、`name`、`metadata`、`tags` | 判断是 chain/model/tool/retriever、取模型名和平台、带业务标签 |
| 输入 | 不同钩子形态不同（见下表） | 语义投影后写成 Span 的 `input` |
| 输出 | 不同钩子形态不同（见下表） | 结束时写成 Span 的 `output`，另记 Token 用量、状态 |

另外还有错误对象（error 钩子）、流式 Token（new_token），开始结束时间在 SDK 侧自己计时。

**各类型 run 的输入输出形态（源码钩子签名对照）**

| Span 类型 | start 钩子输入参数 | end 钩子输出参数 |
| --- | --- | --- |
| chain / graph / node | `inputs`：dict（节点入参） | `outputs`：dict（节点出参） |
| model | `messages`：消息列表（按分组展开、归一化）；`invocation_params` 里的 `model_name / tools / tool_choice / 采样参数` | `response`：`LLMResult`，`generations` 里每条 choice 的 message、`finish_reason`，外加 `usage`（input/output/total tokens） |
| tool | `input_str`：字符串，SDK 尝试解析成 JSON `arguments`；另关联 `tool_call_id` | `output`：工具返回值 |
| retriever | `query`：检索词 | `documents`：召回文档列表 |

**以 model Span 为例，prompt 在哪、长什么样**

- 开始钩子 `on_chat_model_start(serialized, messages, **kwargs)`：`messages` 就是 prompt 的载体，不是一个裸字符串——是一组消息（system 指令 + 历史对话 + 当前 user 消息），SDK 逐条 `_normalize_message` 归一化；`invocation_params` 里拆出 `tools / tool_choice / parameters`（模型名、温度、max_tokens 等）。
- 投影后的输入结构大致是：
```json
{
  "messages": [{"role": "system", "content": "..."}, {"role": "user", "content": "..."}],
  "tools": [...],
  "tool_choice": "auto",
  "parameters": {"temperature": 0.7, "model": "gpt-4o"}
}
```
- 结束钩子 `on_llm_end(response, **kwargs)`：输出投影成 `{"choices": [{"index": 0, "message": {...}, "finish_reason": "stop"}], "usage": {"input_tokens": 12, "output_tokens": 30, "total_tokens": 42}}`。

**两个容易说错的点**
- 输入输出不是原样塞进 Span：先做语义投影（消息归一化、参数拆组、工具名/参数解析），再过 CapturePolicy 脱敏和字节裁剪，最后才 `set_tags({"input": ...}) / {"output": ...}`；投影或捕获失败有兜底（保留原始过治理，或退化成类型/计数摘要）。
- `serialized / name / metadata` 这些不是"内容"，但缺一不可：Span 类型分类、模型名和 provider 推断、业务标签都从这里来，不能只盯输入输出。

**要点**
- 一次组件执行至少有开始、结束两个事件；失败路径是开始 + 报错；
- Callback 是生命周期通知机制，不是业务组件；Handler 由 ERA SDK 实现并注册进框架，框架在节点上主动回调；
- 从回调里直接拿到框架的标准输入输出对象（ModelInput/ToolInput 等），保留 AI 语义；
- 利用 context + run 树自动建立 Graph、Model、Tool 之间的父子关系；
- 成功、错误、流式输出统一处理。

**两种接入方式**
- `new_callback_handler(client, trace_config, ...)`：为单次调用造一个新 Handler；
- `instrument(runnable, client, ...)`：返回透明代理 `InstrumentedRunnable`，每次执行自动挂回调，业务调用方式不变。

**源码模块对应**

| 环节 | 模块 |
| --- | --- |
| 回调处理器、各 start/end/error 钩子、run_map | `langgraph.py` |
| LangChain 公开别名、Runnable 代理 | `langchain.py` |
| Span 创建、上下文、身份字段 | `span.py`、`tracing/context.py` |
| 输入输出治理 | `capture.py` |
| 结束入队、调度、导出 | `cozeloop_adapter.py`、`dispatcher.py`、`reporting.py` |
| OpenAI 这条线不走回调，走 wrapper 拦截 | `integrations/openai.py` |

**常见理解纠偏**
- 回调时机不止"完成时"：还有开始、流式新 Token、报错多个节点；结束钩子才对应 Span 完成；
- 入队交给 Processor/Dispatcher 是结束后的动作，回调本身不直接发 HTTP；
- 自动采集靠 Callback/wrapper，不是框架替我们建好了 Span。

简历对应：基于 LangChain Callback 实现 LangGraph / LangChain 自动 Trace 采集，覆盖节点、Tool、Retriever、Model、Memory Store 与流式 Token；OpenAI Client 用 wrapper 拦截调用与流式聚合。

### 3.5.2 OpenTelemetry 接入

**【为什么还要接 OTel】**
1. 复用服务已有的 HTTP、RPC、数据库、消息队列埋点，不用重造；
2. 通过 traceparent 等上下文把 Agent 服务、模型网关、工具服务、沙箱串到同一 Trace；
3. 区分 Agent 自身逻辑耗时与网络、网关、下游服务耗时；
4. 用通用标准，避免业务埋点只能发往单一观测后端。

**【机制要点】**
- OTel 是厂商中立的可观测标准，定义 Trace/Span、上下文传播和导出机制；它**不是 Agent 框架**。
- 每个操作在开始时创建 Span、结束时完成 Span；Processor 收集已结束 Span，按数量或时间窗口批量交给 Exporter，**通常不等整条 Trace 完成**。
- 子 Span 可以先于父 Span 到达，上报顺序不等于执行树顺序；靠 `trace_id / span_id / parent_span_id` 重新组装拓扑。
- **两条路怎么配合**：Callback 提供 AI 语义（组件何时开始/结束、真实输入输出），OTel 提供通用 Span、批处理和跨服务传播。Callback 既可以直接创建 ERA Span，也可以创建 OTel Span 再由 OTel Exporter 发往 ERA。

**接入方式（简历口径）**：原生 JSON 上报；或读 OTel Span / GenAI 语义约定，转成平台字段，走 OTLP HTTP。

**【辨析：手动/自动 与 OTel/CozeLoop 是两个维度】**

容易混淆的点：手动还是自动是**埋点方式**维度；OTel/CozeLoop/ERA 是**SDK 体系**维度，两者交叉，不是一一对应。

- **埋点方式**
  - 手动 API：业务显式 `start_span`、写输入输出、结束；
  - 自动 instrumentation：靠框架 Callback、客户端 wrapper 或官方 instrumentation 库自动产生 Span，业务代码不改。
- **导出是自动的**：无论手动还是自动建 Span，批量和发网络都由 Processor/Exporter 完成，不需要手动发 HTTP。
- **OTel 两种用法都有**：既能手动 `tracer.start_span`，也有 `opentelemetry-instrumentation-*` 自动包 HTTP/DB/Redis/LLM 客户端；
- **CozeLoop 同样两种都有**：手动 `start_span`/装饰器，以及 LangChain/LangGraph Callback 自动接入；
- **ERA 三条来源对照**

| 接入方式 | 怎么产生 Span | 路径 |
| --- | --- | --- |
| 手动 API | `new_trace()` → `xxx_span()...finish()` → `report()` | ERA 原生 |
| Callback 自动 | 框架回调自动生成 Graph/Node/Model/Tool/Retriever Span | ERA 原生 |
| Wrapper 自动 | `wrap_openai` 包客户端拦截调用与流式 | ERA 原生 |
| 装饰器 | `@observe` 装饰函数/协程/生成器 | ERA 原生 |
| 消费 OTel | 业务已用 OTel 埋好的 Span，ERA 适配器转成 ERA 字段 | OTel 兼容路径 |

**【CozeLoop 与 OTel 的定位关系】**

| | OTel（OpenTelemetry） | CozeLoop |
| --- | --- | --- |
| 性质 | 厂商中立的开放标准 + 工具生态 | 面向 LLM/Agent 的专用追踪 SDK/产品 |
| Span 语义 | 通用操作概念（HTTP/DB/函数），有语义约定但不内置 Agent 专属类型 | 自带模型/工具/检索等 Agent 语义类型和框架回调模型 |
| 后端 | 可接任意兼容实现 | 绑定自家产品 ingest 协议与后端 |
| 关系 | 通用开放标准 | 概念骨架借鉴 OTel，但不是 OTel 标准实现 |

ERA 的位置：上报运行时自研；依赖 cozeloop 包只为复用公开类型（Span/SpanContext）和回调形状兼容；另起 OTel 适配器吃 OTel Span，两条来源最终都进 ERA ingest（原生 `/v1/loop/traces/ingest`，OTLP 兼容 `/v1/loop/opentelemetry/v1/traces`）。

**小白术语**
- **Wrapper（包装器）**：包在原始客户端外面，调用前后自动加日志/埋点，业务代码不用改。
- **流式 Token**：模型边生成边逐段吐 Token，回调能实时收到每段。
- **Exporter（导出器）**：把采集到的 Span 发到某个后端的组件。
- **OTLP**：OTel 规定的导出协议。**语义约定**：各类操作（模型调用、HTTP、DB）字段怎么命名的标准。

### 3.5.3 跨服务 Trace Context 传播（为什么需要 + ERA 怎么改造）

#### 为什么需要：链路要跨进程拼起来，还不能污染已有链路

**【问题前因后果】** 一次 Agent 请求往往不止一个进程：Agent 服务 → 模型网关 → 工具服务 → 检索服务，每个服务是独立部署的进程。如果链路标识只留在发起进程的内存里，下游服务看不到上游是谁，各段 Trace 就成了孤岛，平台上拼不出完整调用拓扑，也没法按会话串起多次请求。传播要解决的就是"把链路身份从一个进程带到下一个进程"。

但直接套用标准传播还有三个现实约束：

1. **不能污染业务已有链路**：接入服务通常已经有自己的链路追踪（W3C `traceparent` 或 Jaeger）。新 SDK 如果覆盖、改写对方的标准头，两套观测就会互相打架。
2. **业务 ID 格式不一定合规**：ERA 的业务 `trace_id` 可能是任意可读字符串（消息 ID、工单号），而 W3C 传播格式要求 32 位十六进制；需要两套 ID 并存：一个给业务对账用，一个给线上传播用。
3. **身份上下文要跟过去**：`user_id / thread_id / session_id / message_id` 这类身份信息要随请求带到下游，下游才能把新 Span 归属到同一会话。

#### ERA 怎么改造：上下文载体 + 双 ID + 隔离信封

**① 进程内上下文载体（ContextVar）**

*原理：为什么 ContextVar 能做到线程/协程隔离*

- **变量本身不存值**：ContextVar 只是一把"钥匙"（带唯一标识）；真正的键值对存在每个执行流各自绑定的 **Context（上下文快照字典）** 里，`get()` 时从当前执行流的 Context 里按钥匙查条目。
- **归属关系**：每个线程关联一个 Context；asyncio Task 创建时 `copy_context()` 复制一份父上下文快照绑到任务上；事件循环切到哪个 Task，就把哪个 Context 设为当前。于是同线程内多个协程也各有各的副本——这是 ThreadLocal 做不到的（ThreadLocal 只按线程分，同线程协程会共用）。
- **Context 不可变，set 复制新 Context**：`var.set(value)` 不在原地改字典，而是基于当前 Context 复制出新 Context、替换这条条目、把执行流指针指向新 Context；返回的 token 记录旧值，`reset(token)` 还原回旧 Context。子任务在副本上 set 不影响父任务持有的旧 Context。
- **隔离边界**：ContextVar 隔离的是上下文变量，不隔离普通共享内存（列表、对象实例仍可被多线程同时改）；它也不是跨线程/任务传值的通道，新任务默认复制创建那一刻的快照，之后两边独立，传数据要走队列或显式参数。

*SDK 用法*
- SDK 用两个 `ContextVar` 保存"当前 Span"和"当前 TraceConfig"；ContextVar 按线程/协程隔离，异步代码里也不会串线。
- 进入一个新 Trace 作用域时清空当前 Span；`SpanActivation / TraceScope` 是上下文管理器：进入时把 Span 置进 ContextVar，退出时 `reset` 还原，避免嵌套场景下上下文残留。
- 子 Span 创建时从上下文取当前 Span 当父，业务代码不用手动传父节点。

*对比*

| 方案 | 存值位置 | 线程间 | 同线程协程间 |
| --- | --- | --- | --- |
| 普通全局变量 | 进程内存一份 | 共享互覆盖 | 共享互覆盖 |
| ThreadLocal | 线程槽位 | 隔离 | 不隔离 |
| ContextVar | 执行流绑定的 Context 副本 | 隔离 | 隔离 |

*反例（为什么不能用全局变量）*：请求 A 设 `current_span=spanA`，还没读完被切到请求 B，B 把它改成 spanB；切回 A 读到的父节点是 spanB，链路就串了。

**② 三层隔离机制（同进程多 SDK 共存时互不污染）**

| 层 | 隔离做法 |
| --- | --- |
| 进程内上下文 | ERA 只读写自己的两个 ContextVar，不 set/reset OTel 那份上下文；接 OTel 路径是包一层 Exporter/Processor 把 OTel Span 转成 ERA 字段，不接管 OTel 的 TracerProvider 和上下文 |
| 出站 HTTP 注入 | `inject_http` 只追加自定义隔离头 `x-era-flow-trace`，不删除、不改写、不占用业务已有的 `traceparent`/`baggage` 等标准头；头名用独立命名空间 |
| 入站提取 | `extract_http` 只从隔离头还原 ERA 上下文，不读不改写业务标准头；取不到合法上下文返回 `None`，独立成 Root，不硬挂别人链路 |

*共存时序例子*：业务服务已接 OTel，出站头里已有 OTel 的 `traceparent`；ERA 发下游调用时只追加 `x-era-flow-trace: {...}`，OTel 头原样保留；下游 OTel 平台从 `traceparent` 还原，ERA 平台从隔离头还原，两套互不干扰；两套链路要对上号，靠信封 baggage 里的 `business_trace_id` 映射，而不是互相改对方 ID。

**③ 双 ID 的 SpanContext 模型**

| 字段 | 作用 | 格式要求 |
| --- | --- | --- |
| `trace_id` | ERA 业务链路 ID，给平台对账和可读展示 | 任意字符串 |
| `propagation_trace_id` | 线上传播用的 W3C 兼容 ID | 32 位 hex；业务 ID 非法时随机生成一个 |
| `span_id` | 当前环节 ID | 16 位 hex |
| `baggage` | 随链路携带的身份键值对 | 白名单 + 大小限制 |
| `sampled` | 是否采样 | 布尔 |

- `is_valid` 会校验传播 ID 是 32hex、Span ID 是 16hex、且不是全 0；非法上下文不用于建链。
- 序列化支持三种格式：`to_w3c()` → `00-<trace>-<span>-<flags>`；`to_jaeger()` → `<trace>:<span>:0:<flags>`；`to_string()` → `<trace>/<span>`；并兼容历史 SDK 旧格式。

**④ 两类注入方式：全量注入 vs 线上隔离注入**

| 方式 | 写入的头 | 用途 |
| --- | --- | --- |
| `inject`（全量） | 标准 `traceparent`、ERA 字符串头 `x-era-trace`、隔离信封 `x-era-flow-trace`、`baggage` | 手动构造、测试、内部链路调试 |
| `inject_http`（线上默认） | **只写隔离头 `x-era-flow-trace`，不碰已有的 traceparent / baggage** | 服务间真实 HTTP 调用 |

- 隔离信封 `x-era-flow-trace` 是一个 JSON：里面包 W3C 风格的 traceparent 段和 tracestate 风格的 baggage；
- 注释原话："Inject only ERA's isolated header, leaving existing tracing headers untouched."——SDK 只追加自己的自定义头，绝不覆盖业务已有的标准链路头。

**⑤ Baggage 白名单与限长**
- 只允许传播固定白名单键：`user_id / thread_id / session_id / business_trace_id / message_id / otel.trace_id`；
- 清洗规则：键或值含 `,`、`=` 的丢弃；键长 >128、值长 >1024 丢弃；最多 64 项；
- 大小上限：baggage 编码后 ≤4096 字节，flow 信封 ≤8192 字节，防止链路头过大撑爆网关或请求。

**⑥ 提取优先级（extract）**
1. 先解析隔离头 `x-era-flow-trace`：新信封格式优先，解析失败回退兼容 ≤0.2.x 的旧格式（`trace_id / parent_id`）；
2. 再回退标准 `traceparent`（兼容历史 `x-flow-traceparent`）；
3. 再回退 ERA 字符串头 `x-era-trace`；
4. 都解析不出合法上下文时返回 `None`——下游这段 Span 作为独立 Root，不硬往不存在的父链上挂。
- `extract_http` 只从隔离头提取，保证线上链路不依赖业务头。

#### 取舍与面试复述要点

- **为什么不直接拿业务 trace_id 当传播 ID**：业务 ID 要可读、可对账，格式自由；传播 ID 受 W3C 格式约束。双 ID 各管一件事，映射关系存在上下文里。
- **为什么隔离头要和标准头并存**：业务已有追踪不能被破坏；ERA 用独立头追加自己的链路身份，下游 ERA 入口从隔离头还原 SpanContext，再继续建父子拓扑。
- **为什么 baggage 要白名单 + 限长**：防止敏感字段随请求头扩散，也防止头体积失控；身份字段之外的内部状态不走传播。
- **一句话复述**：进程内用 ContextVar 管当前 Span；跨服务用双 ID SpanContext，线上只通过隔离头 `x-era-flow-trace` 注入和提取，白名单带身份 baggage，不覆盖业务已有链路头；提取不到合法上下文就独立成 Root。

**小白术语**
- **ContextVar**：Python 标准库的上下文变量，按线程/协程隔离，异步场景下不会把 A 请求的上下文串到 B 请求。
- **Header 注入 / 提取**：发请求前把链路 ID 写进 HTTP 请求头；收请求时从头里读回上下文。
- **W3C traceparent**：标准链路头，格式 `00-<32位hex trace>-<16位hex span>-<采样标志>`。
- **Baggage**：随链路一起携带的键值对上下文，用来传用户、会话等身份信息。
- **隔离 Header**：ERA 自定义的链路头，和标准链路头并存、互不覆盖。

## 3.6 上报链路可靠性设计（现状缺口 → 方案）

**【问题】** SDK 在业务进程内异步/旁路采集，上报失败、进程退出、内存膨胀都会导致 Trace 丢失或拖垮业务。

**【方案与取舍】**

| 环节 | 设计 | 为什么这么做 |
| --- | --- | --- |
| 有界内存队列 | 队列长度/字节数有上限，线程安全 | 防止埋点积压把内存撑爆；多线程并发入队靠锁保护 |
| 批量打包 | 攒批或定时 flush | 减少 HTTP 请求数，降低网络开销 |
| HTTP 导出 | 同步/异步客户端上报 | 与业务主流程解耦 |
| 错误分类重试 | 可重试错误（408/429/5xx、网络失败）有限重试；不可重试（4xx 业务/权限、序列化错误）直接记失败 | 不是所有错误重试都有用，权限/参数错重试只会放大请求 |
| 退避 | 按 `Retry-After` 或指数退避，设上限 | 避免重试风暴；服务端限流信号要遵从 |
| 短进程保障 | 退出前 `flush/close`，保证缓冲数据发出 | CLI/短生命周期进程来不及批量上报，退出前要排空 |
| 采集侧断点续传 | 失败分类、有限重试、本地 JSONL 落盘 | 进程重启后可从本地落盘恢复，避免整条链路丢失 |

**【关键时序原则（多模态与通用上报一致）】**
- 媒体 ready 后再 ingest Span；
- 媒体上传失败时，不发送当前批次；
- 媒体成功但 ingest 失败时，只重试 ingest，不能再生成不同引用；
- 上传成功但 Trace 最终未落库的对象，由延迟 GC 清理；
- 外部 URL 不阻塞 ingest，查询时无法访问再展示外部资源失效状态。

**易踩坑**：简历措辞是"有界内存队列（线程安全）"，**不要口误成异步队列/消息队列**；它是进程内缓冲区，不是 Celery/Kafka 那种 MQ。

### 3.6.0 "HTTP 导出与业务主流程解耦"到底是什么意思（举例）

**为什么要解耦**：Trace 上报是旁路观测——目的是事后排查，不是业务功能。如果上报这条链路反过来影响业务请求（变慢、报错、抛异常），就本末倒置了。所以原则是：**业务主流程只负责把 Span 丢进内存队列，网络上报、攒批、重试全部在旁路完成**。

**反例：同步当场上报（不解耦）长什么样**

```text
业务线程：
  模型调用结束 → 当场 httpx.post(ingest, span) → 等 HTTP 响应 → 才返回业务结果
```

- 上报服务正常时，多一次网络往返；上报服务慢/超时（比如 3s），业务请求被一起拖到 3s；
- 上报返回 5xx 触发重试，业务线程跟着一遍遍等；
- 上报代码抛异常，没兜住还可能影响业务主流程。观测链路的故障，变成了业务故障。

**ERA 的实现：后台线程旁路派发（源码 `dispatcher.py` 对照）**

1. Client 初始化时，`EraDispatcher` 起一个 **daemon 后台线程**，线程名 `ERA Span Dispatcher`；
2. 业务线程（处理请求的那条）结束一个 Span 后只做 `enqueue(payload)`：深拷贝、算字节数、加锁塞进有界 `deque`、`notify` 一下，**几微秒内返回**，不碰网络；
3. 后台线程的 `_run` 循环醒来后攒批：凑够单批上限（200 条）或等到 0.1s 时间窗，从队列取出一批；
4. 后台线程调 `exporter.prepare`（序列化 + 媒体前置）→ `export_prepared`（httpx POST 到 ingest）；可重试错误的退避等待和那一次重试，也都发生在这个后台线程里；
5. 上报结果通过 `_event` 记事件统计；成功就把这批从待发集合移除，失败累加失败计数，**都不把异常抛回业务线程**。

**两泳道时序例子**

```text
业务线程（请求 A）                        后台线程 ERA Span Dispatcher
─────────────                            ─────────────────────────────
处理 Agent 请求
  建 model Span → finish
  enqueue(span₁)  ──塞队列，立即返回──▶  deque: [span₁]
  建 tool Span → finish
  enqueue(span₂)  ──塞队列，立即返回──▶  deque: [span₁, span₂]
  业务结果返回给用户 ◀── 不等网络 ──
                                          攒批到 200 条 / 0.1s 窗
                                          prepare → POST ingest
                                          失败？退避重试一次（后台等待）
                                          完成后清队列、记事件
```

**"同步/异步客户端上报"这句话的辨析**

- Exporter 内部的 httpx 调用本身是**同步阻塞**的（`send(stream=True)` 等响应体），没有用 asyncio 协程；
- 但它跑在**独立后台线程**上，对业务主流程整体表现为**异步旁路**：业务线程不 await、不等待这次 HTTP。
- 表里"同步/异步"指两层：HTTP 客户端可以是同步实现，调度派发是后台异步的；面试别说成"SDK 用 asyncio 发请求"。

**解耦落到哪些边界上**

- 队列满（条数 1024 或 64MB）：新 Span 入队被拒，累加失败计数、记 `span_entry.rate` 事件，**不反压业务、不抛异常**；
- 上报/序列化/媒体上传异常：后台线程消化成失败批次，不影响在跑的业务请求；
- 唯一主动同步等待的特例是 `flush()` / `close()`：短进程收尾时业务线程要等队列排空（或超时），这是为了不丢数据，不是常态路径（见 3.6.1）。

### 3.6.1 长进程 vs 短进程（为什么退出前必须 flush/close）

- **长进程（常驻服务）**：Web/API 服务、后台 Worker、常驻 Agent 服务，一直挂着不退出。队列里没发完的 Span，进程活着迟早能慢慢发出去。
- **短进程（short-lived process）**：跑完任务就退出的一次性程序——命令行脚本、一次性批量任务、CLI 工具、Hook 触发脚本、定时任务单次执行、Serverless 函数。存活时间可能只有几秒到几十秒。

**为什么短进程要特殊处理**：上报是旁路批量的，Span 先进内存队列，攒够一批或到时间窗口才发 HTTP。常驻服务有时间排空；短进程没有这个机会——主流程跑完立刻退出，**内存队列里还没发出的数据随进程内存一起消失**，HTTP 连接和待上传媒体也会被直接断掉。所以收尾动作：

- `flush()`：把队列剩余 Span 立即排空发出；
- `close()`：关闭 HTTP client 释放连接；close 等待超时则取消待处理上传（`cancel_pending`），避免进程挂死；
- 采集侧失败时有限重试 + 本地 JSONL 落盘断点续传，正是为短进程来不及上报准备的兜底。

## 3.7 采集治理与安全合规（为什么需要 + ERA 怎么改造）

### 3.7.1 为什么需要采集治理：四类现实风险

**【问题前因后果】** 通用可观测 SDK（OTel/CozeLoop）的默认倾向是"忠实记录一切"，但 ERA 是内部 Agent 运营平台，上报内容会落库、被多人查看、还可能进评测和报表。直接全量采集会撞上四类风险：

1. **合规与隐私风险**：Agent 的输入输出、工具参数、Prompt 里经常带着手机号、身份证、邮箱、内网地址、`api_key`、`authorization`、`password`、`secret`、`token`。这些内容一旦跟着 Span 上报，等于把敏感数据复制进了观测存储，违反数据最小化原则，也可能被无权限的人在平台上看到。
2. **体积风险**：长对话历史、大段报错日志、Base64 媒体能让单个 Span 涨到几 MB；Span 变大后，请求体、进程队列内存、数据库存储、Trace 列表查询成本一起被放大（和多模态 Base64 直放 Span 是同源问题）。
3. **成本与噪音风险**：高流量 Agent 全量采集输入输出，存储和检索成本很高；而很多内部调试状态、中间变量对线上排查没有价值，留着只是噪音。
4. **开源默认不做这些治理**：通用框架只负责把数据记下来，脱敏、字段裁剪、媒体省略、采样策略要按平台自己的合规要求在 SDK 层补齐——这也是 3.1.3 里"采集治理"被列为改造点的原因。

**【治理原则】** 治理在 **SDK 写入 Span 之前就近完成**，而不是指望服务端事后清洗；能在客户端丢掉的字节，不带进队列、不发进网络、不落进数据库。

### 3.7.2 ERA 怎么改造：CapturePolicy 分层实现（源码对照）

SDK 用一个 `CapturePolicy` 配置对象统一治理原生手动上报和各框架自动采集两条链路，策略分六层：

**① 采集开关**
- `disable_input` / `disable_output`：输入、输出可分别关闭；关闭后对应一侧不落 Span，只保留元数据（名称、类型、状态、耗时、Token 用量）。
- 取舍：排查问题时输入输出最有价值，但合规要求高的场景可以只留输出或全关，按应用场景配置。

**② 脱敏：四层匹配，命中即替换成 `[REDACTED]`**

| 匹配层 | 配置项 | 匹配什么 | 示例 |
| --- | --- | --- | --- |
| 字段名精确匹配 | `redacted_keys` | 键名小写后完全相等；默认含 `api_key / authorization / password / secret / token` | `password` 字段 |
| 字段名正则 | `redacted_key_patterns` | 键名按正则匹配 | 名字里带 `secret`/`credential` |
| JSON 路径匹配 | `redacted_paths` | 当前字段在 JSON 树里的路径（如 `messages.0.content`） | 指到嵌套某一层 |
| 值正则 | `redacted_value_patterns` | 字符串值内容匹配 | `Bearer xxx`、`Basic xxx`、JWT（`eyJ.xxx.xxx` 三段）、`sk-/ak-/pk-/rk-` 前缀密钥、URL query 里的 `token=` |

- 脱敏过程递归遍历 `dict / list / tuple`；命中字段的值直接替换为 `[REDACTED]`；
- 值正则带分组时**保留前缀、只掩码值**（如 `token=abc123` → `token=[REDACTED]`），不带分组的整体替换；
- `anonymizer` 是一个可注入的回调 `(path, value) -> value`，业务方可以接自己的匿名化规则（如手机号保留前三位）；
- **Tags 单独走一遍 `sanitize_tags`**：标签在写入 Span 和传播到下游之前先脱敏，防止标签字段绕过正文脱敏通道漏出敏感信息。

**②.1 字段名、正则、路径到底指什么（前后数据对照）**

- **字段名**：JSON 里冒号左边的 key（如 `password`），冒号右边是值；嵌套字段的路径用点分层级（如 `headers.authorization`）。
- **精确匹配**：`key.lower() in 名单`，名字一模一样才命中；
- **字段名正则**：`re.compile(规则, 忽略大小写).search(键名)`，串里能搜到模式就命中，不要求全等。例如规则 `.*secret.*`，`secret`、`client_secret`、`secret_key` 都命中；
- **路径匹配**：规则和当前路径都按 `.` 拆段，段数相等且每段相等或规则段为 `*` 才匹配，支持通配一段、不跨层。

**例 1：字段名精确匹配（默认名单 `api_key/authorization/password/secret/token`）**

脱敏前：
```json
{ "tool": "login", "username": "tom", "password": "abc123456" }
```
脱敏后：
```json
{ "tool": "login", "username": "tom", "password": "[REDACTED]" }
```

**例 2：字段名正则（应用配置规则 `(?i).*secret.*`）**

脱敏前：
```json
{ "client_secret": "abcdef123", "access_secret_key": "xyz789", "note": "hello" }
```
脱敏后：
```json
{ "client_secret": "[REDACTED]", "access_secret_key": "[REDACTED]", "note": "hello" }
```

**例 3：路径匹配（规则 `headers.authorization`）**

脱敏前：
```json
{ "body": { "authorization": "Bearer xxx" }, "headers": { "authorization": "Bearer yyy" } }
```
脱敏后：
```json
{ "body": { "authorization": "Bearer xxx" }, "headers": { "authorization": "[REDACTED]" } }
```
同名键出现在不同位置，只有指定路径被抹。

**例 4：值正则（字段名不在名单，敏感串混在字符串里）**

脱敏前：
```json
{
  "api_key": "sk-ABCD1234567890abcdef",
  "query": "curl -H 'Authorization: Bearer eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxIn0.SflKxwRJSMeKKF2QT4fwpMeJf36POk6yJV_adQssw5c' https://x.com?token=abc123"
}
```
脱敏后：
```json
{
  "api_key": "[REDACTED]",
  "query": "curl -H 'Authorization: Bearer [REDACTED]' https://x.com?token=[REDACTED]"
}
```
`api_key` 字段名命中精确名单 → 整值替换；`query` 是普通字符串，Bearer/JWT 段整段抹掉，`token=` 带分组正则保留前缀、只掩码值。

**递归判断顺序**：先算当前路径 → 键命中精确/正则/路径任一 → 返回 `[REDACTED]` 不再往下钻；没命中则 dict 递归每个键值、list 递归每项、字符串跑值正则；最后过 `anonymizer` 回调。

**③ 字节预算裁剪（payload 超限处理）**
- `max_payload_bytes`：单 Span 输入输出的字节预算；为 0 表示不限制。
- 处理流程（`process`）：先脱敏 → 序列化成 JSON 算 UTF-8 字节数 → 未超预算直接返回；超预算后：
  1. 可选保留内联媒体裁剪（多模态回显需要时优先保住图片）；
  2. 替换超大体量的媒体内容；
  3. 结构化裁剪：在对象键、列表项、字符串边界上截断，**不把 JSON 切坏**；
  4. 结果包成信封 `{truncated: true, original_bytes, retained_bytes, value: 保留内容}`；信封本身还超预算就继续压缩 `value`，保留截断元数据。
- 裁剪保结构不保全文：宁可内容不完整，也要保证上报报文是合法 JSON。

**④ 内联媒体省略**
- `omit_inline_media`：开启后，`data:...;base64,...` 形式的内联字符串直接替换为省略标记，不把字节带进 Span；
- **默认关闭**：ERA 默认要支持多模态回显，应用方确实无法保留内联媒体时才显式开启（与多模态章节 3.8.2 的识别边界一致）。

**⑤ 调试状态采样与投影**
- `full_state_debug`：是否记录完整内部状态；关闭时用 `semantic_projection` 只投影必要的语义字段，不把整个内部状态对象塞进 Span；
- `full_state_debug_sample_rate`：全量调试状态的采样率（0~1），高流量时只抽样保留；
- `full_state_debug_max_span_bytes`：调试状态单 Span 上限（默认 32KB），`full_state_debug_warning` 控制超限是否告警；
- 采样是最后兜底手段：正常情况先靠裁剪和媒体省略控体积，采样只在流量特别大时按比例保留一部分请求。

**⑥ SDK 自身日志红线**
- SDK 日志和事件统计里禁止记录：Token、Authorization、完整 payload、Base64、媒体字节、完整签名 URL；只记类型、大小、状态、错误分类和截断后的 Trace ID。

### 3.7.3 取舍与面试复述要点

- **为什么脱敏必须在客户端做**：敏感字节一旦进队列、发出去、落进库，服务端再清洗就被动了；就近丢弃最安全。
- **哪些字段不能被裁掉**：身份字段、Span 类型、工具/模型名、状态码、耗时、Token 用量、父子 ID——这些是排查和聚合必需的元数据；裁剪只针对输入输出的业务内容。
- **裁剪和脱敏的顺序**：先脱敏（保证敏感内容不扩散），再裁剪（控制体积）；如果先裁剪，敏感值可能正好留在被保留的片段里。
- **一句话复述**：采集治理就是"开关控制采不采 → 四层匹配脱敏 → 字节预算结构化裁剪 → 媒体可选省略 → 调试状态采样投影 → 日志不碰敏感数据"，全部在 SDK 写入前完成。

**小白术语**
- **脱敏**：把敏感信息替换成掩码（如 `[REDACTED]`），不留明文。
- **裁剪（truncation）**：超预算时按结构边界截断内容，并记录原始/保留字节数。
- **采样（sampling）**：高流量时只按比例上报一部分请求，其余丢弃。
- **语义投影**：不把内部对象原样搬出，只挑排查需要的字段组织成上报结构。
- **PII**：个人身份信息（手机号、邮箱、身份证等）。

## 3.8 多模态附件上传专题（简历第（5）条，重点深挖）

### 3.8.1 背景：为什么不能把 Base64 直接放进 Span

**【问题】** 如果直接把图片/视频的 Base64 放进 Span：
1. 放大请求体、队列内存、数据库存储和列表查询成本；
2. 如果只存对象 Key 而不存结构化引用，平台又不知道媒体位于哪个 Span、属于 input 还是 output、在消息的哪个位置、应该按图片/视频还是文件展示。

**【总体方案（前因后果）】** 采用五段式闭环：

> **结构化媒体描述 + 媒体对象独立上传 + Trace 仅保存稳定引用 + 查询时生成短期访问地址 + 列表使用预计算摘要**

职责拆分：SDK 负责识别、去重、上传和引用改写；服务端负责引用校验、元数据持久化、摘要索引和授权访问；前端只消费标准媒体 DTO，不猜测任意业务字段。

### 3.8.2 四种媒体来源的分类决策

| 来源 | SDK 行为 | 最终 Span | 可恢复性 |
| --- | --- | --- | --- |
| HTTP(S) URL | 不下载、不上传，原样保留 | 保留 `url` | 依赖外部 URL 寿命；长期保存由服务端异步归档 |
| Data URI / 裸 Base64 | 校验大小、解码、SHA-256 去重、上传 | 删除内联 `url`，写入 `reference_id` | 对象未删除时可恢复原始二进制 |
| 已有 `reference_id` | 不上传，生成或合并 attachment | 引用保持不变 | 依赖服务端校验存在性、归属和状态 |
| 本地文件 / Reader | 目标方案走显式流式或分片上传 | 上传成功后写入 `reference_id` | 最适合视频和大文件 |

**识别边界（哪些不识别）**：普通字符串里的 Base64、任意 `image_data` 或业务 Tag 不自动识别；非法 JSON 保持原样不做启发式修改；裸 Base64 小于最小长度阈值不识别（避免误判普通值）；HTTP URL 不下载不上传；已有 reference_id 不上传只补 attachment；`OmitInlineMedia=true` 时上传前省略字节、不产生媒体对象。

### 3.8.3 SDK 上传流程（客户端侧，你参与的部分）

```text
识别标准媒体结构（递归遍历待导出 Span 的 input/output）
  → 预检：类型 / MIME / 大小 / 格式合法性
  → 读入：小文件内存 spool（超阈值落临时文件），计算 size_bytes 与 SHA-256
  → 去重：按内容指纹查成功缓存，命中则复用已有引用，不重复上传
  → 并发上传：有界信号量控制并发（默认 2），支持取消事件中断读取
  → 拿到引用：回写 Span 副本，删除内联 url、写入 reference_id
  → 统计：上传文件数、字节数、去重数、失败数
```

**机制名词**
- **SHA-256 指纹**：把文件内容算成固定长度哈希，内容相同指纹相同，变一个字指纹就变；用于完整性校验和幂等去重。
- **去重缓存**：上传前算指纹，之前成功传过的同内容文件直接复用结果。
- **信号量（Semaphore）**：计数器限制同时进行的上传并发数，防止一下子开太多线程打爆网络和内存。
- **取消事件（cancel event）**：可置位的信号，读取/上传过程中检测到取消就中断退出。
- **对象引用（object_key / reference_id）**：上传到存储后拿到的编号；Span 用引用代替庞大的内联媒体。
- **Spool（假脱机）**：小文件先放内存，超过阈值落临时文件，避免大文件占满内存。

**失败状态与重试**

| 场景 | 处理 | 是否重试 |
| --- | --- | --- |
| 非法结构、MIME、Base64 或超限 | 返回明确参数错误，不发送 Span | 否 |
| 上传 408/429/5xx、网络失败 | 有界退避，遵循受限 Retry-After | 是 |
| 上传 4xx 权限/业务错误 | 停止并输出脱敏诊断 | 否 |
| 上传成功、ingest 失败 | 保留同一引用，仅重试 ingest | 按 ingest 规则 |
| 对象 processing | Trace 可见，列表/详情显示处理中 | 平台异步处理 |
| 对象 missing/blocked | 保留原始 Span JSON，显示不可预览原因 | 按原因补偿 |

**关键约束**：只有媒体达到可引用状态后才 ingest Span；Reader 不可重放时不做透明重试；上传/并发/重试/定时器都必须有界并受 context 控制。

### 3.8.4 reference_id 与附件协议

- **当前生成逻辑**：`content_hash = SHA256(媒体二进制)`，`trace_hash = SHA256(trace_id)`，`reference_id = "era_media_" + trace_hash 前 8 位 + "_" + content_hash`。
- **去重语义**：同一 Trace、相同媒体、不同 Span 或 input/output 重复，得到相同 reference_id；不同 Trace、相同媒体得到不同 reference_id；不能从 reference_id 反推 Trace ID 或内容。
- **Attachment（客户端关系声明）**：随 Span 提交，记录 `field`（input/output）、名称、类型、对象 Key、位置；同一 Span 多个同类型媒体目前主要靠 reference_id 关联，目标协议增加 `json_path` 和 `ordinal`。
- **目标引用模型（服务端方向，了解即可）**：长期不应让客户端生成的对象 Key 直接等同平台实体 ID；媒体服务返回不可解释、租户隔离的 `reference_id`，服务端维护 `reference_id → storage_key` 映射；幂等键用 `workspace_id + sha256 + media_type`；`reference_id` 是稳定逻辑身份，`storage_key` 是可迁移物理路径——对象换 Bucket 只更新映射，历史 Span 的引用不变。

### 3.8.5 服务端存储三层模型（方案侧，理解通用设计）

> 这部分是服务端设计，面试作为"理解平台方案"讲，不要说成自己实现。

通用公式：**一个表存对象资料，一个表存对象间引用关系，一个表存高频页面的摘要投影**。前两者保证正确性，摘要表用冗余数据换读取性能。

| 层次 | ERA 结构 | 负责的问题 |
| --- | --- | --- |
| 对象资料表 | `media_object` | 媒体是什么、属于哪个 workspace、存在哪里、当前状态是否可用 |
| 引用关系表 | `trace_media_ref` | 哪个 Trace 的哪个 Span，在 input/output 的哪个 JSON 位置使用了该媒体 |
| 摘要投影表 | `trace_summary` | 列表页快速读取摘要、媒体数量、首媒体和处理状态 |

- **media_object 状态**：`uploading → processing → ready → failed/deleted`；安全扫描状态独立：`pending → safe / blocked / failed`。`ready` 只说明处理完成，`blocked` 即使存在也应阻断展示。能否进入新 Trace 要同时满足权限、可引用状态、类型和安全策略。
- **trace_media_ref**：一行代表"某次 Span 在精确位置引用某媒体"的关系；同一 reference_id 可对应多行（一张图同时出现在 Agent Span 和 Model Span，或被多个 Trace 使用）。**要区分媒体对象数和引用数**：对象只有一个，关系可以有多条。
- **Attachment vs trace_media_ref**：Attachment 是 SDK 提交的客户端候选声明；服务端不能只信 Attachment，还要验证 payload 对应位置确实存在该引用、对象属于当前 workspace、状态允许、类型一致，再把标准化结果写入权威关系表。
- **trace_summary 是冗余派生数据**：媒体数量、类型、首图都能从权威数据重新计算；价值是把列表查询从"加载明细并聚合"变成"读一行摘要"。摘要异步生成要有补偿任务；摘要延迟不能阻塞详情可见；摘要错误从权威数据重建，不在旧计数上累加。
- **生命周期**：删除 Trace 不能立即物理删文件（可能被其他 Trace 引用）；按引用计数/反向索引判断，引用归零后进延迟删除队列，保留期后再次确认无引用才删对象并标记 deleted；上传成功但无任何 Trace 引用的孤儿对象按较短 TTL 回收。

**这套模板为什么通用**：IM 的文件/消息、云文档资源、订单商品、Feed 图片视频、文件系统目录快捷方式，都是"对象可被多处引用 + 列表读取远多于修改"，都可以套对象表/关系表/摘要投影三层。

**适用边界**：对象只被一条记录用时可直接存外键；规模小、列表 QPS 低时可实时聚合；摘要不能容忍短暂不一致就同步更新或直查权威数据；摘要表不能用来决定对象能否删除。

### 3.8.6 查询回显：列表与详情分离（方案侧）

**【问题】** 列表页一次展示几十条 Trace，不能每条都加载完整 Span 和媒体；详情页又要完整还原过程。两条链路目标不同。

**【后端职责划分】**
- **Ingest 写入端**：接收 SDK 数据、校验、标准化并持久化；
- **Query 读取端**：按页面需求查询、权限校验、组装 DTO；
- **媒体服务**：管理上传、元数据、状态、权限和临时访问地址；
- **异步任务**：摘要、缩略图、安全扫描、转码、补偿；
- **存储层**：权威数据和真实二进制。

**【列表链路】** 查 Trace 主索引 + 批量读 `trace_summary`，必要时按前 N 个引用查关系表；媒体服务校验权限生成短期缩略图 URL；DTO 只带摘要、媒体数量、首图和状态。

**【详情链路】** 按 `workspace_id + trace_id` 读全部 Span + 关系表 + media_object；校验用户对 Trace 和媒体的权限；生成 5~15 分钟有效的 preview/download URL 附加到 DTO。**摘要不是详情的权威来源**，摘要延迟或失败不影响详情展示。

**【关键设计取舍】**
- **DTO 不是数据库实体复制**：`storage_bucket / storage_key` 是内部信息，不暴露前端；临时签名 URL 只进 DTO，不写回 Span 或 media_object；
- **会话查询与媒体解析解耦**：详情接口只返回文本、Span 和轻量 `media_refs`，不返回真实媒体 URL；页面先渲染文本和占位，资源进入视口后再批量 resolve；媒体服务慢或部分失败不阻塞正文首屏；
- **前端不做权限判定**：权限必须在服务端签发临时 URL 前完成；前端不接触 Bucket/Key，也不按内部 Key 拼 URL；
- **部分成功**：resolve 批次允许部分成功，单项 `NOT_FOUND / FORBIDDEN / PROCESSING / UNSUPPORTED` 只更新对应卡片，不丢弃其他成功项；短期 URL 过期或首次 401/403 最多自动重新 resolve 一次，不无限刷新。

**小白术语**：**DTO（Data Transfer Object）** 接口传输结构，后端按前端需要裁剪组合，不是数据库表的直接复制。

### 3.8.7 大文件分片上传（高阶能力，当前未实现，不要说成已做）

**【背景】** 普通 multipart 一次请求发完整文件，只适合小媒体；20~500 MiB 的视频/音频需要分片。

**【协议流程（方案）】**
1. `initiate` 创建上传会话：拿 `upload_id`、分片大小、预签名 part URL；
2. 并发 2~4 上传分片：每片 PUT 拿 ETag；
3. `complete`：按片号升序提交片号 + ETag 列表；服务端合并并校验大小与整体 SHA-256；返回 `reference_id + ready`；
4. 失败/取消 `abort`。

**要点**
- 分片按二进制 offset/length 读取，用 SectionReader 等按偏移读，**不先生成一个巨大 Base64 字符串再切**；
- 某片失败只重试该片，不从头重传；并发、缓冲、goroutine/线程必须有界；
- 安全重试前提：数据源可 Seek（ReadSeeker）、可按 offset 重读（ReaderAt），或提供 `Open` 回调重新打开；不可重放的 Reader 不能静默重试，否则可能从错误偏移继续读，触发完整性校验失败；
- 状态机：`initiated → uploading → completing → ready`，可转 `aborted / expired / failed`；除 ready 外都不能生成可写入 Trace 的引用；
- 只有 complete 返回 ready 且引用、大小、SHA-256 与声明一致时，SDK 才返回上传结果并改写 Span；initiate 成功、单片成功、对象已合并都不等于媒体可引用。

**面试边界**：简历和手册里只说"了解分片上传协议设计"；当前 Python SDK 实现的是普通上传 + 去重 + 有界并发，分片是规划中的高阶能力。

### 3.8.8 可观测指标（了解即可）

识别量与入口分布、上传成功率与错误分类、上传流量字节数、上传延迟、去重收益、扫描/转码/封面队列积压、摘要延迟、预览错误原因。SDK 日志只记录类型、大小、状态、错误分类和截断后的 Trace ID。

## 3.9 Agent 评测实习部分

**【背景】** Agent 输出不确定，需要固定一批 Case 离线跑，看新版本有没有退化、失败在哪一环。

**【你参与的工作】**
- 整理真实 Case 并按场景分类，补充预期结果与验收标准；
- 配置平台评估器执行离线评测；
- 记录逐样本结果与失败原因，归类问题类型并跟进闭环；
- 协助输出评测报告。

**【边界】** 评估器本身（规则/LLM 评判逻辑）是平台侧能力；你做的是评测集建设、评估器配置、结果归因，不是训练评判模型或开发评估器框架。本地项目里自研的分维度评估器属于个人学习项目，与实习平台是两回事，讲的时候分开。

---

# 4. 个人项目专题：DataOps Copilot（前因后果深入讲）

## 4.1 Agent 编排（LangGraph / ReAct / Tool Calling）

**【背景与问题】** 诊断 Agent 需要根据工具返回的新信息不断调整下一步，还要支持人工审批、多轮恢复、同会话串行；如果手写 while 循环，这些状态和分支都要自己管，容易乱。

**【方案与取舍】** 用 LangGraph StateGraph 把循环显式建模成图和状态：

- **State**：TypedDict，节点间传递的全部上下文（消息、意图、工具结果、审批状态）；
- **节点 Node**：Python 函数，读 State、改 State、返回更新；
- **边 Edge / 条件边**：节点流转；条件边根据 State 决定下一个节点；
- **Checkpointer**：持久化 State，支持中断恢复、多轮会话。

**项目节点分工**：`intent` 判断意图（可选）→ `model` 模型决策 → `approval` 高危工具人工审批 → `tools` 执行工具；条件边映射到 `approval / tools / end`。

**ReAct 循环**：Thought（思考）→ Action（调工具）→ Observation（看结果）→ 再思考，直到最终答案。事件分 `ACTION / OBSERVATION / ERROR / FINAL_ANSWER`。

**ReAct vs Function Calling**：Function Calling 是模型按 schema 输出一次结构化调用意图，框架执行后回传；ReAct 强调多轮推理-行动交替，中间有显式思考链。LangGraph 把这个循环建成图，便于加审批、断点、分支。

**追问与取舍**
- **为什么不用纯手写循环**：图结构更清晰，审批、恢复、串行、扩展分支都有现成机制；底层事件循环思想简易版也实现过。
- **Checkpoint 存什么**：消息历史、中间结果、意图与审批状态等图 State；不存敏感凭证。生产用 PostgreSQL Saver，本地可用内存 Saver。
- **人工审批**：高危工具进 approval 节点图中断，生成审批请求持久化；通过/驳回后带 thread_id 恢复；驳回走拒绝分支。审批超时要有默认策略（驳回/转人工）和状态记录。
- **同会话串行**：同一 thread 可能被并发触发，用 PostgreSQL `pg_try_advisory_lock(thread_id 哈希)` 会话级互斥；拿到锁才执行，结束 `pg_advisory_unlock` 释放。为什么不用行锁：这是会话级互斥，不对应某一行数据，咨询锁按整数键序列化同一 thread，粒度合适。
- **工具错误分层**：参数错误回喂模型修正；临时故障有限重试；权限/白名单拒绝不重试；未知错误记 ERROR 事件按策略中止或降级；每层写审计事件。

**小白术语**：**编排** 决定先做什么后做什么、什么条件走哪条路；**中断/恢复** 流程挂起等人确认，之后从断点继续；**乐观锁/悲观锁** 见 4.3。

## 4.2 工具系统（本地 Tool / MCP）

**【背景与问题】** 工具既有写在自己代码里的本地函数，也有部署在外部服务上的远程能力；上层 Agent 不应关心工具来源差异。

**【方案】** 对内定义统一工具接口（名称、参数 schema、执行方法）；本地 Tool 直接注册函数；MCP Tool 通过 Client 远程 `list_tools` 发现，再适配成同一套定义，执行走 `call_tool`。

**MCP（Model Context Protocol，模型上下文协议）**：标准化 Agent 与外部工具/资源/提示的接入方式；工具方按协议暴露能力，Agent 用统一客户端发现调用，类比 USB 标准接口。

**工具发现流程**：连接 server → `list_tools` 拿工具名/描述/参数 schema → 去重注册 → 模型选择 → `call_tool` 传参 → 结果回喂。

**工具治理**：白名单（只暴露当前场景允许的工具）、权限校验（按角色/会话判断）、参数校验（Pydantic schema）、执行审计（工具名、参数摘要、结果、耗时、成败进轨迹和链路）；敏感参数审计日志脱敏。

**项目对应**：`MCPTool / MCPCallToolResult / MCPClient(Protocol) / MCPToolAdapter`；`refresh_definitions` 拉远程工具去重，`definitions` 暴露给模型，`execute` 发起远程调用。

## 4.3 异步任务与数据一致性（后端可靠性）

### 4.3.1 分层架构

**【背景】** 后端代码不堆在一个文件里，按职责分层：

- **API 层**：路由、请求/响应模型、鉴权、参数校验；
- **Service 层**：业务编排、事务边界、调用领域服务；
- **Repository 层**：封装数据库读写，隔离 ORM 细节。
- **依赖注入（DI）**：不自己 new 依赖，把仓储/客户端当参数传入；测试时可换假实现。

项目对应：FastAPI + Pydantic + SQLAlchemy 2 + Alembic 迁移。

### 4.3.2 任务状态模型

**【背景】** 任务可能重试、Worker 可能失联，需要把"主记录 / 每次尝试 / 过程事件 / 最终结果"分开：

- **Task**：业务任务主记录，当前状态、版本号；
- **Attempt**：Task 的每次执行尝试，带租约；
- **Event**：过程事件（排队、开始、工具调用、失败、完成）；
- **Result**：最终结果或错误信息。

类比：Task 是工单，Attempt 是每次派人处理，Event 是打卡记录，Result 是最终交付物。

### 4.3.3 乐观锁

**【问题】** 两个 Worker 同时更新同一任务状态会互相覆盖。

**【方案】** 记录带 `version`，更新时 `WHERE id=? AND version=?`；影响行数为 0 说明被并发改过，放弃本次更新并重试或报冲突。适用冲突不频繁、短事务；读多写少的状态更新很合适。

**名词**：**悲观锁** 先锁住再改，认为冲突一定发生；**乐观锁** 先改，提交时检查有没有被别人改过，认为冲突很少发生。

### 4.3.4 幂等

**【问题】** 同一请求重复到达、消息重复投递，不能重复建单/重复执行。

**【方案】** 用幂等键（唯一业务标识）去重：第一次落库，重复请求直接返回已有结果。消费侧也要幂等，因为队列是至少一次投递。

### 4.3.5 租约 + 心跳

**【问题】** Worker 执行到一半挂了，任务不能一直卡住；还要区分"还在跑"和"死了"。

**【方案】**
- Worker 领取任务时生成 `lease_token` 写入 Attempt，获得执行租约；
- 执行期间定期发心跳刷新租约；
- 租约超时未心跳，判定失联，任务释放回队列重新调度；
- 完成/失败时带 `lease_token` 校验，只有持锁 Worker 能终结该 Attempt。

### 4.3.6 Transactional Outbox（事务发件箱）

**【要解决的问题】** 先写库再发消息，两步不原子：DB 成功但 MQ 发送失败会丢消息；先发 MQ 后写 DB 会出现"消息到了但业务不存在"。数据库事务和 MQ 发送无法纳入同一个事务，存在双写不一致。

**【方案】** 业务数据和一条待发消息（Outbox 记录）在**同一个本地事务**里落库；后台调度器轮询未发布记录，发成功标记已发布，失败按重试策略退避重试。消息不会因发送失败丢失。

**投递语义**
- **至少一次（at-least-once）**：保证送到，但可能重复，消费方必须幂等；
- **至多一次（at-most-once）**：可能丢，但绝不重复；
- **恰好一次（exactly-once）**：不丢不重，成本很高，多数系统靠"至少一次 + 消费幂等"逼近。

**代价**：多一张表和轮询；消息有秒级延迟；需要重试和积压监控。

**项目对应**：`OutboxRepository`（列未发布/标记发布/标记失败）、`TaskOutboxDispatcher.dispatch_once`、`OutboxRetryPolicy`（退避时间、次数耗尽判定）；`beat_app.py` 定时扫描。

### 4.3.7 Celery + Redis

- **Celery**：Python 分布式任务队列框架，负责任务排队、分发、重试、定时；**Redis** 作 Broker 存队列；**Worker** 消费执行；**Beat** 定时调度。
- 任务重复执行：依赖业务幂等键 + 状态机防重；重试只针对可恢复错误。

### 4.3.8 异步 I/O 基础

- **事件循环**：单线程调度员，任务等 I/O 时挂起去干别的，结果回来再继续；
- **协程**：用户态轻量执行单元，切换成本低于线程；
- **I/O 密集**（等接口/查库/调模型）适合异步；**CPU 密集**才需要多进程；
- 协程里不要做同步阻塞调用，会卡住事件循环；同步仓储操作放独立线程（`AsyncioThreadRunner`）。

## 4.4 RAG 检索增强

**【背景与问题】** 模型凭记忆可能编造（幻觉）；需要先从知识库查出相关资料，再让模型依据资料作答。

**【全链路】** 文档 → 切块 → Embedding 向量化入库；提问时召回候选 → 重排 → 相关片段塞进 Prompt → 生成答案附引用；证据不足时拒答。

### 4.4.1 切块（Chunking）

文档太长不能整篇塞模型，切成小块；相邻块保留重叠（overlap）避免切断一句话。块过大噪声多，过小语义不完整；表格、代码特殊处理。

### 4.4.2 语义召回（pgvector）

文本经 Embedding 变向量入库 pgvector；查询向量算余弦相似度取 Top-K。擅长语义相近、用词不同的匹配（"宕机"对"服务挂了"）。

**名词**：**余弦相似度** 衡量向量方向接近程度，越接近 1 越相似；**pgvector** PostgreSQL 的向量检索扩展；**Top-K** 取最靠前 K 条。

### 4.4.3 关键词召回（BM25）

经典关键词相关性算法，基于词频（TF）、逆文档频率（IDF，越少见的词越有区分度）和字段长度归一化；适合专有名词、编号、精确术语。向量检索不懂精确关键词，两路互补。

### 4.4.4 混合检索 + RRF 融合

两路召回各自排序后用 **RRF（倒数排名融合）**：`score = Σ weight / (k + rank)`，k 通常取 60；`rank` 是名次，越靠前分母越小得分越高。

**为什么不用相似度分数加权相加**：两路分数量纲不同、不可比；加权要调权重且对尺度敏感；RRF 只依赖排名，鲁棒性更好。

项目对应：`HybridRetriever`，`rrf_k=60`，语义/关键词各有权重。

### 4.4.5 Rerank 重排

召回追求快和全；重排用更重的 Cross-Encoder/外部 Rerank 模型对候选与查询逐条精排，取最相关几条。项目用 `RerankingRetriever` + `RerankProvider` Protocol 适配外部服务。

### 4.4.6 引用生成与拒答

答案每个结论标注来源片段 ID；证据不足时明确拒答/说明"无足够依据"，不编造——这是控制幻觉的关键手段。

### 4.4.7 RAG 评测指标

- **Recall@K**：相关文档有没有进前 K 条（漏没漏）；
- **Precision@K**：前 K 条里多少真相关（挑得准不准）；
- **MRR**：第一个相关文档排名的倒数，越靠前分越高；
- **引用准确率**：引用片段是否真支撑结论；
- **忠实度（Faithfulness）**：每个说法是否都有证据支撑。

检索效果差按层排查：切块问题 / Embedding 不匹配 / 召回漏了 / Rerank 排错。

## 4.5 Agent 评测

**【背景】** 把"表现好坏"拆成可量化维度，用评测集离线跑对比，发版门禁拦截退化，定位失败环节反哺优化。

### 4.5.1 评测维度（项目实际实现）

| 维度 | 评估什么 | 实现方式 |
| --- | --- | --- |
| Intent 意图 | 识别意图是否正确 | 规则比对 |
| Tool Selection 工具选择 | 漏选/多选/禁用工具 | 工具集合 Counter 比对 |
| Tool Arguments 工具参数 | 参数是否正确 | 规则/归一化比对 |
| Evidence 证据引用 | 引用是否充分、正确 | 规则 + 证据校验 |
| Trajectory 轨迹 | 序列顺序、首个偏离点、超次数、重复调用 | 规则比对期望序列 |
| Quality 答案质量 | 开放式答案对错、忠实度 | LLM-as-judge 结构化打分 |

**补充**：首个偏离点 = 从期望轨迹第几步开始走偏；参数签名归一化 = 先统一大小写/空格/顺序差异再比对，避免无意义不匹配。

### 4.5.2 规则评估器 vs LLM 评判器

- **规则评估器**：确定性、可复现，适合有标准答案的环节（意图、工具序列、参数、证据）；
- **LLM 评判器**：按评分 rubric 和结构化 schema 对开放式答案打分，能处理自然语言；
- 互补：规则兜底硬指标，LLM 评价主观质量。

项目对应：`StructuredAgentQualityJudge` 注入问题、候选答案、证据、参考答案，按 Pydantic 输出模型取评判结果，记录 Token 用量。

### 4.5.3 评测集流程与 LLM 评判偏差

- **流程**：收集真实 Case → 场景分类 → 补预期结果（意图/工具序列/答案/证据/验收标准）→ 版本化 → 离线评测 → 逐样本记录结果和失败原因 → 归类跟进闭环 → 版本间回归对比。
- **LLM-as-judge 常见偏差**：位置偏好、长度偏好、从众、模型自评偏好。
- **控制**：固定 rubric、结构化输出、少量示例、双评判/抽样人工复核、同批 Case 跨版本用同一评判配置、记录评判模型和用量。
- **失败归因闭环**：失败样本按阶段归类（意图错/工具选错/参数错/检索弱/模型答偏/证据不足），对应调 Prompt、补工具、修参数校验、补知识库、改 Rerank。

## 4.6 可观测体系（项目侧）

用 OTel 串联 API、Celery、LLM、Tool、RAG 各 Span；Trace ID / Span ID / Attempt ID 贯穿全链路。Model/Tool/Retriever/Embedding 各环节的输入输出、Token、延迟、错误都留痕，便于回放和定位。

## 4.7 测试与质量门禁

- **测试分层**：单元测试（pytest）→ 接口自动化（Postman/httpx）→ UI 自动化（Playwright）；测试替身 mock/fake/stub 隔离外部依赖。
- **项目数据**：102 个测试文件、370+ 用例、31 个接口操作、85% 覆盖率门禁；ruff（lint）+ mypy（类型检查）。
- **覆盖率误区**：覆盖率只衡量代码被执行过，不衡量断言质量；高覆盖 ≠ 无缺陷。门禁设下限防退化，配合关键路径用例和断言质量。
- **缺陷归因**：从现象定位层级（前端/接口/数据/上游依赖），复现 → 定位根因 → 修复 → 回归；记录模块和频次，反哺用例补充。

---

## 5. 后端与存储基础八股

### 5.1 PostgreSQL / 索引 / 事务

- 关系型数据库，ACID 事务；索引常用 B+ 树（矮胖、磁盘读写少、有序支持范围查询、叶子链表方便遍历）；
- 隔离级别：读未提交 / 读已提交 / 可重复读 / 串行化，对应脏读、不可重复读、幻读；
- 索引不是越多越好：占空间、拖慢写入，按查询模式建。
- **ACID**：原子性（全成或全回滚）、一致性（约束不被破坏）、隔离性（并发事务互不干扰）、持久性（提交后不丢）。
- **MySQL 边界**：主力 PostgreSQL，MySQL 了解通用表结构、索引和事务，没做过深度调优。

### 5.2 Redis 典型用途

任务队列 Broker、缓存、会话/锁。
- **穿透**：查不存在的数据，缓存和 DB 都没有 → 布隆过滤器/空值缓存；
- **击穿**：热点 key 过期瞬间大量打到 DB → 互斥重建/不过期；
- **雪崩**：大量 key 同时过期 → 过期时间加随机、分级缓存。

### 5.3 SQLAlchemy 2 / Alembic

SQLAlchemy 是 ORM（用 Python 对象/类操作表，少写裸 SQL），2.0 风格用 Core + 类型注解；Alembic 做 schema 版本迁移（建表、改字段、回滚）。

### 5.4 HTTP / RESTful

方法：GET 查 / POST 增 / PUT 改 / DELETE 删；状态码 2xx 成功、4xx 客户端错、5xx 服务端错；Token 鉴权；超时与重试；GET/PUT/DELETE 天然幂等，POST 不幂等，写接口用唯一业务键保证重复调用结果一致。接口调试用 Postman / httpx。

### 5.5 Docker Compose

Docker 把程序和依赖打成轻量容器；Compose 用配置文件把应用、PostgreSQL、Redis 多容器一键起停。项目 `docker-compose.yml` 本地起依赖。

### 5.6 Git / Linux / Shell

- Git：分支模型（feature/dev）、提交、rebase/merge、冲突解决、Code Review；rebase 把分支提交变基到最新主干，merge 两条分支合并。
- Linux/Shell：文件查看、进程/端口、日志过滤 grep、权限、环境变量；能写简单脚本起服务、跑任务。

### 5.7 进程 / 线程 / 协程

进程是资源分配单位，线程是调度单位；协程是用户态轻量线程，事件循环调度，I/O 等待让出，切换成本低。I/O 密集用协程/异步，CPU 密集用多进程。

### 5.8 设计模式（项目用到的）

- **Protocol 接口抽象**：工具/MCP/仓储/评判器可替换；
- **适配器**：MCP 工具适配本地统一工具接口；
- **策略**：重试策略、检索权重；
- **依赖注入**：依赖参数传入，便于测试替换。

---

## 6. 高频模拟面试问答

### 6.1 实习深挖

**Q1：先介绍一下你实习做的 ERA 平台是什么。**
> ERA 是面向 Agent 场景的 Trace 采集与上报平台，把一次 Agent 运行里的模型调用、工具、检索、技能等环节记录成 Trace/Span，供线上排查、效果分析和评测回看。Python SDK 依赖开源 CozeLoop 包，但只复用它的公开类型和框架回调兼容；Span 存储、序列化、调度器和导出器这些上报运行时是 ERA 自研的，平台身份字段、采集治理、跨服务传播和多模态扩展也都在 SDK 层补齐。我参与的是 Python SDK 客户端侧：Span 模型字段、框架回调埋点、上报队列与重试、采集治理，以及多模态附件的识别、去重、上传和引用改写。

**Q1-1：先讲一下开源链路追踪 SDK 一般是怎么把 Span 报上去的？**
> 分六段：创建 Span（生成 trace_id/span_id/parent_id，记开始时间和类型）→ 上下文绑定（当前 Span 存 ContextVar，子 Span 自动取父）→ Span 结束写输出和状态 → Processor 有界队列攒批 → Exporter 序列化成报文 POST 到 ingest → 结果判定，可重试错误退避重试，不可重试直接记失败，进程退出前 flush 排空。CozeLoop 就是 OTel 风格的这套结构。

**Q1-2：既然开源能用，为什么 ERA 还要改造？**
> 开源解决通用链路追踪，ERA 有七类对不上的需求：一是租户身份，每条 Trace 带 workspace_id/agent_id/region 和 user/thread/session/message 字段；二是 12 类 Span 和容器/动作语义分层；三是采集合规治理，脱敏、裁剪、媒体省略、采样；四是隔离 Header 做跨服务传播，不污染业务已有链路；五是多模态识别、去重、并发上传和引用改写；六是 accepted/request_id/logid 这套上报结果回读；七是批量、队列、重试策略要自己可控。这些是平台核心差异点，不能被开源版本节奏绑定。

**Q1-3：改造有哪几条路线？ERA 为什么选现在这条？**
> 三条：Fork 副本自己改（彻底但上游难合并、维护两套）；纯薄 Wrapper（代码少但策略被开源绑定、内部 API 升级易碎）；兼容适配 + 自有运行时（实际选择）。ERA 依赖 cozeloop 包，RawSpan 继承它的公开 Span 类型只为框架回调识别兼容，adapter 层保留开源风格命名；但 Span 存储、编码、Dispatcher、Exporter 全部自研。这样关键策略和扩展能力在自己手里，又复用了开源已验证的接口形状，迁移成本低；代价是序列化和调度器要自己维护。

**Q1-4：顺着代码讲一遍 ERA SDK 一次上报的完整链路。**
> 初始化 Client 校验配置、建 httpx client，adapter 组装上传器→导出器→调度器；new_trace 开 Trace 并归一化身份字段、激活上下文；start/xxx_span 建卡片、继承父 ID；set_input/output 时过 CapturePolicy 脱敏裁剪；finish 后 on_span_end 把 encode_span 序列化结果入队；Dispatcher 有界 deque 攒批；HttpExporter POST ingest，错误分类——408/429/5xx/网络失败按 Retry-After 退避、0.1s 起上限 5s、有限一次重试，4xx 和序列化错误不重试；批次里先由 MediaUploader 完成媒体上传和引用改写；最后 ReportResponse 回读 ok/accepted/request_id/logid，退出前 flush、close 排空并关连接。

**Q1-5：RawSpan 为什么要继承开源的 Span 类？运行时策略是不是也走开源？**
> 继承只做类型兼容：框架回调按 Span 接口形状识别对象，继承后旧接入方式和 Callback 不用改。运行时策略不走开源——reporting 模块是 ERA 自有的 Span 存储和 ingest 编码，序列化、入队、调度、导出、重试判定都在自有代码里；开源包里只取公开类型，不调用它的内部媒体转换和运行时策略。

**Q2：为什么 Agent 需要 Trace 可观测？直接看最终答案不行吗？**
> Agent 链路长、输出不确定，只看最终答案无法定位是意图判断错、工具选错、参数错、检索弱还是模型答偏。必须在每个环节留痕：走了什么路径、调了哪些工具、输入输出是什么、耗时和 Token 多少、哪里失败，才能排查和回归。

**Q3：Trace 和 Span 是什么关系？12 类 Span 怎么分？**
> 一次完整调用是一个 Trace，每个环节是一个 Span，Span 有父子关系、时间、输入输出、标签和状态。按职责分容器 Span（Agent/Chain/Skill，表达业务边界归属）和动作 Span（Model/Tool/Retriever/Prompt/Embedding/CLI，记录执行事实）。容器不复制子 Span 内容，避免重复存储和权威歧义。

**Q4：容器 Span 和动作 Span 为什么要分开记？**
> 容器回答"这组动作属于什么业务过程、整体输入输出和耗时"，动作回答"这一步具体调了什么、参数结果如何"。如果容器把子 Span 内容都复制一份，Trace 体积膨胀，还会出现两份数据不一致、不知道哪份权威的问题。边界 Span 只存自身初始输入和最终产物，细节留给子 Span。

**Q5：Agent、Chain、Skill 三种容器怎么区分？**
> 看本质：Agent 是目标执行，有独立目标和上下文，能根据中间结果动态规划或委派；Chain 是流程执行，按既定步骤、分支、循环、重试规则跑；Skill 是能力契约，向上暴露可命名的专业能力，带身份、版本、来源和触发原因。判断顺序：能自主完成开放目标→Agent；是可复用专业能力→Skill；是可命名编排流程→Chain；都不满足就直接记动作 Span，不硬套容器。

**Q6：Model Span 里 input.tools 和 output.tool_calls 有什么区别？**
> input.tools 是调用前给模型的候选工具说明书（名称、描述、参数 Schema），回答"有哪些工具可选"；output.message.tool_calls 是模型本次生成的具体调用意图（选中的工具名 + 实参），回答"这次实际选了哪个、传什么参"。前者是能力声明，后者是调用实例，Tool Span 才记录真实执行。

**Q7：工具调用链怎么串起来？**
> 靠 tool_call_id：Model 1 output 的 tool_calls[*].id = Tool Span 的 tool_call_id = Model 2 input 里 role=tool 消息的 tool_call_id。这个 ID 把模型请求工具、工具真实执行、结果回填模型三个阶段关联起来。媒体改写不能破坏这条关联。

**Q8：Callback 埋点是怎么回事？为什么不手写 StartSpan？**
> 利用框架生命周期回调：OnStart 创建 Span、写 Input、记开始时间、建 parent_id；OnEnd 写 Output、记结束时间、结束 Span；OnError 记失败。这样业务方不用手写每段起止，也不容易遗漏结束或错误路径，还能直接拿到框架标准输入输出，保留 AI 语义。一次组件至少开始和结束两个事件。

**Q9：既然有 Callback 了，为什么还要接 OTel？**
> 四点：复用服务已有 HTTP/RPC/DB/MQ 埋点；用 traceparent 把 Agent 服务、模型网关、工具服务、沙箱串到同一 Trace；区分 Agent 自身耗时和下游网络/网关耗时；用通用标准避免锁定单一观测后端。Callback 提供 AI 语义，OTel 提供通用 Span、批处理和跨服务传播，两者配合。

**Q10：OTel 的 Span 是等整条 Trace 结束才上报吗？**
> 不是。每个操作开始创建、结束完成；Processor 收集已结束 Span，按数量或时间窗口批量交 Exporter，不等根 Span 和整条 Trace 完成。子 Span 可以先于父 Span 到达，上报顺序不等于执行树顺序，靠 trace_id/span_id/parent_id 重组拓扑。

**Q11：上报链路怎么保证可靠？**
> 有界内存队列防内存膨胀且线程安全；批量打包减少请求数；错误分类重试——可重试的 408/429/5xx 和网络失败有限重试，4xx 权限/参数和序列化错误不重试；按 Retry-After 或指数退避并设上限；短进程退出前 flush/close 排空缓冲；采集侧失败有限重试 + 本地 JSONL 落盘断点续传。注意这是进程内有界队列，不是消息队列。

**Q11-1：采集治理为什么要做？SDK 里是怎么落地的？**
> 四类风险：合规隐私（密钥、Token、PII 跟着 Span 落库）、体积（长日志/Base64 撑大请求体和存储）、成本噪音（全量采集内部调试状态）、开源默认只忠实记录不做治理。落地是一个 CapturePolicy：输入输出开关；脱敏分字段名精确、字段名正则、JSON 路径、值正则四层匹配，命中替换 [REDACTED]，标签单独再过一遍脱敏；超字节预算时在对象/列表/字符串边界结构化裁剪，包 truncated 信封，不切坏 JSON；内联 Base64 可配置省略；调试状态按采样率和单 Span 上限保留；SDK 自身日志不碰 Token、Authorization、完整 payload 和媒体字节。顺序上先脱敏再裁剪，身份、类型、状态、耗时、Token 用量这些元数据不参与裁剪。

**Q11-2：跨服务传播为什么需要？ERA 怎么做到不污染已有链路？**
> 一次请求跨 Agent 服务、模型网关、工具、检索多个进程，不带链路标识下游就是孤岛。ERA 用 ContextVar 在进程内管当前 Span；SpanContext 里双 ID 并存——业务 trace_id 给对账，propagation_trace_id 给 W3C 格式传播。线上注入走隔离头 x-era-flow-trace，只追加自己的信封，不动业务已有的 traceparent/baggage；提取时先认隔离头，再回退标准 traceparent 和旧格式，非法就返回 None、独立成 Root。身份信息走白名单 baggage（user/thread/session/message），限键值长度和总字节，防止敏感字段和过大请求头扩散。

**Q11-3：什么是短进程？为什么退出前必须 flush/close？**
> 长进程是常驻服务（API/Worker），队列没发完的数据进程活着迟早能发；短进程是跑完就退的一次性程序（脚本、CLI、Hook、定时任务单次执行、Serverless），主流程结束立刻退出，内存队列里没发出的 Span 会随内存一起丢。所以退出前 flush() 排空队列，close() 关 HTTP 连接，close 超时取消待处理上传；来不及上报的先落本地 JSONL，下次进程起来断点续传。

**Q11-4：ContextVar 为什么能做到线程/协程隔离？**
> ContextVar 本身不存值，只是钥匙；真正的键值对存在每个执行流各自绑定的 Context 快照字典里。线程关联一个 Context，asyncio Task 创建时 copy_context 复制一份父快照绑到任务上；get 时从当前执行流的 Context 取值。Context 不可变，set 复制出新 Context 替换条目，token 记录旧值、reset 还原；子任务改自己副本不影响父任务。普通全局变量全进程一份必串；ThreadLocal 只隔离线程，同线程内协程共用；ContextVar 线程和协程都隔离。注意它不隔离普通共享内存，也不是跨任务传值通道。

**Q11-5：Dispatcher（Processor）和 Exporter 有什么区别？**
> Processor/Dispatcher 管调度：已结束 Span 入有界队列、按数量/时间攒批、决定何时交导出、队列满拒绝；Exporter 管导出：组报文、带鉴权发 HTTP、按状态码归类失败、构造可重试错误。ERA 里 EraDispatcher 对应 Processor 角色，EraHttpExporter 对应 Exporter；序列化 encode_span 在两者之间。名字上 OTel/CozeLoop 叫 Processor，ERA 叫 Dispatcher，职责对齐。

**Q11-6：租户功能是不是就是 Trace 里加个 workspace_id 给服务端解析？**
> 方向对但不止加字段：客户端 Config 初始化必填 workspace_id/agent_id 并校验，region 推导 ingest 地址；每个 Span 创建时继承工作区，TraceConfig 带 user/thread/session/message 身份；编码时这些字段连同 Bearer token 一起上报；服务端按 workspace 做数据隔离和权限校验，再按 agent_id 区分应用。隔离判定在服务端，客户端只带标识和令牌，不能自己跨空间读数据。

**Q11-7：CozeLoop 和 OTel 是什么关系？手动/自动埋点是按 SDK 分的吗？**
> OTel 是厂商中立开放标准+生态，Span 是通用操作概念，后端可换任意兼容实现；CozeLoop 是面向 LLM/Agent 的专用追踪 SDK/产品，概念骨架借鉴 OTel，但有自己的 Agent 语义类型和后端协议，不是 OTel 标准实现。手动/自动是埋点方式维度，和 SDK 体系交叉：OTel 既有手动 API 也有 instrumentation 自动库，CozeLoop 同样手动+Callback 自动；导出都是 Processor/Exporter 自动完成，不用手动发 HTTP。ERA 运行时自研，CozeLoop 只复用公开类型和回调兼容，另起 OTel 适配器吃 OTel Span。

**Q11-8：Callback Handler 是不是我们写好等 LangChain 触发，触发时用传来的信息建自己的 Span 再丢给 Processor？**
> 基本对，三点要校准：① 回调时机不止完成时，还有 start、new_token、end、error 多个钩子；② LangChain 侧的单元是 run（带 run_id/parent_run_id 和输入输出），Span 是我们这侧的概念，我们把 run 信息投影治理后映射成 Span；③ 入队只发生在结束后——start 时只建卡片挂上下文，finish 后才 enqueue 给 Dispatcher。start/end 两次独立回调靠 run_id 在 run_map 里配对；Handler 继承 CozeLoop 回调骨架和 LangChain BaseCallbackHandler，框架主动回调我们的钩子方法。

**Q11-9：run 里除了 run_id/parent_run_id，是不是就剩输入输出这些具体内容了？**
> 不止。run 参数分四类：身份（run_id/parent_run_id）、节点描述（serialized/name/metadata/tags，用来判 Span 类型、取模型名和平台、带业务标签）、输入、输出；另有 error 和流式 Token。输入输出形态按类型不同：chain 是 inputs/outputs dict；model 输入是 messages 消息列表 + invocation_params（tools/tool_choice/采样参数），输出是 response 里 choices 的 message/finish_reason + usage；tool 是 input_str（解析成 arguments）和 output；retriever 是 query 和 documents。model 的 prompt 不是裸字符串，是归一化后的消息列表。这些内容先语义投影再过 CapturePolicy 脱敏裁剪，才写进 Span 的 input/output，不原样照搬。

**Q11-10：HTTP 导出"与业务主流程解耦"是什么意思？同步/异步怎么理解？**
> 上报是旁路观测，不能反过来拖慢或拖垮业务。反例是每结束一个 Span 就在业务线程当场 POST 等响应，上报慢/超时/重试都会拖长业务请求。ERA 的做法：Dispatcher 起一个 daemon 后台线程，业务线程只 enqueue 进内存队列（几微秒返回），后台线程攒批（200 条或 0.1s 窗）后序列化、POST、退避重试，全部在旁路完成；失败在后台记事件计数，不抛回业务线程，队列满直接拒绝入队也不反压。Exporter 里 httpx 调用本身是同步阻塞的，但跑在独立后台线程上，对业务表现为异步旁路，不是用 asyncio 发请求。唯一同步等待的特例是短进程收尾时的 flush()/close()。

**Q12：多模态为什么不能把 Base64 直接放 Span？**
> 两个问题：一是放大请求体、队列内存、DB 存储和列表查询成本；二是只存对象 Key 不存结构化引用，平台不知道媒体在哪个 Span、input 还是 output、消息哪个位置、按什么类型展示。所以方案是结构化描述 + 独立上传 + Trace 只存稳定引用 + 查询时生成短期地址 + 列表预计算摘要。

**Q13：多模态上传支持哪些来源？分别怎么处理？**
> HTTP URL：不下载不上传，原样保留；Data URI/裸 Base64：校验大小、解码、SHA-256 去重、上传，删内联 url 写 reference_id；已有 reference_id：不上传，只合并 attachment；本地文件/Reader：目标方案走流式或分片。普通字符串里的 Base64、业务 Tag 不猜测识别；非法 JSON 保持原样。

**Q14：上传去重是怎么做的？为什么要并发上限？**
> 上传前算文件 SHA-256 指纹，查成功缓存，同内容命中就复用引用，不重复上传；并发用有界信号量限制（默认 2），防止无限制开线程/连接打爆业务网络和内存。支持取消事件中断读取；可重试错误按退避有限重试，权限/参数错误不重试。

**Q15：reference_id 是怎么生成的？有什么语义？**
> 当前是 `era_media_` + trace_hash 前 8 位 + 内容 SHA-256。同一 Trace 相同媒体在不同 Span 或 input/output 重复，得到相同引用可去重；不同 Trace 相同媒体引用不同；不能从引用反推 Trace ID 或内容。长期目标是服务端返回不可解释、租户隔离的 reference_id，与内部 storage_key 分离，对象换存储只更新映射。

**Q16：媒体上传和 Span ingest 的时序有什么讲究？**
> 媒体 ready 后再 ingest Span；媒体上传失败不发当前批次；媒体成功但 ingest 失败，只重试 ingest，不能再生成不同引用；上传成功但 Trace 最终没落库的对象由延迟 GC 清理；外部 URL 不阻塞 ingest。这样不会产生"引用了不存在对象"的成功 Trace，也不会因 ingest 失败重复生成对象。

**Q17：服务端为什么要分 media_object、trace_media_ref、trace_summary 三张表？**
> 对象表回答"它是谁"：媒体身份、归属、物理位置、状态；关系表回答"谁在用它"：哪个 Trace 的哪个 Span 在 input/output 哪个位置引用；摘要投影回答"列表页怎么最快展示"：摘要、媒体数、首图、处理状态。前两者保证正确性，摘要是冗余派生数据换读取性能。Attachment 只是客户端候选声明，服务端要校验后才写入权威关系表。

**Q18：trace_summary 为什么是冗余数据？不一致怎么办？**
> 媒体数量、类型、首图都能从 Span 明细、关系表、对象表重新计算，它不是新事实来源。价值是列表查询不用每次加载明细聚合。摘要异步生成要有补偿任务，延迟不能阻塞详情；摘要错了从权威数据重建覆盖，不在旧计数上累加。详情页以权威明细为准，不依赖摘要。

**Q19：删除 Trace 时能直接删媒体文件吗？**
> 不能。同一媒体可能被其他 Trace 引用。要按引用计数/反向索引判断：引用归零后进延迟删除队列，保留期后再次确认无引用才删对象并标记 deleted；上传成功但没有任何 Trace 引用的孤儿对象按较短 TTL 回收。

**Q20：列表和详情查询为什么要分开设计？**
> 列表一次展示几十条 Trace，读主索引 + 摘要投影 + 少量引用就行，不加载完整 Span；详情要完整还原过程，读 Span 明细 + 关系表 + 对象表。会话查询和媒体解析解耦：详情接口只回文本、Span 和轻量引用，页面先渲染正文和占位，媒体进入视口再批量 resolve 短期 URL；媒体服务慢或部分失败不阻塞首屏，单项失败只显示错误卡片。

**Q21：临时 URL 为什么不直接写进 Span 或数据库？**
> 签名 URL 是 5~15 分钟有效的短期敏感信息，写进持久层会过期失效，还泄露内部存储位置。数据库只存稳定 reference_id；每次打开页面由媒体服务重新鉴权并生成新短期 URL。前端不接触 Bucket/Key，权限必须在服务端签发 URL 前完成。

**Q22：大文件分片上传了解吗？讲讲流程。**
> 这是规划中的高阶能力，我了解协议设计：initiate 建会话拿 upload_id、分片大小和预签名 URL；并发 2~4 传分片拿 ETag；complete 按片号升序提交片号和 ETag，服务端合并并校验大小和整体 SHA-256，返回 ready 和 reference_id；失败或取消走 abort。分片按 offset/length 读，不先生成大 Base64；只有可 Seek/可按 offset 重读或能重新打开的数据源才能安全重试；除 ready 外的状态都不能生成可引用 ID。当前 SDK 实现的是普通上传 + 去重 + 有界并发，分片还没落地。

**Q23：你在评测实习里具体做了什么？边界在哪？**
> 我做评测集建设：整理真实 Case、按场景分类、补预期结果和验收标准；配置平台评估器跑离线评测；记录逐样本结果和失败原因，归类问题类型跟进闭环，协助出报告。评估器框架和评判模型是平台侧能力，我没有开发；本地项目里自研的分维度评估器是个人学习项目，和实习平台分开。

### 6.2 项目深挖

**Q24：介绍一下这个项目，解决什么问题？**
> 参考第 2 节链路 + STAR。背景：数据运维排障成本高；架构五层；结果：31 接口、102 测试文件、370+ 用例、85% 覆盖率门禁，可回归评测集。

**Q25：为什么用 LangGraph，而不手写 ReAct 循环？**
> 手写循环也能跑，但 LangGraph 把状态、节点、条件边、中断恢复、Checkpoint 显式建模。我需要人工审批、多轮恢复、同会话串行，图结构比手写 while 清晰，也更容易扩展分支和审计。底层事件循环思想简易版也实现过。

**Q26：画一下 Agent 状态流转？**
> START → intent（可选）→ model；条件边：需要审批 → approval → tools；不需要审批 → tools；tools 结果回 model；最终答案 → END。审批驳回回到 model 或结束。

**Q27：人工审批中断后怎么恢复？**
> approval 节点生成审批请求持久化到 Task/Attempt，图暂停返回暂停结果；人工决策落库后，带同一 thread_id 用 Checkpoint 从断点恢复；通过才执行工具，驳回走拒绝分支。

**Q28：多个 Worker 同时抢到同一任务怎么办？**
> 两层防护：任务状态用版本号乐观锁，更新带 expected_version，冲突重试；Attempt 领取写租约 lease_token，只有持锁 Worker 能终结。同一会话另用 Advisory Lock 串行化，避免并发跑同一 thread。

**Q29：Worker 执行到一半挂了怎么办？**
> 租约 + 心跳：失联后心跳停止，租约超时，任务判失败释放回队列重调度；已完成步骤有 Event 记录，重试从安全边界恢复，幂等键兜底不重复产生副作用。

**Q30：消息重复投递会重复执行吗？**
> 队列至少一次投递；消费侧用幂等键和状态机防重，重复请求识别为已有任务，直接返回结果或忽略，不重复创建。

**Q31：Outbox 怎么保证一致性？**
> 见 4.3.6。同事务写业务表和 Outbox 表；后台轮询发 MQ，成功标记、失败退避重试。代价是消息有延迟，需要积压监控。

**Q32：RAG 为什么要混合检索？**
> 向量擅长语义相似，BM25 擅长精确术语；单路会漏。两路召回后 RRF 按排名融合，再 Rerank 精排。

**Q33：检索不到资料时 Agent 怎么办？**
> 证据不足走拒答分支，明确告知依据不足，不编造；答案必须带引用，引用准确率纳入评测。

**Q34：项目里最难的一个问题？**
> 准备真实例子：同一会话并发执行导致状态错乱——现象、定位到缺会话级互斥、引入 Advisory Lock + Checkpoint 串行化、加测试覆盖。讲现象→假设→验证→方案→结果。

### 6.3 基础八股

**Q35：进程、线程、协程区别？**
> 进程资源分配单位，线程调度单位；协程用户态轻量线程，事件循环调度，I/O 等待让出，切换成本低。I/O 密集用协程/异步，CPU 密集用多进程。

**Q36：数据库事务 ACID？隔离级别？**
> 原子性、一致性、隔离性、持久性；四级隔离级别对应脏读、不可重复读、幻读。

**Q37：索引为什么用 B+ 树？**
> 矮胖、磁盘读写少、有序支持范围查询、叶子链表方便遍历。

**Q38：Redis 穿透/击穿/雪崩？**
> 穿透：查不存在的数据，缓存 DB 都没有 → 布隆过滤器/空值缓存；击穿：热点 key 过期瞬间打到 DB → 互斥重建/不过期；雪崩：大量 key 同时过期 → 过期加随机、分级缓存。

**Q39：RESTful 接口幂等性？**
> GET/PUT/DELETE 天然幂等，POST 不幂等；写接口用唯一业务键保证重复调用结果一致。

**Q40：了解设计模式吗？**
> Protocol 接口抽象、适配器、策略、依赖注入，见 5.8。

### 6.4 场景设计

**Q41：设计一个 Agent 评测平台？**
> 数据层：Case 集、变量、数据源、版本；执行层：任务路由、Executor、规则/LLM 评估器接入；结果层：分维度打分、轨迹留存、报表、版本对比、门禁；治理层：采样、脱敏、评判模型管理、用量统计。

**Q42：设计工具调用可靠性方案？**
> 参数 schema 校验 → 白名单/权限 → 调用审计 → 错误分层（参数错回喂模型/临时故障重试/权限拒绝不重试）→ 超时与取消 → 结果归一化 → 轨迹可追溯。

**Q43：Agent 幻觉怎么治理？**
> RAG 证据约束 + 引用强制 + 无证据拒答 + 评测忠实度维度 + 失败样本回流补知识库；Prompt 限定只依据给定材料。

**Q44：设计多模态附件上报方案要考虑哪些点？**
> 类型与来源兼容（图片/音频/视频/文件，URL/Data URI/Base64/路径/流/已有引用）；预检大小格式；内容指纹去重；并发上限与取消；分类重试与超时；上传后用引用替换内联大媒体；敏感内容脱敏；上报量与成功率指标；服务端引用校验、元数据持久化、短期地址和权限隔离。

### 6.5 短板与防御

**Q45：你是测试开发，为什么面 Agent 开发？**
> 测试经历让我习惯从质量和边界角度设计系统；实习中实际参与了 SDK 研发和评测体系搭建，业余项目完整实现了 Agent 编排、工具接入、RAG 和一致性后端。主线是 Agent 应用工程，测试能力是加分项。

**Q46：实习里 SDK 哪些是你写的？**
> 按真实边界回答：我参与 Span 模型字段、某类框架埋点回调、上报队列/重试逻辑、多模态采集与引用改写、采集 Hook 脚本；核心框架和基础链路是团队共同维护。能讲清自己模块的数据流和关键设计。

**Q47：这个项目是线上的吗？**
> 个人学习项目，目标是把生产级后端和 Agent 工程实践完整走一遍；结构、可靠性机制、测试门禁按生产标准设计，但还没有真实线上流量。

**Q48：用过 MySQL / Kafka / K8s 吗？**
> 诚实回答：主力 PostgreSQL；MySQL 了解通用语法和设计；消息队列用 Redis + Celery；K8s 没有实际使用，不展开。不要硬接。

---

## 7. 简历风险点自检清单

- [ ] "12 类 Span" 能逐类说出名称、职责，并分清容器 Span / 动作 Span。
- [ ] Agent / Chain / Skill 区分标准能脱口而出；父子关系 ≠ 执行先后。
- [ ] input.tools 与 output.tool_calls、tool_call_id 关联链能讲清。
- [ ] Content 判别联合、contents 顺序、truncated vs partial 的区别能解释。
- [ ] 媒体改写边界：只改地址字段，不破坏角色/顺序/工具关联/usage/元数据。
- [ ] Callback 与 OTel 各自解决什么问题、怎么配合；OTel 不等整条 Trace 结束。
- [ ] CozeLoop 口径准确：只复用公开类型与回调兼容，运行时（Span 存储/编码/Dispatcher/Exporter）为 ERA 自研；能讲清开源六段链路、七个改造动机、三条路线取舍和自有九环节链路；不要说"二次封装开源内部逻辑"。
- [ ] 采集治理：能讲清四类风险、四层脱敏匹配、先脱敏后裁剪的顺序、裁剪信封结构、媒体省略开关、调试采样；知道身份/类型/状态/耗时/Token 用量不参与裁剪。
- [ ] 跨服务传播：能讲清 ContextVar 上下文、双 ID 模型、隔离头 x-era-flow-trace 不覆盖标准头、baggage 白名单限长、提取优先级和独立 Root 兜底。
- [ ] "有界内存队列（线程安全）"不要口误成消息队列；能讲清批量、重试、退避、短进程 flush。
- [ ] 脱敏能配前后 JSON 举例：精确匹配键名全等、正则 search 包含、路径只抹指定层级（`*` 通配单段）、值正则局部掩码保留前缀；能讲清递归遍历顺序和 anonymizer 回调。
- [ ] ContextVar 原理：钥匙 + 执行流上下文快照、Context 不可变 set 复制新快照、token/reset 还原；能说清与 ThreadLocal、全局变量的差异。
- [ ] Dispatcher(Processor) 与 Exporter 分工：攒批调度 vs 序列化发网络错误分类；租户四段链路（初始化配置 → Span 继承 → 报文+鉴权上报 → 服务端隔离判定）能复述。
- [ ] 多模态：四类媒体、四种来源、sha256 去重、信号量并发、取消事件、引用改写、时序原则能串讲；不说"分片上传已实现/自研存储/前端回显是我做的"。
- [ ] 三表模型（对象/关系/摘要）职责、Attachment 与权威索引区别、摘要冗余性与补偿、生命周期引用计数能讲清。
- [ ] 列表/详情查询分离、临时 URL 不持久化、前端不做权限判定、部分成功隔离能讲清。
- [ ] RRF 公式和 k=60 能脱口而出；能解释为什么不用分数加权。
- [ ] Outbox 解决的问题、投递语义（at-least-once）、消费幂等，三点答全。
- [ ] Advisory Lock 与乐观锁、租约心跳的分工讲得清，不混淆。
- [ ] 六个评测维度各自用规则还是 LLM 评判，一一对应。
- [ ] 项目数字（31 接口 / 102 测试文件 / 370+ 用例 / 85% 覆盖率）与代码一致，被问能说出分布。
- [ ] 实习贡献边界清楚：SDK 客户端侧是参与，服务端/前端/其他语言 SDK/分片是了解方案。
- [ ] 没碰过的技术（TS、K8s、Kafka 深度、MySQL 调优）不主动写、不硬吹。

## 8. 还需要你补充/核实的信息

1. **实习真实分工**：SDK 里你具体写了哪几个模块（含多模态参与到什么程度）？评测里有没有写过规则脚本或评判 Prompt？决定简历研发措辞能不能再加重。
2. **可量化结果**：SDK 接入的 Agent/应用数、上报量级、成功率；评测 Case 数量、通过率、典型缺陷闭环效果——有真实数字补上更有说服力。
3. **项目演示**：准备一两个可演示对话样例（正常诊断、工具调用、审批拦截、证据不足拒答各一）。
4. **作品集**：项目仓库链接可放简历页眉或联系方式旁（若允许公开）。

## 参考来源

- [ERA Trace 多模态采集、上传与回显技术方案](https://bytedance.sg.larkoffice.com/docx/Zso9d1envo4Uwmx2kRAl3daqggg)
- [ERA Trace 学习笔记：多模态采集](https://bytedance.my.larkoffice.com/docx/LYdwdy1jionvObxxMiTmkQxXyVd)
