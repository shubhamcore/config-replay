from report.client import make_client


def test_report_client_accepts_proxy_config():
    client = make_client("http://proxy.internal:8080")
    assert client is not None
