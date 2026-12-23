from datetime import date, timedelta
from decimal import Decimal

import pytest

from app.core import DomainError
from app.population import BAND_POSITIONS, Snapshot, as_of_day, band_result, report_dates
from app.reports import Report, distribution, empty_organization


def trend(start, end, interval="month"):
    return Report.model_validate({"time": {"mode": "trend", "from": start, "to": end, "interval": interval}}).time


def error_code(call):
    with pytest.raises(DomainError) as info:
        call()
    return info.value.code


def test_as_of_day_defaults_to_today_and_rejects_the_future():
    assert as_of_day() == date.today()
    assert as_of_day(date(2024, 5, 1)) == date(2024, 5, 1)
    assert error_code(lambda: as_of_day(date.today() + timedelta(days=1))) == "FUTURE_DATE"


def test_snapshot_dates():
    assert report_dates(Snapshot(as_of=date(2024, 2, 29))) == [date(2024, 2, 29)]
    future = Snapshot(as_of=date.today() + timedelta(days=1))
    assert error_code(lambda: report_dates(future)) == "FUTURE_DATE"


def test_monthly_trend_ends_each_month_and_on_the_final_date():
    dates = report_dates(trend("2025-01-15", "2025-03-05"))
    assert dates == [date(2025, 1, 31), date(2025, 2, 28), date(2025, 3, 5)]
    assert report_dates(trend("2024-12-01", "2025-01-31")) == [date(2024, 12, 31), date(2025, 1, 31)]


def test_yearly_trend():
    assert report_dates(trend("2023-06-01", "2025-03-01", "year")) == [
        date(2023, 12, 31),
        date(2024, 12, 31),
        date(2025, 3, 1),
    ]


def test_trend_period_validation_and_point_limit():
    assert error_code(lambda: report_dates(trend("2025-02-01", "2025-01-01"))) == "INVALID_PERIOD"
    tomorrow = (date.today() + timedelta(days=1)).isoformat()
    assert error_code(lambda: report_dates(trend("2025-01-01", tomorrow))) == "INVALID_PERIOD"
    assert len(report_dates(trend("2020-01-01", "2024-12-31"))) == 60
    assert error_code(lambda: report_dates(trend("2010-01-01", "2025-01-01"))) == "TOO_MANY_POINTS"


BAND = {"comparison_basis": "base", "minimum": Decimal(100), "midpoint": Decimal(150), "maximum": Decimal(200)}


@pytest.mark.parametrize(
    ("base", "expected"),
    [
        (Decimal(90), ("below", Decimal("0.6"), Decimal(10))),
        (Decimal(100), ("within", Decimal(100) / 150, None)),  # Band edges are inclusive.
        (Decimal(150), ("within", Decimal(1), None)),
        (Decimal(200), ("within", Decimal(200) / 150, None)),
        (Decimal(230), ("above", Decimal(230) / 150, Decimal(30))),
    ],
)
def test_band_result_positions(base, expected):
    assert band_result({"base": base, "ctc": Decimal(999)}, BAND) == expected


def test_band_result_without_band_or_comparable_amount():
    assert band_result({"base": Decimal(1)}, None) == ("unassigned", None, None)
    assert band_result({"base": None, "ctc": Decimal(5)}, BAND) == ("unavailable", None, None)
    assert band_result({"ctc": Decimal(250)}, {**BAND, "comparison_basis": "ctc"})[0] == "above"


def test_distribution_uses_ten_equal_buckets():
    values = [Decimal(n) for n in (0, 5, 10, 95, 100)]
    buckets = distribution(values)
    assert len(buckets) == 10
    assert [b["count"] for b in buckets] == [2, 1, 0, 0, 0, 0, 0, 0, 0, 2]
    assert buckets[0]["min"] == 0 and buckets[0]["max"] == 10 and buckets[-1]["max"] == 100
    assert [b["upper_inclusive"] for b in buckets] == [False] * 9 + [True]
    assert sum(b["count"] for b in buckets) == len(values)


def test_distribution_of_identical_or_no_values():
    single = distribution([Decimal(7), Decimal(7)])
    assert single[0]["count"] == 2 and single[0]["min"] == 7 and single[0]["max"] == 8
    assert distribution([]) == []


def test_empty_organization_includes_requested_metrics_only():
    group = empty_organization(["headcount", "total", "band_counts", "distribution", "component_mix"])
    assert group["headcount"] == 0 and group["total"] is None
    assert group["band_counts"] == dict.fromkeys(BAND_POSITIONS, 0)
    assert group["distribution"] == [] and group["component_mix"] == {}
    assert "median" not in empty_organization(["headcount"])
