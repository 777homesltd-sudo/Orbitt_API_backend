"""
AirRev Engine — Investment Calculator Service
All the financial math: Cap Rate, CoC Return, Cash Flow, GRM
Canadian-specific: 25yr amortization, Calgary property tax rates
"""

import math
from typing import Optional
from app.core.config import settings
from app.services.seasonality import monthly_revenue as _monthly_revenue, SEASONALITY_NOTE
from app.models.schemas import (
    MortgageBreakdown,
    LTRAnalysis,
    STRAnalysis,
    InvestmentSummary,
    PropertyDetails,
    AnalysisType,
)


class InvestmentCalculator:

    def __init__(self):
        self.cfg = settings

    # ──────────────────────────────────────
    # MORTGAGE
    # ──────────────────────────────────────

    def calculate_mortgage(
        self,
        purchase_price: float,
        interest_rate: Optional[float] = None,
        down_payment_pct: Optional[float] = None,
        amortization_years: Optional[int] = None,
    ) -> MortgageBreakdown:
        # A zero is a real answer (0% down is not allowed, but 0% interest is a valid test), so
        # only None means "not given".
        rate = interest_rate if interest_rate is not None else self.cfg.DEFAULT_INTEREST_RATE
        dp_pct = down_payment_pct if down_payment_pct is not None else self.cfg.DEFAULT_DOWN_PAYMENT_PCT
        amort = amortization_years if amortization_years else self.cfg.DEFAULT_AMORTIZATION_YEARS

        down_payment = purchase_price * dp_pct
        loan_amount = purchase_price - down_payment

        # Canadian mortgage: semi-annual compounding converted to monthly
        # Effective annual rate from semi-annual: (1 + r/2)^2 - 1
        semi_annual_rate = rate / 2
        effective_annual = (1 + semi_annual_rate) ** 2 - 1
        monthly_rate = (1 + effective_annual) ** (1 / 12) - 1

        n = amort * 12
        if monthly_rate > 0:
            monthly_payment = (
                loan_amount * monthly_rate * (1 + monthly_rate) ** n
            ) / ((1 + monthly_rate) ** n - 1)
        else:
            monthly_payment = loan_amount / n

        return MortgageBreakdown(
            purchase_price=purchase_price,
            down_payment=round(down_payment, 2),
            down_payment_pct=dp_pct,
            loan_amount=round(loan_amount, 2),
            interest_rate=rate,
            amortization_years=amort,
            monthly_payment=round(monthly_payment, 2),
            annual_payment=round(monthly_payment * 12, 2),
        )

    # ──────────────────────────────────────
    # PROPERTY TAX ESTIMATE
    # ──────────────────────────────────────

    # Mill rates (residential, 2025) and assessment ratios by city
    # Source: municipal budget documents. Update annually.
    # Format: city_key -> (mill_rate, assessment_ratio)
    CITY_TAX_PARAMS: dict = {
        # Calgary: effective rate of about 0.665% of assessed value. The City's 2026 figures for a
        # typical $706,000 home are $2,747 municipal plus $1,948 provincial = $4,695. Alberta
        # assesses at market value, so there is no assessment ratio (1.00).
        "calgary":    (0.00665, 1.00),
        "edmonton":   (0.0098, 0.90),
        "airdrie":    (0.0062, 0.90),
        "chestermere":(0.0070, 0.90),
        "okotoks":    (0.0075, 0.90),
        "red deer":   (0.0110, 0.90),
        "lethbridge": (0.0115, 0.90),
        "canmore":    (0.0045, 0.90),
        "kelowna":    (0.0042, 0.85),
        "vancouver":  (0.0026, 1.00),
        "victoria":   (0.0038, 1.00),
        "toronto":    (0.0067, 1.00),
        "ottawa":     (0.0101, 1.00),
        "montreal":   (0.0111, 1.00),
        "halifax":    (0.0122, 0.90),
    }

    def estimate_property_tax(
        self,
        purchase_price: float,
        community: str = "",
        city: str = "Calgary",
    ) -> float:
        """
        City-aware property tax estimate using residential mill rates.
        Falls back to Calgary rate if city not in lookup table.
        """
        city_key = city.lower().strip()
        mill_rate, assessment_ratio = self.CITY_TAX_PARAMS.get(
            city_key,
            (self.cfg.DEFAULT_PROPERTY_TAX_RATE, 0.90),  # Calgary fallback
        )
        assessed_value = purchase_price * assessment_ratio
        return round(assessed_value * mill_rate, 2)

    # ──────────────────────────────────────
    # LTR ANALYSIS
    # ──────────────────────────────────────

    def calculate_ltr(
        self,
        property: PropertyDetails,
        mortgage: MortgageBreakdown,
        monthly_rent: float,
        vacancy_rate: Optional[float] = None,
    ) -> LTRAnalysis:
        vacancy = vacancy_rate if vacancy_rate is not None else self.cfg.DEFAULT_VACANCY_RATE_LTR
        price = property.list_price

        # Revenue
        annual_gross = monthly_rent * 12
        vacancy_allowance = annual_gross * vacancy
        egi = annual_gross - vacancy_allowance  # Effective Gross Income

        # Expenses
        property_tax = self.estimate_property_tax(price, property.community, property.city)
        insurance = price * 0.003             # ~0.3% for LTR landlord insurance
        maintenance = price * 0.01            # 1% rule for maintenance reserve
        mgmt_fee = egi * self.cfg.DEFAULT_MANAGEMENT_FEE_LTR
        utilities = 0                         # Tenant pays in most Calgary LTR
        condo_fees = (property.condo_fee_monthly or 0) * 12

        total_expenses = property_tax + insurance + maintenance + mgmt_fee + utilities + condo_fees
        noi = egi - total_expenses

        # Returns
        cap_rate = noi / price if price > 0 else 0
        annual_cash_flow = noi - mortgage.annual_payment
        monthly_cash_flow = annual_cash_flow / 12
        coc = annual_cash_flow / mortgage.down_payment if mortgage.down_payment > 0 else 0
        grm = price / annual_gross if annual_gross > 0 else 0

        return LTRAnalysis(
            estimated_monthly_rent=monthly_rent,
            annual_gross_revenue=round(annual_gross, 2),
            vacancy_allowance=round(vacancy_allowance, 2),
            effective_gross_income=round(egi, 2),
            property_tax_annual=round(property_tax, 2),
            insurance_annual=round(insurance, 2),
            maintenance_annual=round(maintenance, 2),
            management_fee_annual=round(mgmt_fee, 2),
            utilities_annual=round(utilities, 2),
            condo_fees_annual=round(condo_fees, 2),
            total_annual_expenses=round(total_expenses, 2),
            noi=round(noi, 2),
            cap_rate=round(cap_rate, 4),
            cap_rate_display=f"{round(cap_rate * 100, 2)}%",
            annual_cash_flow=round(annual_cash_flow, 2),
            monthly_cash_flow=round(monthly_cash_flow, 2),
            cash_on_cash_return=round(coc, 4),
            cash_on_cash_display=f"{round(coc * 100, 2)}%",
            gross_rent_multiplier=round(grm, 2),
        )

    # ──────────────────────────────────────
    # STR ANALYSIS
    # ──────────────────────────────────────

    def calculate_str(
        self,
        property: PropertyDetails,
        mortgage: MortgageBreakdown,
        nightly_rate: float,
        occupancy_rate: Optional[float] = None,
        nearby_airbnbs: Optional[list] = None,
        management_fee_pct: Optional[float] = None,
        cleaning_pct: Optional[float] = None,
        used_default_assumptions: bool = False,
    ) -> STRAnalysis:
        price = property.list_price
        occupancy = occupancy_rate if occupancy_rate is not None else 0.35

        # Allow per-request overrides; fall back to config defaults
        mgmt_pct = (
            management_fee_pct
            if management_fee_pct is not None
            else self.cfg.DEFAULT_STR_MANAGEMENT_FEE
        )
        clean_pct = (
            cleaning_pct
            if cleaning_pct is not None
            else self.cfg.DEFAULT_STR_CLEANING_PCT
        )

        # Revenue (nights booked)
        nights_booked_per_year = 365 * occupancy
        annual_gross = nightly_rate * nights_booked_per_year
        vacancy_allowance = annual_gross * (1 - occupancy)
        egi = annual_gross

        # Expenses (STR has more ops costs)
        airbnb_fee = egi * self.cfg.DEFAULT_AIRBNB_HOST_FEE
        cleaning = egi * clean_pct                   # 10% of revenue by default
        property_tax = self.estimate_property_tax(price, property.community, property.city)
        insurance = price * 0.005                    # STR insurance ~0.5% (higher than LTR)
        maintenance = price * 0.015                  # Higher wear and tear
        mgmt_fee = egi * mgmt_pct                    # 25% cohost commission by default
        supplies = 1200                              # Toiletries, linens replacement annual
        condo_fees = (property.condo_fee_monthly or 0) * 12

        total_expenses = (
            airbnb_fee + cleaning + property_tax + insurance
            + maintenance + mgmt_fee + supplies + condo_fees
        )
        noi = egi - total_expenses

        # Returns
        cap_rate = noi / price if price > 0 else 0
        annual_cash_flow = noi - mortgage.annual_payment
        monthly_cash_flow = annual_cash_flow / 12
        coc = annual_cash_flow / mortgage.down_payment if mortgage.down_payment > 0 else 0

        # Neighbourhood comps
        avg_neighbourhood_nightly = None
        avg_neighbourhood_occ = None
        is_turnkey = False

        if nearby_airbnbs:
            rates = [a.get("nightly_rate", 0) for a in nearby_airbnbs if a.get("nightly_rate")]
            occs = [a.get("occupancy_rate", 0) for a in nearby_airbnbs if a.get("occupancy_rate")]
            avg_neighbourhood_nightly = round(sum(rates) / len(rates), 2) if rates else None
            avg_neighbourhood_occ = round(sum(occs) / len(occs), 4) if occs else None
            is_turnkey = any(a.get("is_active_airbnb") for a in nearby_airbnbs)

        monthly = _monthly_revenue(annual_gross, occupancy, property.city)

        return STRAnalysis(
            estimated_nightly_rate=nightly_rate,
            estimated_occupancy_rate=occupancy,
            annual_gross_revenue=round(annual_gross, 2),
            vacancy_allowance=round(vacancy_allowance, 2),
            effective_gross_income=round(egi, 2),
            airbnb_host_fee_annual=round(airbnb_fee, 2),
            cleaning_costs_annual=round(cleaning, 2),
            property_tax_annual=round(property_tax, 2),
            insurance_annual=round(insurance, 2),
            maintenance_annual=round(maintenance, 2),
            management_fee_annual=round(mgmt_fee, 2),
            supplies_annual=round(supplies, 2),
            condo_fees_annual=round(condo_fees, 2),
            total_annual_expenses=round(total_expenses, 2),
            noi=round(noi, 2),
            cap_rate=round(cap_rate, 4),
            cap_rate_display=f"{round(cap_rate * 100, 2)}%",
            annual_cash_flow=round(annual_cash_flow, 2),
            monthly_cash_flow=round(monthly_cash_flow, 2),
            cash_on_cash_return=round(coc, 4),
            cash_on_cash_display=f"{round(coc * 100, 2)}%",
            nearby_airbnbs=nearby_airbnbs or [],
            avg_neighbourhood_nightly_rate=avg_neighbourhood_nightly,
            avg_neighbourhood_occupancy=avg_neighbourhood_occ,
            is_turnkey_active=is_turnkey,
            monthly_revenue=monthly,
            seasonality_note=SEASONALITY_NOTE if monthly else None,
            used_default_assumptions=used_default_assumptions,
        )

    # ──────────────────────────────────────
    # INVESTMENT SUMMARY
    # ──────────────────────────────────────

    def generate_summary(
        self,
        ltr: Optional[LTRAnalysis],
        str_analysis: Optional[STRAnalysis],
        analysis_type: AnalysisType,
    ) -> InvestmentSummary:
        """
        Human-readable investment recommendation based on the numbers.
        """
        best_strategy = "LTR"
        best_coc = ltr.cash_on_cash_return if ltr else -99
        best_cap = ltr.cap_rate if ltr else 0

        if str_analysis and str_analysis.cash_on_cash_return > best_coc:
            best_strategy = "STR"
            best_coc = str_analysis.cash_on_cash_return
            best_cap = str_analysis.cap_rate

        # Recommendation thresholds (Canadian market calibrated)
        if best_coc >= 0.08:
            recommendation = "Strong Buy"
            confidence = "High"
        elif best_coc >= 0.04:
            recommendation = "Buy"
            confidence = "Medium"
        elif best_coc >= 0.0:
            recommendation = "Hold"
            confidence = "Medium"
        else:
            recommendation = "Avoid"
            confidence = "High"

        # Key insight
        if best_coc < 0:
            best_monthly = (
                str_analysis.monthly_cash_flow
                if best_strategy == "STR" and str_analysis
                else (ltr.monthly_cash_flow if ltr else 0)
            )
            key_insight = (
                f"Negative cash flow of C${abs(best_monthly):,.0f}/mo as {best_strategy}. "
                f"Consider {'STR strategy' if best_strategy == 'LTR' else 'price negotiation'} "
                f"or larger down payment to improve returns."
            )
        elif best_coc < 0.05:
            key_insight = (
                f"Modest {best_cap * 100:.1f}% cap rate. Viable long-term hold "
                f"with appreciation potential in {best_strategy} configuration."
            )
        else:
            key_insight = (
                f"Strong {best_coc * 100:.1f}% cash-on-cash return as {best_strategy}. "
                f"Cap rate of {best_cap * 100:.1f}%."
            )

        return InvestmentSummary(
            recommendation=recommendation,
            confidence=confidence,
            best_strategy=best_strategy,
            key_insight=key_insight,
        )


# Singleton
calculator = InvestmentCalculator()
