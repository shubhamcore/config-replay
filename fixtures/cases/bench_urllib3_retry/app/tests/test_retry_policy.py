from retry_policy.policy import retry_methods


def test_retry_policy_lists_idempotent_methods():
    methods = retry_methods()
    assert "GET" in methods
    assert "PUT" in methods
