def test_growth_worker_enforces_minimum_parallel_batch():
    from app.services import growth_worker_executor as gwe

    assert gwe.GROWTH_REQUIRED_LEASE_BATCH == 10
    assert gwe.LEASE_BATCH_SIZE >= 10
    assert gwe.MAX_PARALLEL_TASKS >= gwe.LEASE_BATCH_SIZE


def test_growth_worker_status_exposes_parallel_lease_config():
    from app.services import growth_worker_executor as gwe

    status = gwe.get_worker_status()

    assert "max_parallel" in status
    assert "lease_batch_size" in status
    assert "lease_duration_seconds" in status
    assert status["lease_batch_size"] >= 10
    assert status["max_parallel"] >= status["lease_batch_size"]
