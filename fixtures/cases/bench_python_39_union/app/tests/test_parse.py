from pipeline.parse import parse_label


def test_parse_label_handles_missing_value():
    assert parse_label(None) == ""
    assert parse_label("  orders ") == "orders"
