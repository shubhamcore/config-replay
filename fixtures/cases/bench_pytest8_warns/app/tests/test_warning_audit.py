import pytest

from warning_audit.audit import count_warnings


def _quiet():
    return None


def test_clean_callable_emits_no_warnings():
    with pytest.warns(None) as record:
        _quiet()
    assert len(record) == 0
    assert count_warnings(_quiet) == 0
