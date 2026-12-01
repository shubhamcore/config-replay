from archive.reader import read_sample


def test_gzip_roundtrip_works():
    assert read_sample() == "ok"
