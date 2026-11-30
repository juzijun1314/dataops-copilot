from pathlib import Path

from app.tasks.beat_app import app as beat_app


def test_beat_entrypoint_has_all_periodic_schedules() -> None:
    assert set(beat_app.conf.beat_schedule) == {
        "dispatch-pending-task-outbox",
        "dispatch-pending-evaluation-cases",
        "reconcile-active-evaluation-runs",
    }


def test_compose_separates_worker_and_beat_entrypoints() -> None:
    project_root = Path(__file__).resolve().parents[1]
    compose = (project_root / "docker-compose.yml").read_text(encoding="utf-8")
    worker_section, beat_section = compose.split("  beat:\n", maxsplit=1)

    assert "app.tasks.production_app:app" in worker_section
    assert "app.tasks.beat_app:app" not in worker_section
    assert "app.tasks.beat_app:app" in beat_section
    assert "app.tasks.production_app:app" not in beat_section
