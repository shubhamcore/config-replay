from billing.money import split


def test_split_sums_back_to_total():
    values = split("10.00", 3)
    assert sum(float(v) for v in values) == 10.00
