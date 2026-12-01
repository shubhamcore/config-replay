"""Audit helper: run a callable and count warnings it emits."""
import warnings


def count_warnings(callable_) -> int:
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        callable_()
    return len(caught)
