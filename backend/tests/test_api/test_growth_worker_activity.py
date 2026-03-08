import pytest

from app.api.v1 import growth


def _scoped_user():
    return {"id": "test", "business_profile_id": "11111111-1111-1111-1111-111111111111"}


@pytest.mark.asyncio
async def test_growth_worker_activity_reports_has_activity(monkeypatch):
    async def _fake_queue_stats(_business_profile_id):
        return {
            "by_status": {"pending": 3, "leased": 2, "running": 1},
            "pending_by_type": {"radar_scan": 3},
            "total_pending": 3,
            "total_running": 3,
        }

    def _fake_worker_status():
        return {
            "running": True,
            "heartbeat": "2026-02-20T11:00:00",
            "last_error": None,
            "tasks_processed": 10,
            "tasks_failed": 1,
            "max_parallel": 10,
            "lease_batch_size": 10,
            "lease_duration_seconds": 600,
        }

    monkeypatch.setattr("app.services.growth_worker_executor.get_task_queue_stats", _fake_queue_stats)
    monkeypatch.setattr("app.services.growth_worker_executor.get_worker_status", _fake_worker_status)

    result = await growth.get_growth_worker_activity(current_user=_scoped_user())

    assert result["success"] is True
    assert result["has_activity"] is True
    assert result["tasks_pending"] == 3
    assert result["tasks_running"] == 3
    assert result["currently_executing"] is True
    assert result["queued_tasks"] == {"radar_scan": 3}


@pytest.mark.asyncio
async def test_growth_worker_activity_reports_idle(monkeypatch):
    async def _fake_queue_stats(_business_profile_id):
        return {
            "by_status": {},
            "pending_by_type": {},
            "total_pending": 0,
            "total_running": 0,
        }

    def _fake_worker_status():
        return {
            "running": False,
            "heartbeat": None,
            "last_error": None,
            "tasks_processed": 0,
            "tasks_failed": 0,
            "max_parallel": 10,
            "lease_batch_size": 10,
            "lease_duration_seconds": 600,
        }

    monkeypatch.setattr("app.services.growth_worker_executor.get_task_queue_stats", _fake_queue_stats)
    monkeypatch.setattr("app.services.growth_worker_executor.get_worker_status", _fake_worker_status)

    result = await growth.get_growth_worker_activity(current_user=_scoped_user())

    assert result["success"] is True
    assert result["has_activity"] is False
    assert result["tasks_pending"] == 0
    assert result["tasks_running"] == 0
    assert result["currently_executing"] is False
