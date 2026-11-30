# Kafka + Flink 最小学习项目

这个目录与主 Agent 系统完全隔离。它模拟一条最小事件流：

```text
samples/events.txt
        │
        ▼
Kafka: raw-agent-events（原始事件，包含脏数据）
        │
        ▼
Flink SQL（解析、过滤、标准化）
        │
        ▼
Kafka: clean-agent-events（清洗后的事件）
```

## 1. Redis + Celery 与 Kafka + Flink 的区别

| 维度 | Redis + Celery | Kafka + Flink |
|---|---|---|
| 核心目标 | 分发任务给 Worker 执行 | 保存并持续处理事件流 |
| 一条消息 | 通常由一个 Worker 完成 | 可以被多个 Consumer Group 独立读取 |
| 消费后 | 通常从队列移除 | 按保留策略继续存在，可回放 |
| 进度 | Celery Task 状态 | Kafka Partition Offset |
| 计算方式 | 一个任务对应一个处理函数 | 无界流、窗口、聚合、有状态计算 |
| 适用场景 | 发邮件、执行 Agent、后台任务、重试 | 日志流、行为流、实时指标、风控、ETL |

它们不是绝对互斥。大型系统可能使用Celery执行Agent任务，同时把事件发送到Kafka，由Flink计算实时指标。本项目吞吐量不需要这套基础设施，因此这里只作为独立学习环境。

## 2. 为什么需要 Kafka

Kafka解决的是“事件如何被可靠保存和被多个系统独立消费”：

- Topic：事件分类，例如 `raw-agent-events`。
- Partition：Topic的并行分片，也是Kafka内部保证顺序的范围。
- Key：决定消息进入哪个Partition。示例使用`user_id`作为Key，因此同一用户事件保持分区内顺序。
- Offset：消息在Partition中的位置。Consumer用Offset记录自己读到了哪里。
- Consumer Group：一组消费者共享一份消费进度；不同Group可以各自完整读取同一Topic。
- Retention：消息消费后不会立刻删除，可以按时间或空间保留并重新回放。

## 3. 为什么需要 Flink

Kafka主要负责存储和传输事件，不擅长复杂的持续计算。Flink负责：

- Source：持续读取Kafka。
- Transform：过滤、字段转换、关联、窗口聚合。
- State：保存计算中的状态，例如“过去5分钟每个用户提交了多少问题”。
- Checkpoint：定期保存计算状态和Source位置，用于故障恢复。
- Sink：把结果写入Kafka、数据库或分析系统。
- Watermark：处理事件时间和乱序数据；本示例尚未加入窗口，后续学习时再增加。

本示例的清洗规则在 `flink/clean_events.sql`：

1. 无法解析的JSON转换为NULL而不是让Job失败。
2. 只保留`QUESTION_SUBMITTED`和`RUN_FINISHED`。
3. 丢弃缺少`event_id`的记录。
4. 空`user_id`标准化为`anonymous`。
5. `event_type`去空格并转换为大写。

## 4. 启动

第一次启动需要下载Kafka、Flink和约10MB的Kafka Connector：

```bash
cd kafka-flink-learning
docker compose up -d --build
```

查看服务：

```bash
docker compose ps
```

Flink Web UI：<http://localhost:8081>

查看Flink提交日志：

```bash
docker compose logs flink-submit
```

## 5. 发送样例事件

`sample-producer`会在首次启动时自动把`samples/events.txt`发送到raw Topic。也可以再次执行，观察重复事件：

```bash
docker compose run --rm sample-producer
```

样例格式为：

```text
KafkaKey|JSONValue
```

Kafka Key不是JSON的一部分；它负责Partition选择。

## 6. 查看原始与清洗结果

查看原始事件：

```bash
docker compose exec kafka /opt/kafka/bin/kafka-console-consumer.sh \
  --bootstrap-server kafka:9092 \
  --topic raw-agent-events \
  --from-beginning \
  --timeout-ms 5000 \
  --property print.key=true \
  --property key.separator=' | '
```

查看清洗结果：

```bash
docker compose exec kafka /opt/kafka/bin/kafka-console-consumer.sh \
  --bootstrap-server kafka:9092 \
  --topic clean-agent-events \
  --from-beginning \
  --timeout-ms 5000 \
  --property print.key=true \
  --property key.separator=' | '
```

查看Consumer Group与Offset：

```bash
docker compose exec kafka /opt/kafka/bin/kafka-consumer-groups.sh \
  --bootstrap-server kafka:9092 \
  --describe \
  --group flink-agent-event-cleaner-v1
```

## 7. 需要重点观察什么

1. `raw-agent-events`有全部输入，包括非法JSON和未知事件类型。
2. `clean-agent-events`只留下有效的两种事件。
3. 空用户被转换成`anonymous`。
4. 相同Key会进入相同Partition，但Kafka不保证跨Partition全局顺序。
5. 不同Consumer Group可以从头读取同一批事件，互不影响。
6. 重新发送样例会产生重复事件；生产系统必须设计event_id去重或幂等Sink。

## 8. 实现时必须注意

- Schema演进：事件需要`schema_version`；字段不能随意改名或改变含义。
- Key设计：Key决定顺序与数据倾斜。所有消息使用同一个Key会让并行度退化为1。
- 交付语义：at-most-once、at-least-once、exactly-once含义不同；端到端exactly-once还要求Sink配合事务或幂等。
- Checkpoint存储：示例使用容器本地目录，只适合学习；生产应使用持久共享存储。
- Event Time：按业务发生时间做窗口时要配置Watermark，并定义允许迟到时间。
- Backpressure：下游慢时Flink会反压上游，需要监控busy/backPressured指标与Kafka Lag。
- 安全：生产Kafka需要TLS/SASL、ACL与凭据管理，本示例为本机明文连接。
- 可观测性：监控Consumer Lag、吞吐、失败Checkpoint、重启次数和脏数据比例。
- 资源成本：Kafka Broker、Flink JobManager和TaskManager都有JVM与运维成本，小流量不应为了技术栈完整而上线。

## 9. 停止与清理

停止但保留Kafka数据：

```bash
docker compose down
```

删除容器和Kafka Volume，从头实验：

```bash
docker compose down -v
```

## 10. 推荐的后续练习

完成当前清洗后，可以依次增加：

1. 按`user_id`统计一分钟问题数量的滚动窗口。
2. 加入事件时间与Watermark，模拟迟到事件。
3. 新建第二个Consumer Group，验证同一Topic可以独立消费。
4. 停止TaskManager再恢复，观察Checkpoint恢复。
5. 用`event_id`实现去重状态，并设置状态TTL。
