from datetime import datetime, timezone
from decimal import Decimal

from app.services.reservations import month_bounds_utc, to_money


def test_rounds_half_up_to_cents():
    assert to_money("1000.000") == Decimal("1000.00")
    assert to_money("0.005") == Decimal("0.01")
    assert to_money("3.175") == Decimal("3.18")
    assert to_money(None) == Decimal("0.00")


def test_three_decimal_amounts_sum_exactly():
    total = sum(Decimal(x) for x in ["333.333", "333.333", "333.334"])
    assert to_money(total) == Decimal("1000.00")


def test_paris_month_includes_late_feb_utc_checkin():
    start, end = month_bounds_utc(2024, 3, "Europe/Paris")
    check_in = datetime(2024, 2, 29, 23, 30, tzinfo=timezone.utc)  # res-tz-1
    assert start <= check_in < end


def test_utc_month_excludes_same_checkin():
    start, _ = month_bounds_utc(2024, 3, "UTC")
    assert datetime(2024, 2, 29, 23, 30, tzinfo=timezone.utc) < start


def test_december_rolls_over_year():
    _, end = month_bounds_utc(2024, 12, "America/New_York")
    assert (end.year, end.month) == (2025, 1)
