"""
AirRev Engine: market seasonality

Turns a yearly STR gross revenue into 12 monthly amounts that add up to the
same yearly total, using a month by month occupancy pattern for the market.

The pattern is internal. It is used for the numbers and the chart only. The
source of the pattern is never returned to the browser.

Calgary index: average of 1, 2 and 3 bedroom occupancy for each calendar month
over three years (Dec 2023 to Nov 2026), divided by the yearly average.
1.00 means a normal month. Read from a chart, so each value is good to about
plus or minus 0.05. Refresh each quarter. Rates are not seasonal in this
version (flat), so true revenue seasonality is probably a little steeper.

Only markets listed here get a monthly breakdown. Any other city returns None
and the caller falls back to what it did before.
"""

from typing import List, Optional

MONTH_DAYS = [31, 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31]

# Jan to Dec. 1.00 = a normal month.
OCCUPANCY_INDEX = {
    "calgary": [0.639, 0.727, 0.766, 0.823, 0.966, 1.267,
                1.506, 1.474, 1.252, 0.988, 0.788, 0.804],
}

MAX_MONTHLY_OCCUPANCY = 0.95

# Always shown with the monthly numbers. Change the months here if the data window changes.
MONTHS_OF_HISTORY = 36
SEASONALITY_NOTE = (
    f"Historic estimated averages only, based on a {MONTHS_OF_HISTORY} month trend. "
    "Not a forecast."
)


def has_seasonality(city: Optional[str]) -> bool:
    return (city or "").strip().lower() in OCCUPANCY_INDEX


def monthly_revenue(
    annual_gross: float,
    occupancy: float,
    city: Optional[str],
) -> Optional[List[float]]:
    """
    Split annual_gross into 12 months (Jan to Dec). The 12 values add up to
    annual_gross exactly (to the cent). Returns None if the city has no
    pattern, or if there is no revenue to split.
    """
    key = (city or "").strip().lower()
    index = OCCUPANCY_INDEX.get(key)
    if not index or annual_gross <= 0 or occupancy <= 0:
        return None

    # Occupancy for each month, never above 95 percent, never below zero.
    month_occ = [max(0.0, min(occupancy * i, MAX_MONTHLY_OCCUPANCY)) for i in index]
    weights = [o * d for o, d in zip(month_occ, MONTH_DAYS)]
    total = sum(weights)
    if total <= 0:
        return None

    values = [round(annual_gross * w / total, 2) for w in weights]
    # Put any rounding cents into the biggest month so the sum is exact.
    drift = round(annual_gross - sum(values), 2)
    if drift:
        values[values.index(max(values))] = round(max(values) + drift, 2)
    return values
