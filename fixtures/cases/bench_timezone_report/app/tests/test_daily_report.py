from daily_report.report import reporting_date

# 2024-03-01T02:00:00Z
SAMPLE_TS = 1709258400


def test_reporting_date_matches_utc_day():
    assert reporting_date(SAMPLE_TS) == "2024-03-01"
