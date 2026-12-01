"""Report the dependency versions the test suite ran against.

Triage for "works on CI, fails here" starts by making the library version
visible in the captured output, so the failure log always names the versions
the code actually imported.
"""


def pytest_report_header(config):
    import httpx

    return f"report-client deps: httpx {httpx.__version__}"
