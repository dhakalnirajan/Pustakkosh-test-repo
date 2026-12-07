from app.main import _feedback_prompt_rate


def test_feedback_sampling_starts_frequent_for_new_reader_and_tenant():
    assert _feedback_prompt_rate(0, 0) == 1.0
    assert _feedback_prompt_rate(4, 99) == 1.0


def test_feedback_sampling_tapers_for_reader_history():
    assert _feedback_prompt_rate(5, 0) == 0.65
    assert _feedback_prompt_rate(100, 0) < _feedback_prompt_rate(15, 0)
    assert _feedback_prompt_rate(1000, 0) >= 0.08


def test_feedback_sampling_tapers_across_tenant_as_users_contribute():
    rates = [_feedback_prompt_rate(0, n) for n in (0, 100, 500, 2_000, 10_000, 50_000)]
    assert rates == sorted(rates, reverse=True)
    assert rates[-1] == 0.15


def test_sampling_uses_stricter_reader_or_tenant_rate():
    assert _feedback_prompt_rate(0, 2_000) == 0.4
    assert _feedback_prompt_rate(100, 0) < 0.45
