from pathlib import Path

from alembic import command
from alembic.config import Config
from alembic.script import ScriptDirectory
from sqlalchemy import create_engine, inspect, text


PROJECT_ROOT = Path(__file__).resolve().parents[1]


def test_initial_migration_upgrades_and_downgrades(tmp_path: Path) -> None:
    database_url = f"sqlite:///{tmp_path / 'migration.db'}"
    config = Config(str(PROJECT_ROOT / "alembic.ini"))
    config.set_main_option("sqlalchemy.url", database_url.replace("%", "%%"))

    command.upgrade(config, "head")

    engine = create_engine(database_url)
    with engine.connect() as connection:
        inspector = inspect(connection)
        assert inspector.get_table_names() == [
            "alembic_version",
            "conversation_messages",
            "conversation_sessions",
            "evaluation_case_dispatches",
            "evaluation_case_results",
            "evaluation_case_runs",
            "evaluation_cases",
            "evaluation_dataset_versions",
            "evaluation_datasets",
            "evaluation_runs",
            "knowledge_chunks",
            "knowledge_documents",
            "task_attempts",
            "task_events",
            "task_outbox",
            "task_results",
            "tasks",
            "tool_audit_records",
            "trace_spans",
        ]
        assert [
            column["name"]
            for column in inspector.get_columns("conversation_sessions")
        ] == [
            "id",
            "actor_id",
            "title",
            "created_at",
            "updated_at",
        ]
        assert inspector.get_indexes("conversation_sessions") == [
            {
                "name": "ix_conversation_sessions_actor_updated",
                "column_names": ["actor_id", "updated_at"],
                "unique": 0,
                "dialect_options": {},
            }
        ]
        assert [
            column["name"]
            for column in inspector.get_columns("conversation_messages")
        ] == [
            "id",
            "session_id",
            "content",
            "idempotency_key",
            "run_id",
            "created_at",
        ]
        assert [column["name"] for column in inspector.get_columns("tasks")] == [
            "id",
            "name",
            "payload",
            "status",
            "version",
            "created_at",
            "updated_at",
            "idempotency_key",
            "trace_id",
            "actor_id",
        ]
        columns_by_name = {
            column["name"]: column for column in inspector.get_columns("tasks")
        }
        created_at_column = columns_by_name["created_at"]
        updated_at_column = columns_by_name["updated_at"]
        assert not created_at_column["nullable"]
        assert not updated_at_column["nullable"]
        assert inspector.get_check_constraints("tasks") == [
            {"sqltext": "version >= 1", "name": "ck_tasks_version"}
        ]
        task_indexes = sorted(
            inspector.get_indexes("tasks"),
            key=lambda index: index["name"],
        )
        assert task_indexes == [
            {
                "name": "ix_tasks_actor_name_created",
                "column_names": ["actor_id", "name", "created_at"],
                "unique": 0,
                "dialect_options": {},
            },
            {
                "name": "ix_tasks_actor_name_status_created",
                "column_names": ["actor_id", "name", "status", "created_at"],
                "unique": 0,
                "dialect_options": {},
            },
            {
                "name": "ix_tasks_idempotency_key",
                "column_names": ["idempotency_key"],
                "unique": 1,
                "dialect_options": {},
            },
            {
                "name": "ix_tasks_status_created_at",
                "column_names": ["status", "created_at"],
                "unique": 0,
                "dialect_options": {},
            },
            {
                "name": "ix_tasks_trace_id",
                "column_names": ["trace_id"],
                "unique": 1,
                "dialect_options": {},
            }
        ]
        assert [
            column["name"] for column in inspector.get_columns("task_events")
        ] == [
            "id",
            "task_id",
            "from_status",
            "to_status",
            "version",
            "created_at",
        ]
        assert inspector.get_foreign_keys("task_events") == [
            {
                "name": None,
                "constrained_columns": ["task_id"],
                "referred_schema": None,
                "referred_table": "tasks",
                "referred_columns": ["id"],
                "options": {},
            }
        ]
        assert inspector.get_indexes("task_events") == [
            {
                "name": "ix_task_events_task_id_created_at",
                "column_names": ["task_id", "created_at"],
                "unique": 0,
                "dialect_options": {},
            }
        ]
        assert [
            column["name"] for column in inspector.get_columns("task_results")
        ] == [
            "id",
            "task_id",
            "thread_id",
            "final_answer",
            "steps",
            "trace",
            "total_tokens",
            "approval_request",
            "created_at",
            "updated_at",
        ]
        assert inspector.get_indexes("task_results") == [
            {
                "name": "ix_task_results_task_id",
                "column_names": ["task_id"],
                "unique": 1,
                "dialect_options": {},
            }
        ]
        assert [
            column["name"]
            for column in inspector.get_columns("tool_audit_records")
        ] == [
            "id",
            "operation_id",
            "actor_id",
            "action",
            "resource_type",
            "resource_id",
            "status",
            "trace_id",
            "started_at",
            "finished_at",
            "error_type",
        ]
        assert inspector.get_unique_constraints("tool_audit_records") == [
            {
                "name": None,
                "column_names": ["operation_id"],
            }
        ]
        assert [
            column["name"] for column in inspector.get_columns("task_attempts")
        ] == [
            "id",
            "task_id",
            "attempt_number",
            "status",
            "lease_token",
            "started_at",
            "heartbeat_at",
            "finished_at",
            "last_error",
        ]
        assert sorted(
            inspector.get_indexes("task_attempts"),
            key=lambda index: index["name"],
        ) == [
            {
                "name": "ix_task_attempts_status_heartbeat_at",
                "column_names": ["status", "heartbeat_at"],
                "unique": 0,
                "dialect_options": {},
            },
            {
                "name": "ix_task_attempts_task_id_started_at",
                "column_names": ["task_id", "started_at"],
                "unique": 0,
                "dialect_options": {},
            },
        ]
        assert [
            column["name"] for column in inspector.get_columns("trace_spans")
        ] == [
            "span_id",
            "trace_id",
            "attempt_id",
            "parent_span_id",
            "name",
            "status",
            "started_at",
            "ended_at",
            "duration_ms",
            "attributes",
            "error_type",
            "error_message",
        ]
        assert inspector.get_foreign_keys("trace_spans") == [
            {
                "name": None,
                "constrained_columns": ["attempt_id"],
                "referred_schema": None,
                "referred_table": "task_attempts",
                "referred_columns": ["id"],
                "options": {},
            }
        ]
        assert sorted(
            inspector.get_indexes("trace_spans"),
            key=lambda index: index["name"],
        ) == [
            {
                "name": "ix_trace_spans_attempt_id_started_at",
                "column_names": ["attempt_id", "started_at"],
                "unique": 0,
                "dialect_options": {},
            },
            {
                "name": "ix_trace_spans_name_started_at",
                "column_names": ["name", "started_at"],
                "unique": 0,
                "dialect_options": {},
            },
            {
                "name": "ix_trace_spans_parent_span_id",
                "column_names": ["parent_span_id"],
                "unique": 0,
                "dialect_options": {},
            },
            {
                "name": "ix_trace_spans_status_started_at",
                "column_names": ["status", "started_at"],
                "unique": 0,
                "dialect_options": {},
            },
            {
                "name": "ix_trace_spans_trace_id_started_at",
                "column_names": ["trace_id", "started_at"],
                "unique": 0,
                "dialect_options": {},
            },
        ]
        assert [
            column["name"]
            for column in inspector.get_columns("knowledge_chunks")
        ] == [
            "chunk_id",
            "document_id",
            "position",
            "content",
            "start_character",
            "end_character",
            "source",
            "metadata",
            "embedding",
        ]
        assert inspector.get_indexes("knowledge_chunks") == [
            {
                "name": "ix_knowledge_chunks_document_id_position",
                "column_names": ["document_id", "position"],
                "unique": 0,
                "dialect_options": {},
            }
        ]
        assert [
            column["name"]
            for column in inspector.get_columns("evaluation_datasets")
        ] == ["id", "name", "description", "created_at"]
        assert [
            column["name"]
            for column in inspector.get_columns("evaluation_dataset_versions")
        ] == ["id", "dataset_id", "version_number", "created_at"]
        assert [
            column["name"]
            for column in inspector.get_columns("evaluation_cases")
        ] == [
            "id",
            "version_id",
            "position",
            "case_key",
            "question",
            "tags",
            "definition",
        ]
        version_uniques = inspector.get_unique_constraints(
            "evaluation_dataset_versions"
        )
        assert version_uniques == [
            {
                "name": "uq_evaluation_dataset_versions_dataset_version",
                "column_names": ["dataset_id", "version_number"],
            }
        ]
        case_uniques = sorted(
            inspector.get_unique_constraints("evaluation_cases"),
            key=lambda constraint: constraint["name"],
        )
        assert case_uniques == [
            {
                "name": "uq_evaluation_cases_version_case_key",
                "column_names": ["version_id", "case_key"],
            },
            {
                "name": "uq_evaluation_cases_version_position",
                "column_names": ["version_id", "position"],
            },
        ]
        case_run_columns = {
            column["name"]: column
            for column in inspector.get_columns("evaluation_case_runs")
        }
        assert case_run_columns["task_id"]["nullable"] is True
        assert "question" not in {
            column["name"]
            for column in inspector.get_columns("evaluation_case_dispatches")
        }
        assert inspector.get_foreign_keys("evaluation_case_runs") == [
            {
                "name": None,
                "constrained_columns": ["run_id"],
                "referred_schema": None,
                "referred_table": "evaluation_runs",
                "referred_columns": ["id"],
                "options": {},
            },
            {
                "name": None,
                "constrained_columns": ["task_id"],
                "referred_schema": None,
                "referred_table": "tasks",
                "referred_columns": ["id"],
                "options": {},
            },
        ]
        assert [
            column["name"]
            for column in inspector.get_columns("evaluation_case_results")
        ] == [
            "id",
            "run_id",
            "dataset_version_id",
            "case_key",
            "task_id",
            "agent_result",
            "evaluation",
            "created_at",
            "performance",
        ]
        assert sorted(
            inspector.get_unique_constraints("evaluation_case_results"),
            key=lambda constraint: constraint["name"],
        ) == [
            {
                "name": "uq_evaluation_case_results_run_case_key",
                "column_names": ["run_id", "case_key"],
            },
            {
                "name": "uq_evaluation_case_results_task_id",
                "column_names": ["task_id"],
            },
        ]

        current_revision = connection.execute(
            text("SELECT version_num FROM alembic_version")
        ).scalar_one()
        assert current_revision == ScriptDirectory.from_config(config).get_current_head()
    engine.dispose()

    command.downgrade(config, "base")

    engine = create_engine(database_url)
    assert "tasks" not in inspect(engine).get_table_names()
    assert "task_events" not in inspect(engine).get_table_names()
    assert "task_attempts" not in inspect(engine).get_table_names()
    assert "task_results" not in inspect(engine).get_table_names()
    assert "tool_audit_records" not in inspect(engine).get_table_names()
    assert "knowledge_chunks" not in inspect(engine).get_table_names()
    assert "evaluation_datasets" not in inspect(engine).get_table_names()
    assert "evaluation_dataset_versions" not in inspect(engine).get_table_names()
    assert "evaluation_cases" not in inspect(engine).get_table_names()
    assert "evaluation_runs" not in inspect(engine).get_table_names()
    assert "evaluation_case_runs" not in inspect(engine).get_table_names()
    assert "evaluation_case_dispatches" not in inspect(engine).get_table_names()
    assert "evaluation_case_results" not in inspect(engine).get_table_names()
    engine.dispose()
