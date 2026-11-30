SET 'execution.runtime-mode' = 'streaming';
SET 'execution.checkpointing.interval' = '10 s';
SET 'execution.checkpointing.mode' = 'EXACTLY_ONCE';
SET 'execution.attached' = 'false';
SET 'pipeline.name' = 'agent-event-cleanup-v1';

CREATE TABLE raw_agent_events (
    kafka_key STRING,
    schema_version INT,
    event_id STRING,
    user_id STRING,
    event_type STRING,
    payload STRING,
    occurred_at STRING,
    kafka_partition BIGINT METADATA FROM 'partition' VIRTUAL,
    kafka_offset BIGINT METADATA FROM 'offset' VIRTUAL
) WITH (
    'connector' = 'kafka',
    'topic' = 'raw-agent-events',
    'properties.bootstrap.servers' = 'kafka:9092',
    'properties.group.id' = 'flink-agent-event-cleaner-v1',
    'scan.startup.mode' = 'earliest-offset',
    'key.format' = 'raw',
    'key.fields' = 'kafka_key',
    'value.format' = 'json',
    'value.fields-include' = 'EXCEPT_KEY',
    'value.json.fail-on-missing-field' = 'false',
    'value.json.ignore-parse-errors' = 'true'
);

CREATE TABLE clean_agent_events (
    kafka_key STRING,
    schema_version INT,
    event_id STRING,
    user_id STRING,
    event_type STRING,
    payload STRING,
    occurred_at STRING
) WITH (
    'connector' = 'kafka',
    'topic' = 'clean-agent-events',
    'properties.bootstrap.servers' = 'kafka:9092',
    'key.format' = 'raw',
    'key.fields' = 'kafka_key',
    'value.format' = 'json',
    'value.fields-include' = 'EXCEPT_KEY',
    'sink.delivery-guarantee' = 'at-least-once'
);

INSERT INTO clean_agent_events
SELECT
    kafka_key,
    schema_version,
    event_id,
    COALESCE(NULLIF(TRIM(user_id), ''), 'anonymous') AS user_id,
    UPPER(TRIM(event_type)) AS event_type,
    payload,
    occurred_at
FROM raw_agent_events
WHERE schema_version = 1
  AND event_id IS NOT NULL
  AND UPPER(TRIM(event_type)) IN ('QUESTION_SUBMITTED', 'RUN_FINISHED');
