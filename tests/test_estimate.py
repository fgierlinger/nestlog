from decimal import Decimal

from nestlog.core.valuation import estimate


def test_worked_example():
    # Land 650 m² × 346.20 €/m² = 225,030; building 110 m² × 2,900 €/m² × 0.60 = 191,400.
    result = estimate(
        plot_area=Decimal("650"),
        living_area=Decimal("110"),
        land_price=Decimal("346.2"),
        construction_cost=Decimal("2900"),
        condition_factor=Decimal("0.6"),
    )

    assert result.land_value == 225030
    assert result.building_value == 191400
    assert result.value == 416430
    # The range is ±8 % around the estimate.
    assert (result.low, result.high) == (383116, 449744)
    assert result.missing == []


def test_difference_from_the_asking_price():
    result = estimate(
        Decimal("650"), Decimal("110"), Decimal("346.2"), Decimal("2900"), Decimal("0.6")
    )

    assert result.difference(438500) == Decimal("5.3")  # (438,500 − 416,430) / 416,430
    assert result.difference(395000) == Decimal("-5.1")
    assert result.difference(None) is None


def test_missing_inputs_are_named_and_nothing_is_estimated():
    result = estimate(None, Decimal("110"), None, Decimal("2900"), None)

    assert result.value is None
    assert result.missing == ["plot area", "land price", "condition factor"]
