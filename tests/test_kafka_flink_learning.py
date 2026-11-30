from pathlib import Path


ROOT = Path(__file__).resolve().parents[1] / "kafka-flink-learning"


def test_learning_stack_is_isolated_from_main_compose() -> None:
    main_compose = (ROOT.parent / "docker-compose.yml").read_text()
    learning_compose = (ROOT / "docker-compose.yml").read_text()
    assert "flink-jobmanager" not in main_compose
    assert "raw-agent-events" not in main_compose
    assert "flink-jobmanager" in learning_compose
    assert "raw-agent-events" in learning_compose
    assert "clean-agent-events" in learning_compose


def test_flink_learning_job_performs_real_cleaning_rules() -> None:
    sql = (ROOT / "flink/clean_events.sql").read_text()
    assert "value.json.ignore-parse-errors' = 'true'" in sql
    assert "COALESCE(NULLIF(TRIM(user_id), ''), 'anonymous')" in sql
    assert "UPPER(TRIM(event_type))" in sql
    assert "event_id IS NOT NULL" in sql


def test_learning_images_and_connector_are_pinned() -> None:
    compose = (ROOT / "docker-compose.yml").read_text()
    dockerfile = (ROOT / "flink/Dockerfile").read_text()
    assert "apache/kafka:4.4.0@sha256:" in compose
    assert "flink:2.2.0-scala_2.12@sha256:" in dockerfile
    assert "flink-sql-connector-kafka-5.0.0-2.2.jar" in dockerfile
    assert "5605c691d11a501382c383fecba37a7a552467da5ab7ba904ef5d6f3d62c5616" in dockerfile
