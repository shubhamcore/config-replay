from config_loader.loader import api_base


def test_api_base_is_https():
    assert api_base().startswith("https://")
