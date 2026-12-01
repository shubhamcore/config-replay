from version_gate.gate import is_legacy_version


def test_legacy_version_string_is_recognised():
    # packaging 21.x parses PEP 440 versions into Version and everything else
    # into LegacyVersion; packaging 22+ dropped LegacyVersion entirely.
    assert is_legacy_version("1.0-dev") is True
