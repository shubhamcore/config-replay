from version_utils.compare import older_than


def test_numeric_version_ordering():
    assert older_than("1.2", "1.10") is True
    assert older_than("2.0", "1.9") is False
