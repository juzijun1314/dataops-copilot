# Agent 后端面试问题与生产级 RAG 改造方案

> 本文基于当前 `python-test` 项目的真实实现整理。目标不是背术语，而是能讲清楚问题背景、解决方案、边界以及项目中的代码落点。

## 一、项目当前能力概览

当前项目已经具备一套生产导向的 Agent 后端骨架：

- FastAPI + Pydantic：HTTP API、参数校验和错误映射。
- SQLAlchemy + PostgreSQL + Alembic：事务、乐观锁、迁移和持久化。
- Celery + Redis + Outbox：异步任务投递与可靠执行。
- Task / Attempt / Event / Result：任务生命周期、执行次数、审计过程和最终产物。
- LangGraph：Agent 状态图、Checkpoint、人工审批和恢复。
- PostgreSQL Advisory Lock：同一 Agent thread 的并发互斥。
- OpenTelemetry 风格 Trace：Trace、Span、Attempt 关联。
- pgvector RAG：向量检索、全文检索、RRF、Rerank、引用和拒答。
- Evaluation：Agent 轨迹、工具、证据、RAG 检索和答案质量评测。

它已经不是简单 CRUD 或 RAG Demo，但距离真实大规模生产仍有摄取流水线、权限隔离、索引、版本治理、容量治理和线上评测闭环等差距。

---

## 二、十个必须讲清楚的问题

## 1. 为什么使用 Outbox，解决了什么一致性问题

### 问题背景

创建异步任务通常包含两个动作：

1. 在 PostgreSQL 中保存 Task。
2. 向 Celery/Redis 发布一条执行消息。

数据库事务和消息队列不是同一个事务。如果先写数据库再发消息，可能发生：

```text
数据库提交成功 -> 进程崩溃 -> 消息没有发出
```

此时 API 返回任务已创建，但 Worker 永远收不到任务。如果先发消息再写数据库，则可能发生：

```text
消息发送成功 -> 数据库写入失败 -> Worker 查不到任务
```

这就是数据库与消息队列之间的“双写一致性”问题。

### Outbox 的解决方式

在创建 Task 的同一个数据库事务中，同时写入一条 Outbox 记录：

```text
事务开始
├── INSERT tasks
├── INSERT task_events
└── INSERT task_outbox
事务提交
```

独立 Dispatcher 再不断扫描未发布的 Outbox，把消息发给 Celery；成功后标记 `published_at`，失败则记录错误并按策略重试。

它保证的是：

- Task 和“需要发送消息”这件事原子提交。
- 只要数据库事务成功，消息最终有机会被发布。
- 发布可能重复，因此消费者仍必须幂等。

Outbox 提供的是最终一致性，不是神奇的“消息恰好一次”。常见语义仍是 at-least-once。

### 当前项目落点

- `TaskOutboxRecord` 保存发布状态、重试次数、下次可用时间和错误。
- `TaskOutboxDispatcher` 扫描并发布。
- `CeleryOutboxPublisher` 对接 Celery。
- Task、Event、Outbox 在同一事务边界写入。

### 面试追问

**为什么不用在事务提交后直接调用 Celery？**

因为提交成功与 Celery 调用之间仍有崩溃窗口。

**如何避免重复消费？**

使用稳定的 Task ID/消息 ID、数据库唯一约束、条件状态更新和幂等 Handler。不要依赖“队列绝不会重复”。

---

## 2. 乐观锁和 PostgreSQL Advisory Lock 分别解决什么问题

### 乐观锁

乐观锁解决的是同一条数据库记录被并发修改时的“丢失更新”。

假设两个请求都读到 Task 的 `version=3`，然后分别更新状态。如果只是普通 `UPDATE`，后提交者会覆盖先提交者。项目使用条件更新：

```sql
UPDATE tasks
SET status = :new_status, version = version + 1
WHERE id = :task_id AND version = :expected_version;
```

只有一个请求能更新成功；另一个发现影响行数为 0，得到并发冲突。

适用场景：

- Task 状态转换。
- 完成任务与取消任务竞争。
- Worker claim、超时回收和结果提交竞争。

特点：

- 不提前阻塞其他请求。
- 冲突发生在提交更新时。
- 调用方需要处理冲突、重试或返回 409。

### PostgreSQL Advisory Lock

Advisory Lock 解决的是“某个业务键对应的一整段临界区不能并发执行”，不局限于更新一行。

当前 Agent 场景中，同一个 `thread_id` 若同时运行两个图，二者可能读取相同 Checkpoint、分别调用模型和工具，再交错写回状态。即使每张业务表都有乐观锁，也无法自然包住整段 Agent 执行流程。

项目把 `thread_id` 映射成 PostgreSQL 锁键，通过 `pg_try_advisory_lock` 获取会话级锁：

```text
thread-A 的 Run 1 获取锁 -> 执行 Agent 图 -> 释放锁
thread-A 的 Run 2 获取失败 -> 拒绝或稍后重试
thread-B 的 Run 3         -> 可以并行执行
```

### 核心区别

| 维度 | 乐观锁 | Advisory Lock |
|---|---|---|
| 保护对象 | 一条带版本的数据库记录 | 自定义业务键对应的临界区 |
| 冲突时机 | 条件 UPDATE 时发现 | 进入临界区前发现或等待 |
| 是否阻塞 | 通常不阻塞 | 可阻塞，也可 try-lock |
| 典型用途 | 防止状态丢失更新 | 防止同一 thread 并行运行 |
| 失败处理 | 409、重读、重试 | 拒绝、排队、稍后重试 |

二者不是替代关系。Advisory Lock 控制粗粒度业务并发，乐观锁保护最终数据库写入。

---

## 3. 为什么任务需要 Task、Attempt、Event、Result 四类数据

把所有信息塞进 Task 一张表，会混淆四种不同生命周期。

### Task：业务任务本身

Task 回答：

- 用户要执行什么？
- 当前总体状态是什么？
- 谁创建的？
- 幂等键是什么？
- 当前版本是多少？

一个 Task 在多次重试中仍是同一个业务任务。

### Attempt：一次具体执行

Attempt 回答：

- 这是第几次执行？
- 哪个 Worker 获得了 lease？
- 何时开始、心跳、结束？
- 本次为何失败或超时？

Task 与 Attempt 是一对多关系：

```text
Task 42
├── Attempt 1: Worker 崩溃，TIMED_OUT
├── Attempt 2: 模型超时，FAILED
└── Attempt 3: SUCCESS
```

没有 Attempt，就无法区分“任务失败过两次后成功”和“一次就成功”，也难以安全处理过期 Worker 的迟到提交。

### Event：不可变的状态审计过程

Event 回答：

- Task 从什么状态变成什么状态？
- 发生在什么时候？
- 当时的版本是什么？

Task 只保存最新快照，Event 保存历史事实。Event 适合审计、时间线、故障复盘和事件导出。

### Result：最终业务产物

Result 回答：

- 最终输出是什么？
- 对应哪个 Trace？
- 是否包含等待人工审批的信息？
- 结果何时产生和更新？

Result 与 Task 状态分离，可以避免任务列表查询携带大 JSON，也让状态管理和业务产物各自演进。

### 一句话总结

```text
Task    = 要做的事和当前总状态
Attempt = 每一次真正执行
Event   = 状态变化历史
Result  = 最终业务输出
```

---

## 4. Celery 失败重试与 Agent 工具错误恢复有什么区别

### Celery 失败重试

Celery 重试位于基础设施和任务执行层。它通常意味着本次 Worker 执行没有可靠完成，需要重新运行任务或创建新 Attempt。

适合处理：

- Redis/数据库暂时不可用。
- Worker 进程崩溃。
- 外部服务 503、网络超时。
- 可判定为瞬时故障的任务级异常。

风险是任务可能从较粗的边界重新执行，所以 Handler 必须幂等，并用 Attempt/lease 防止旧 Worker 写回。

### Agent 工具错误恢复

工具错误恢复位于 Agent 推理流程内部。Agent 图仍在运行，只是某一步工具调用失败。系统把结构化错误作为 observation 返回给模型，让模型决定：

- 修正参数后重试同一工具。
- 改用其他工具。
- 降级回答。
- 请求人工介入。
- 证据不足时拒答。

例如：

```text
LLM 调用 get_task_status(task_id="abc")
-> 工具返回 INVALID_UUID
-> Agent 读取错误
-> 从上下文找到正确 UUID
-> 再次调用工具
-> 继续完成当前 Run
```

### 核心区别

| 维度 | Celery 重试 | Agent 工具恢复 |
|---|---|---|
| 所在层 | Worker/任务基础设施层 | Agent 推理与编排层 |
| 重试单位 | 整个任务或 Attempt | 单个工具步骤 |
| 决策者 | 固定重试策略 | 状态图、规则或 LLM |
| 上下文 | 可能重新加载持久化状态 | 保留当前 Agent 上下文 |
| 适合错误 | 瞬时基础设施故障 | 参数、工具选择、业务可恢复错误 |

不能把所有工具异常都抛给 Celery，否则会把可在当前推理中修复的小错误升级成整任务重跑。

---

## 5. LangGraph Checkpoint 为什么不能直接等同于长期记忆

### Checkpoint 是什么

Checkpoint 是某个 `thread_id` 在图执行过程中的状态快照，保存消息、节点状态、中断位置等。它服务于：

- 崩溃后恢复执行。
- Human-in-the-loop 暂停与继续。
- 同一线程多轮上下文延续。
- 查看图状态历史。

它更像数据库事务日志或工作流快照。

### 长期记忆是什么

长期记忆是经过提取、筛选、组织并可跨会话检索的稳定知识，例如：

- 用户偏好。
- 已确认的业务事实。
- 过去事件的摘要。
- 可复用操作经验。

长期记忆需要明确的 namespace、权限、生命周期、去重、更新、遗忘和检索策略。

### 为什么不能等同

1. Checkpoint 绑定执行线程；长期记忆往往要跨 thread。
2. Checkpoint 保存原始运行状态；长期记忆保存筛选后的可复用事实。
3. Checkpoint 主要按 thread/version 读取；长期记忆通常需要语义检索和结构化查询。
4. Checkpoint 不能自动判断哪些内容值得长期保留。
5. 原始对话可能含敏感信息和噪声，不应无限期作为记忆使用。

正确关系是：

```text
对话与工具结果
-> Checkpoint 保证当前流程可恢复
-> 记忆提取器选择稳定事实
-> Long-term Store 按 namespace 持久化
-> 后续会话按权限和相关性检索
```

---

## 6. RAG 的召回、重排、生成分别负责什么

### 召回 Retrieval：尽量不要漏掉相关证据

召回从大规模知识库中快速找出候选 Chunk。它重视 Recall，允许候选中存在噪声。

当前项目并行执行：

- Semantic Search：Embedding + pgvector 余弦距离。
- Keyword Search：PostgreSQL `tsvector` / `tsquery`。
- Hybrid Fusion：使用 RRF 合并两路排名。

向量检索擅长语义相近，关键词检索擅长错误码、任务名、字段名等精确词。混合检索比单路更稳。

### 重排 Reranking：从候选中找出最相关证据

重排用更昂贵但更准确的模型同时观察 query 和候选文本，对候选重新打分。它重视前几个结果的 Precision。

典型流程：

```text
知识库 100 万 Chunk
-> 快速召回 candidate_k=50
-> Reranker 精排
-> 保留 top_k=5
```

召回阶段漏掉的证据，重排无法凭空找回来；因此必须分别评测召回和重排。

### 生成 Generation：基于证据组织答案

生成负责：

- 将证据放入 Prompt。
- 按问题组织自然语言答案。
- 输出可校验的 citation IDs。
- 证据不足时拒答。

当前项目给每段证据分配 `E1`、`E2` 等 ID，要求结构化输出；程序再校验引用是否确实来自本次证据集合，防止模型伪造来源。

### 三阶段关系

```text
召回：相关资料有没有进入候选集？
重排：最相关资料有没有排到最前面？
生成：答案是否忠于这些资料并正确引用？
```

对应评测不能混为一个最终正确率：

- 召回：Recall@K、MRR。
- 重排：MRR、NDCG@K、Precision@K。
- 生成：Faithfulness、引用 Precision/Recall、拒答准确率、完整性。

---

## 7. 如何评价一个 Agent，而不是只判断最终答案

只看最终答案会漏掉严重问题：Agent 可能碰巧答对，但调用了危险工具、使用错误参数、走了冗余路径，或引用了不存在的证据。

生产评测应至少包含六层：

1. **意图理解**：是否正确识别用户目标和约束。
2. **工具选择**：是否选择了正确工具，是否调用了不应调用的工具。
3. **参数正确性**：工具参数、资源 ID、时间范围是否正确。
4. **轨迹质量**：步骤是否合理，有无死循环、重复调用和无效探索。
5. **证据质量**：是否找到必要证据，证据是否支持结论。
6. **最终答案**：正确性、完整性、忠实度、引用和拒答是否合格。

还要加入系统指标：

- 成功率和不可恢复错误率。
- P50/P95/P99 延迟。
- Token 与模型成本。
- 工具调用次数。
- 人工接管率。
- 安全策略违规率。
- 同类问题的回归稳定性。

当前项目已有工具选择、参数、轨迹、意图、证据和答案等独立评测模块，这是比“字符串是否等于标准答案”更接近生产的做法。

---

## 8. Trace ID、Span ID、Attempt ID 如何串起完整链路

### 三种 ID 的职责

**Trace ID** 标识一次端到端业务请求。它从 API 创建 Task 开始，贯穿队列、Worker、Agent、模型、工具和 RAG。

**Attempt ID** 标识这个 Task 的某一次 Worker 执行。一个 Trace/Task 可以有多个 Attempt。

**Span ID** 标识 Trace 中的一个具体操作，例如一次模型请求、工具执行、向量召回或重排。Span 通过 `parent_span_id` 组成树。

### 关系示例

```text
trace_id = T1
Task 42
├── attempt_id = A1
│   ├── span S1: worker.execute
│   ├── span S2: llm.plan
│   └── span S3: tool.query  -> 失败
└── attempt_id = A2
    ├── span S4: worker.execute
    ├── span S5: llm.plan
    ├── span S6: rag.retrieve
    │   ├── span S7: semantic.search
    │   ├── span S8: keyword.search
    │   └── span S9: rerank
    └── span S10: llm.answer -> 成功
```

排障时：

1. 用 Trace ID 找到完整业务链路。
2. 用 Attempt ID 区分哪一次执行失败、哪一次重试成功。
3. 用 Span 树定位具体慢点、错误和输入输出摘要。

日志、指标、数据库记录和 OTel Span 都应携带这些关联字段。不能每层各生成互不相关的 request ID。

---

## 9. 为什么用 Alembic 而不是 `create_all()`

`Base.metadata.create_all()` 只会创建不存在的表，不会把已有表安全演进到新结构。

例如模型新增一个非空列：

```python
version: Mapped[int] = mapped_column(nullable=False)
```

旧表已经存在时，`create_all()` 不会自动增加该列，更不会处理旧数据回填。

Alembic 提供：

- 每次结构变更的版本文件。
- `upgrade` 和 `downgrade` 链。
- 不同环境按相同顺序迁移。
- 迁移 SQL 的人工审查。
- 发布时的可追踪性和回滚方案。

生产迁移常需要多步操作：

```text
1. 添加 nullable 列
2. 分批回填历史数据
3. 添加默认值或约束
4. 改成 NOT NULL
5. 创建索引（大表可能 CONCURRENTLY）
```

`--autogenerate` 只是草稿生成器，不等于迁移已经安全。数据迁移、扩展、索引算法、锁表风险和兼容发布仍需人工设计。

---

## 10. 真实线上环境还需要补哪些能力

### 任务与消息

- Outbox Dispatcher 高可用、批量 claim、退避、死信和积压告警。
- Celery broker 可用性、队列隔离、优先级和容量治理。
- Handler 级幂等键与外部副作用去重。
- Worker 优雅停机、超时、心跳和僵尸 Attempt 回收。

### 数据库

- PostgreSQL 主从、备份恢复演练、连接池和容量监控。
- 在线迁移方案及 expand-contract 发布流程。
- 热点索引、慢查询分析、数据归档和保留策略。
- 多租户行级隔离或明确的 tenant 条件。

### Agent 与模型

- 多模型路由、限流、熔断、超时、预算和降级。
- Prompt、模型、工具 Schema 和图版本管理。
- 工具权限、审批、审计、敏感字段脱敏和 Prompt Injection 防护。
- Checkpoint 清理、长期记忆治理和用户删除能力。

### RAG

- 异步文档摄取与状态机。
- 真实维度 Embedding 与向量索引。
- 文档解析、语义切分、ACL、版本和增量更新。
- Query 改写、元数据过滤、缓存和检索超时降级。
- 离线金标集、线上反馈、漂移监控和回归门禁。

### 可观测与运维

- OTel Collector 与 Trace/Metric/Log 后端。
- SLO、告警、Dashboard、错误预算。
- Trace 采样与敏感内容治理。
- 灰度发布、回滚、灾备和运行手册。

### 安全

- 标准 OIDC/OAuth2、RBAC/ABAC、租户隔离。
- Secret Manager、密钥轮换、依赖和镜像漏洞扫描。
- 审计日志防篡改、数据加密、删除和合规保留。

---

## 三、当前 RAG 的真实实现

## 1. 当前在线查询链路

```text
用户问题
-> EmbeddingProvider 生成 query embedding
-> SemanticRetriever 查询 pgvector
-> PgVectorStore 使用 PostgreSQL 全文检索
-> HybridRetriever 使用 RRF 融合两路排名
-> RerankingRetriever 调用 RerankProvider
-> search_runbook 工具返回证据
-> Agent 使用证据完成诊断
```

另有 `GroundedAnswerGenerator` 可直接完成：

```text
Retrieve -> Rerank -> Evidence Prompt -> Structured Answer
-> Citation 白名单校验 -> GroundedAnswer
```

## 2. 当前离线导入链路

```text
POST /knowledge/documents
-> 校验 KnowledgeDocumentImport
-> SHA-256 判断内容是否变化
-> CharacterTextSplitter 按 500 字符、50 字符重叠切分
-> EmbeddingProvider 批量向量化
-> 同一事务替换 Document 与全部 Chunks
```

当前已记录：

- 内容哈希。
- Embedding 模型名。
- Chunk size/overlap。
- 原文、来源和 metadata。
- Chunk 字符位置，便于引用定位。

相同内容和相同配置重复导入时不会重复向量化；模型或切分配置变化时会重建索引。

## 3. 当前做得较好的部分

- 向量召回和关键词召回并行，使用 RRF 而不是直接比较不同量纲分数。
- Rerank Provider 有独立抽象，可替换供应商。
- 生成结果使用 Pydantic 结构化校验。
- 引用只能指向本次提供的 Evidence ID。
- 无证据时支持拒答。
- 检索和生成有 Trace。
- 已有 Recall@K、MRR、引用 Precision/Recall、拒答和质量回归测试。
- PostgreSQL 有真实 pgvector 集成测试，而不是仅测内存实现。

---

## 四、距离生产级 RAG 的主要差距

| 优先级 | 当前情况 | 生产风险 | 建议 |
|---|---|---|---|
| P0 | `EMBEDDING_DIMENSIONS = 3` | 只能配合教学 Fake/特殊模型，无法接主流真实向量模型 | 选定真实模型和维度，做可迁移的 embedding profile |
| P0 | 导入在 API 请求内同步完成 | 大文档导致请求超时、重试重复、内存压力 | 改为异步 ingestion job + 状态机 |
| P0 | 没有 tenant/ACL 字段和查询过滤 | 用户可能召回无权访问的文档 | Chunk 检索必须带 tenant、数据域和 ACL 条件 |
| P0 | 只有普通文档位置索引 | 数据量增长后向量查询全表扫描 | 创建 HNSW/IVFFlat 向量索引并验证执行计划 |
| P1 | 纯字符窗口切分 | 标题、段落、表格和代码被截断 | 文档解析 + 结构感知/Token 感知切分 |
| P1 | PostgreSQL `simple` 分词 | 中文检索效果有限 | 中文分词方案或独立 BM25/OpenSearch |
| P1 | 删除旧 Chunk 后全量重建 | 大文档更新成本高，更新期间可用性有限 | 文档版本、staging、原子切换、增量 diff |
| P1 | 检索参数基本固定 | 不同问题无法自适应 | Query 分类、改写、动态 candidate_k/top_k/filter |
| P1 | 缺少索引版本与状态 | 新旧模型/切分难灰度和回滚 | knowledge index/version/profile 模型 |
| P1 | 无线上反馈闭环 | 离线集可能与真实流量偏离 | 用户反馈、隐式行为、失败样本回流 |
| P2 | 缺少缓存和容量保护 | 热门查询重复付费，供应商故障放大 | Embedding/检索缓存、超时、限流、熔断 |
| P2 | 答案评测偏规则指标 | 无法充分度量忠实度和完整性 | LLM-as-judge + 人工校准 + 成对比较 |

---

## 五、目标生产架构

## 1. 异步摄取流水线

```text
上传/同步数据源
-> 创建 Document + Ingestion Job(PENDING)
-> Worker 拉取原始文件
-> 解析 PDF/HTML/Markdown/表格
-> 清洗、去重、语言识别、敏感信息处理
-> 结构感知切分
-> 批量 Embedding
-> 写入 staging index version
-> 质量检查
-> 原子激活新版本
-> 旧版本延迟清理
```

建议状态：

```text
PENDING -> PARSING -> CHUNKING -> EMBEDDING
-> VALIDATING -> READY
                  -> FAILED
```

API 不等待整个流程：

```http
POST /knowledge/documents       -> 202 + ingestion_job_id
GET  /knowledge/ingestions/{id} -> 状态、进度、错误
POST /knowledge/ingestions/{id}/retry
```

## 2. 建议数据模型

### `knowledge_documents`

- `id`, `tenant_id`, `source_type`, `source_uri`
- `title`, `mime_type`, `language`
- `acl`, `metadata`
- `active_version_id`
- `created_at`, `updated_at`, `deleted_at`

### `knowledge_document_versions`

- `id`, `document_id`, `content_hash`
- `parser_version`, `chunker_version`
- `embedding_profile_id`
- `status`, `error`
- `created_at`, `activated_at`

### `knowledge_chunks`

- `id`, `document_version_id`, `tenant_id`
- `parent_chunk_id`, `position`
- `heading_path`, `content`
- `token_count`, `start_offset`, `end_offset`
- `metadata`, `acl`
- `embedding`

### `embedding_profiles`

- `id`, `provider`, `model`
- `dimensions`, `distance_metric`
- `normalization`, `revision`

不要只在代码中放一个全局维度常量。PostgreSQL 的 `vector(n)` 维度属于数据库 Schema，切换模型通常需要新列、新表或新索引版本，再进行灰度切换。

## 3. 检索流水线

```text
Query
-> 鉴权并得到 tenant/ACL filter
-> Query 分类与改写
-> 并行召回
   ├── Dense Vector
   ├── Sparse/BM25
   └── 可选实体/结构化检索
-> RRF/加权融合
-> 去重和文档多样性控制
-> Cross-encoder Rerank
-> 上下文压缩与 Token 预算
-> Grounded Generation
-> Citation/Faithfulness 校验
```

必须先过滤权限再返回候选，不能先召回越权内容再依赖 Prompt 隐藏。

## 4. Chunk 策略

第一版可采用：

1. Markdown/HTML 按标题层级解析。
2. 段落内按 Token 上限切分。
3. 表格按完整行组保留表头。
4. 代码块不从中间截断。
5. 每个 Chunk 保存 `heading_path` 和父段摘要。
6. 对长文档使用 parent-child retrieval：小 Chunk 负责匹配，大 Parent 负责给模型上下文。

切分参数不能凭感觉确定，应在金标问题集上比较：

- 300/500/800 tokens。
- overlap 0/50/100。
- 字符切分与结构切分。
- 小 Chunk 召回 + Parent 展开。

## 5. PostgreSQL/pgvector 索引

数据量较大时建立 HNSW，例如：

```sql
CREATE INDEX CONCURRENTLY ix_chunks_embedding_hnsw
ON knowledge_chunks
USING hnsw (embedding vector_cosine_ops);
```

还需要：

- `(tenant_id, document_version_id)` B-tree 索引。
- 全文检索表达式或生成列上的 GIN 索引。
- 用 `EXPLAIN (ANALYZE, BUFFERS)` 验证查询确实使用索引。
- 评估过滤条件对 ANN 索引召回率的影响。

HNSW 不是“建完一定更快”：小表可能顺序扫描更快，参数、内存、写入成本和过滤方式都需要压测。

## 6. Query 与上下文治理

- 对代词和多轮问题做基于会话的 standalone query 改写。
- 对错误码、ID、表名保留原始关键词，避免改写丢失精确信息。
- 对宽泛问题进行 multi-query，但设置并发和成本上限。
- 合并相邻 Chunk，去除重复内容。
- 限制单文档占比，避免同一文档霸榜。
- 在 Prompt 前执行 Token 预算和证据压缩。
- 记录最终使用了哪些候选，而不只是召回了哪些候选。

---

## 六、评测与上线门禁

## 1. 分层数据集

建立带版本的评测集，每条 Case 至少包含：

- query 和可选 conversation context。
- tenant/ACL 身份。
- relevant document/chunk IDs。
- expected facts。
- should_refuse。
- query 类型和难度标签。

数据集应覆盖：

- 语义改写。
- 精确错误码和实体。
- 多跳问题。
- 时间敏感问题。
- 无答案问题。
- 越权诱导。
- Prompt Injection 文档。
- 中文、英文和混合文本。

## 2. 分层指标

### 摄取质量

- 解析成功率。
- 空 Chunk/超长 Chunk 比例。
- 重复 Chunk 比例。
- Embedding 成功率和耗时。

### 检索质量

- Recall@5/10/20。
- MRR、NDCG@K。
- ACL 泄漏率，必须为 0。
- 无结果率。

### 生成质量

- 引用 Precision/Recall。
- Faithfulness。
- Answer completeness。
- 拒答 Precision/Recall。
- Unsupported claim rate。

### 系统质量

- P50/P95/P99 latency。
- 每查询 Embedding/Rerank/LLM 成本。
- 缓存命中率。
- Provider 错误率和降级率。

## 3. 建议首版验收线

具体数值最终应由业务基线决定，首版可以使用：

- Retrieval Recall@10 >= 0.90。
- MRR >= 0.75。
- Citation Precision >= 0.95。
- Citation Recall >= 0.85。
- 拒答 F1 >= 0.90。
- ACL 泄漏率 = 0。
- RAG 检索 P95 <= 800 ms（不含最终 LLM 生成）。
- 新版本相对基线不得在关键切片下降超过 2%。

总平均分不能掩盖关键切片退化。错误码类、无答案类、权限类必须分别设置门槛。

---

## 七、分阶段实施方案

## Phase 0：修正生产基础（P0）

1. 选定真实 Embedding 模型、维度和迁移策略。
2. 增加 tenant/ACL 数据模型及所有检索路径的强制过滤。
3. 将文档导入改成异步 Ingestion Job。
4. 增加 HNSW 与全文 GIN 索引，并做查询计划和容量压测。
5. 将真实 PostgreSQL + 真实 Embedding 冒烟测试纳入独立集成测试。

**验收：** 大文档导入不占用 API 长连接；失败可重试；用户绝不会检索到越权 Chunk；十万级 Chunk 查询仍满足延迟目标。

## Phase 1：提升知识质量（P1）

1. 引入 Markdown/HTML/PDF 解析器。
2. 实现结构感知、Token 感知和 parent-child Chunk。
3. 增加文档版本、索引版本和原子激活。
4. 中文关键词检索采用合适分词或 OpenSearch BM25。
5. 建立 100 至 300 条人工审核金标集。

**验收：** 新切分方案在关键测试集的 Recall@10、MRR、引用质量上显著优于字符切分，且可一键回滚旧索引版本。

## Phase 2：增强检索与生成（P1/P2）

1. Query 分类、会话改写和动态检索参数。
2. 候选去重、多样性和上下文压缩。
3. Reranker 超时降级，保留混合召回结果。
4. Embedding 和检索缓存。
5. 生成后 Faithfulness/引用校验。

**验收：** 质量提升有离线数据证明；Provider 故障时服务可降级；成本和延迟不超过预算。

## Phase 3：形成线上闭环（P2）

1. 记录 query、索引版本、候选、分数、最终证据和用户反馈。
2. 建立线上 Dashboard 与质量/延迟/成本告警。
3. 将低评分、拒答错误和人工纠正样本回流评测集。
4. 新模型、新 Prompt、新索引先离线比较，再灰度发布。
5. 定期检查数据漂移、陈旧文档和索引健康度。

**验收：** 每次 RAG 变更都有版本、离线报告、灰度指标和回滚路径；线上失败样本能进入下一轮回归。

---

## 八、推荐的下一次代码迭代

不要一次改完所有能力。当前最合理的一次迭代是“生产化索引基础”：

1. 新增 `embedding_profiles` 和 `knowledge_document_versions`。
2. 把固定三维向量替换为选定模型的真实维度。
3. 新增 tenant/ACL，并让向量、关键词、混合、重排入口都强制携带过滤上下文。
4. 新增 Ingestion Job，通过现有 Task/Celery/Outbox 基础设施异步执行。
5. 创建 HNSW、GIN 和租户过滤索引。
6. 增加 PostgreSQL 集成测试、权限泄漏测试和 100k Chunk 基准测试。

这一步完成后，当前 RAG 才真正具备继续优化 Chunk、Query Rewrite 和高级检索算法的可靠基础。

## 九、面试时的总括回答

可以用下面这段话概括项目：

> 我实现的不只是一个调用大模型的接口，而是一套可恢复、可审计、可评测的 Agent 后端。任务创建通过 Transactional Outbox 解决数据库与 Celery 的双写一致性；Task、Attempt、Event、Result 分别表示业务任务、具体执行、状态历史和最终产物；乐观锁保护记录更新，PostgreSQL Advisory Lock 防止同一 LangGraph thread 并行执行。链路通过 Trace ID、Attempt ID 和 Span ID 串联。RAG 使用 pgvector 语义召回、PostgreSQL 关键词召回、RRF 融合、Rerank、结构化引用和拒答，并分别评测召回、排序和答案。

---

## 十、技术选型与图编排面试题

## 1. 为什么选择 FastAPI，而不是其他 Python Web 框架

> 当前项目是 API-first 的 Agent 后端，不需要服务端模板和完整后台管理生态。FastAPI 原生结合类型标注、Pydantic 和 OpenAPI，使请求校验、响应模型、错误边界和接口文档保持一致；基于 ASGI，也适合模型、Embedding、Rerank、MCP 等 I/O 等待场景。相比 Flask，它减少了参数校验和文档的手工组装；相比 Django，它更轻，更适合当前 Service、Repository、Worker 分层。它并非所有场景都最好：依赖成熟 Admin 和一体化后台时 Django 更合适，极小服务也可以用 Flask。

项目中 FastAPI 负责路由、`Depends`、认证、异常到 HTTP 状态码映射和 OpenAPI；Pydantic DTO 阻止不可信 JSON 直接进入 Service。使用异步路由也不代表同步 SQLAlchemy 操作自动变成非阻塞。

## 2. 为什么选择 LangGraph，而不是其他 Agent 框架

> 核心难点不是发起一次 LLM 请求，而是管理长时间、有状态、可中断恢复的 Agent。LangGraph 用 State、Node 和 Edge 混合确定性规则与模型决策，并通过 Checkpointer、`thread_id`、`interrupt()` 和 `Command(resume=...)` 支持持久化、审批和恢复。相比只封装标准 ReAct 的高层框架，它提供更明确的状态和控制流；相比手写循环，它减少了图调度和暂停恢复的基础设施工作。

项目使用官方 `StateGraph` API，自定义 `intent`、`model`、`approval`、`tools` 节点；生产用 `AsyncPostgresSaver` 保存 Checkpoint，并用 Advisory Lock 防止同一 thread 并发执行。代价是通用 Middleware 和节点测试需要自行维护；简单标准 Agent 使用 LangChain `create_agent()` 会更省代码。

## 3. 为什么选择 PostgreSQL，而不是其他数据库

> 系统首先需要可靠关系型事务。Task、Attempt、Event、Result 和 Outbox 存在外键、唯一约束、条件更新和原子事务；PostgreSQL 同时提供 ACID、并发控制、JSON、UUID 和成熟索引。项目还需要 pgvector、数据库 BM25、LangGraph PostgreSQL Checkpoint 和 Advisory Lock，它能在一个事务与运维边界承载这些能力，减少业务库、向量库和搜索库之间的双写一致性成本。

SQLite 适合本地测试但不适合多 Worker 生产并发；MySQL 能承载基础关系数据，但当前组合需要替换 pgvector、`pg_search`、Advisory Lock 和 Checkpointer；规模显著增长时可以拆出 OpenSearch 或专用向量库，但会增加同步链路和最终一致性治理。

## 4. Redis 具体用在了哪些部分

> 当前 Redis 只作为 Celery Broker，连接 Outbox Dispatcher、Celery Beat 和 Worker。Dispatcher 将 PostgreSQL 中待发布消息投递到 Redis；Celery 按 `task-execution`、`task-events` 等队列分发，Worker 消费执行，Beat 定时触发 Outbox 分发和评测协调任务。Redis 不保存业务真相，也不是当前 Celery Result Backend。

Checkpoint、Task/Attempt/Event/Result、Outbox、Trace、知识 Chunk 和向量都在 PostgreSQL；当前也没有用 Redis 做 RAG 缓存、幂等键、分布式锁或业务限流。AOF 不能替代 Outbox、消费者幂等和数据库状态。

## 5. 条件边是怎么设计的

> 条件边将“节点计算”与“程序决定下一步”分开。`model` 节点把模型响应写成结构化 `decision` 或 `final_answer`；`_route_after_model()` 读取 State：有最终答案走 `END`，工具在审批名单中走 `approval`，其他 Tool Call 走 `tools`。审批拒绝生成最终答案并结束，批准进入 `tools`；工具完成后通过普通边返回 `model`，形成 ReAct 循环。

```text
START -> intent（可选） -> model
                           ├── final_answer -> END
                           ├── 高风险工具 -> approval -> 拒绝 -> END
                           │                         └-> 批准 -> tools
                           └── 普通工具 -----------------------> tools -> model
```

路由标签应是有限集合并显式映射；审批等安全规则由程序判断，不能交给模型；路由函数尽量无副作用，副作用放在节点中；循环受 `max_steps` 约束。当前 Intent 已能分类并写入 State，但生产默认未启用，也尚未参与条件路由。
