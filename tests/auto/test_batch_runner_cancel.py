from server.crownland_site.telemetry import batch_runner


def test_request_cancel_flag_roundtrip():
    run_id = 99999
    try:
        batch_runner.clear_cancel_request(run_id)
        assert batch_runner.is_cancel_requested(run_id) is False

        first = batch_runner.request_cancel(run_id)
        assert first is True
        assert batch_runner.is_cancel_requested(run_id) is True

        second = batch_runner.request_cancel(run_id)
        assert second is False
        assert batch_runner.is_cancel_requested(run_id) is True
    finally:
        batch_runner.clear_cancel_request(run_id)
