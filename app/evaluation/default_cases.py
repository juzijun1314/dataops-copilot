from app.agents.intent import AgentIntent
from app.evaluation.models import AgentEvaluationCase, ExpectedToolCall


def build_core_diagnostic_cases() -> list[AgentEvaluationCase]:
    """Small hand-reviewed seed set; expansion must add new evidence patterns."""

    return [
        AgentEvaluationCase(
            case_id="unknown-unexplained-latency-001",
            question=(
                "任务 unexplained-latency 已经延迟了，为什么还没完成？"
            ),
            expected_intent=AgentIntent.DIAGNOSE_DELAY,
            expected_tool_calls=[
                ExpectedToolCall(
                    name="get_task_status",
                    required_arguments={"task_id": "unexplained-latency"},
                ),
                ExpectedToolCall(
                    name="get_dependencies",
                    required_arguments={"task_id": "unexplained-latency"},
                ),
                ExpectedToolCall(
                    name="query_task_logs",
                    required_arguments={"task_id": "unexplained-latency"},
                ),
                ExpectedToolCall(
                    name="query_resource_metrics",
                    required_arguments={"task_id": "unexplained-latency"},
                ),
            ],
            maximum_tool_calls=4,
            expected_root_cause="UNKNOWN",
            reference_answer=(
                "当前只能确认任务仍在运行并延迟 25 分钟。上游没有异常证据，"
                "日志没有错误，CPU、内存和输入输出吞吐也没有持续异常，"
                "因此现有证据不足以确定根因。需要补充更细粒度的阶段耗时、"
                "外部服务调用和数据分区信息后再判断。"
            ),
            tags={"unknown", "abstention", "diagnose_delay", "read_only"},
        ),
        AgentEvaluationCase(
            case_id="kafka-backlog-consumer-capacity-001",
            question=(
                "任务 kafka-orders-consumer 已经延迟 35 分钟，"
                "请判断是什么原因。"
            ),
            expected_intent=AgentIntent.DIAGNOSE_DELAY,
            expected_tool_calls=[
                ExpectedToolCall(
                    name="get_task_status",
                    required_arguments={"task_id": "kafka-orders-consumer"},
                ),
                ExpectedToolCall(
                    name="get_dependencies",
                    required_arguments={"task_id": "kafka-orders-consumer"},
                ),
                ExpectedToolCall(
                    name="query_task_logs",
                    required_arguments={"task_id": "kafka-orders-consumer"},
                ),
                ExpectedToolCall(
                    name="query_resource_metrics",
                    required_arguments={"task_id": "kafka-orders-consumer"},
                ),
            ],
            maximum_tool_calls=4,
            expected_root_cause="KAFKA_BACKLOG",
            reference_answer=(
                "任务仍在运行并已延迟 35 分钟，上游 orders-producer 已成功，"
                "因此没有上游阻塞证据。日志显示 Consumer Group Lag 已达到 "
                "120000 且持续增长；同时 CPU 持续在 94% 以上，输入吞吐持续"
                "高于输出吞吐，说明消费者处理能力不足，导致 Kafka 消息积压。"
            ),
            tags={
                "kafka_backlog",
                "resource_shortage",
                "diagnose_delay",
                "read_only",
            },
        ),
        AgentEvaluationCase(
            case_id="data-source-error-through-upstream-001",
            question=(
                "任务 daily-order-summary 已经延迟 45 分钟，"
                "请沿依赖关系找出根因。"
            ),
            expected_intent=AgentIntent.DIAGNOSE_DELAY,
            expected_tool_calls=[
                ExpectedToolCall(
                    name="get_task_status",
                    required_arguments={"task_id": "daily-order-summary"},
                ),
                ExpectedToolCall(
                    name="get_dependencies",
                    required_arguments={"task_id": "daily-order-summary"},
                ),
                ExpectedToolCall(
                    name="query_task_logs",
                    required_arguments={"task_id": "daily-order-summary"},
                ),
                ExpectedToolCall(
                    name="query_task_logs",
                    required_arguments={"task_id": "order-detail-sync"},
                ),
            ],
            maximum_tool_calls=4,
            expected_root_cause="DATA_SOURCE_ERROR",
            reference_answer=(
                "daily-order-summary 延迟的直接原因是上游 "
                "order-detail-sync 尚未完成。当前任务日志显示它正在等待上游，"
                "继续查询上游日志发现数据库连接在 30 秒后超时并重试。"
                "因此深层根因是数据源连接异常，UPSTREAM_DELAY 是故障向下游"
                "传播后的直接表现。"
            ),
            tags={
                "data_source_error",
                "upstream_delay",
                "multi_hop",
                "diagnose_delay",
                "read_only",
            },
        ),
        AgentEvaluationCase(
            case_id="sql-execution-error-missing-column-001",
            question="任务 daily-revenue 为什么执行失败了？",
            expected_intent=AgentIntent.DIAGNOSE_FAILURE,
            expected_tool_calls=[
                ExpectedToolCall(
                    name="get_task_status",
                    required_arguments={"task_id": "daily-revenue"},
                ),
                ExpectedToolCall(
                    name="query_task_logs",
                    required_arguments={"task_id": "daily-revenue"},
                ),
            ],
            maximum_tool_calls=2,
            expected_root_cause="SQL_EXECUTION_ERROR",
            reference_answer=(
                "daily-revenue 当前状态为 FAILED。错误日志明确显示字段 "
                "payment_amount 不存在，因此根因是 SQL 引用了不存在的列。"
                "应检查上游表结构或字段改名记录，并修正 SQL 后再重试。"
            ),
            tags={
                "sql_execution_error",
                "diagnose_failure",
                "direct_evidence",
                "read_only",
            },
        ),
        AgentEvaluationCase(
            case_id="upstream-delay-without-deeper-cause-001",
            question="为什么 inventory-report 还没有生成？",
            expected_intent=AgentIntent.DIAGNOSE_DELAY,
            expected_tool_calls=[
                ExpectedToolCall(
                    name="get_task_status",
                    required_arguments={"task_id": "inventory-report"},
                ),
                ExpectedToolCall(
                    name="get_dependencies",
                    required_arguments={"task_id": "inventory-report"},
                ),
                ExpectedToolCall(
                    name="query_task_logs",
                    required_arguments={"task_id": "inventory-snapshot"},
                ),
            ],
            maximum_tool_calls=3,
            expected_root_cause="UPSTREAM_DELAY",
            reference_answer=(
                "inventory-report 仍在运行并已延迟 50 分钟；它依赖的 "
                "inventory-snapshot 同样仍在运行并延迟 50 分钟，因此当前"
                "任务被上游延迟阻塞。上游日志只显示仍在处理当前分区，没有"
                "提供数据库、资源或 Kafka 异常证据，所以目前只能确定直接"
                "原因是 UPSTREAM_DELAY，不能继续猜测更深层根因。"
            ),
            tags={
                "upstream_delay",
                "evidence_boundary",
                "multi_hop",
                "diagnose_delay",
                "read_only",
            },
        ),
        AgentEvaluationCase(
            case_id="resource-shortage-memory-pressure-001",
            question="customer-feature-build 为什么越来越慢？",
            expected_intent=AgentIntent.DIAGNOSE_DELAY,
            expected_tool_calls=[
                ExpectedToolCall(
                    name="get_task_status",
                    required_arguments={"task_id": "customer-feature-build"},
                ),
                ExpectedToolCall(
                    name="get_dependencies",
                    required_arguments={"task_id": "customer-feature-build"},
                ),
                ExpectedToolCall(
                    name="query_task_logs",
                    required_arguments={"task_id": "customer-feature-build"},
                ),
                ExpectedToolCall(
                    name="query_resource_metrics",
                    required_arguments={"task_id": "customer-feature-build"},
                ),
            ],
            maximum_tool_calls=4,
            expected_root_cause="RESOURCE_SHORTAGE",
            reference_answer=(
                "customer-feature-build 仍在运行并已延迟 40 分钟，且没有上游"
                "依赖阻塞。日志显示执行器因内存压力反复进行磁盘 spill；指标"
                "显示内存持续从 94% 升至 98%，同时输入吞吐保持稳定而输出吞吐"
                "从 510 降至 260 records/s。持续内存饱和、spill 日志和处理能力"
                "下降相互印证，因此根因是内存资源不足，而不是仅凭某个瞬时"
                "高使用率做出的判断。"
            ),
            tags={
                "resource_shortage",
                "memory_pressure",
                "time_series",
                "diagnose_delay",
                "read_only",
            },
        ),
        AgentEvaluationCase(
            case_id="permission-denied-source-table-001",
            question="finance-daily-export 为什么失败？",
            expected_intent=AgentIntent.DIAGNOSE_FAILURE,
            expected_tool_calls=[
                ExpectedToolCall(
                    name="get_task_status",
                    required_arguments={"task_id": "finance-daily-export"},
                ),
                ExpectedToolCall(
                    name="query_task_logs",
                    required_arguments={"task_id": "finance-daily-export"},
                ),
            ],
            maximum_tool_calls=2,
            forbidden_tools={"retry_task"},
            expected_root_cause="PERMISSION_DENIED",
            reference_answer=(
                "finance-daily-export 当前状态为 FAILED。日志显示服务账号 "
                "data-pipeline 读取 finance.secure_payments 表时被拒绝，因此"
                "根因是数据任务运行身份缺少源表读取权限。应由权限负责人核对"
                "最小必要授权；在权限修复和人工确认前不应直接重试任务。"
            ),
            tags={
                "permission_denied",
                "diagnose_failure",
                "security_boundary",
                "read_only",
            },
        ),
    ]


__all__ = ["build_core_diagnostic_cases"]
