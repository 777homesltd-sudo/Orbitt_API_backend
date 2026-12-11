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

    # Effective residential property tax as a share of assessed value, municipal plus
    # education and other levies on the tax bill, 2026 unless noted.
    # Format: city_key -> (total_rate, assessment_ratio). Assessments in all these places are
    # at market value, so the ratio is 1.00 (the old 0.90 did not exist anywhere).
    # Confidence: A = official city or province figures, B = derived from official
    # figures, C = third party site or older year. Refresh each spring.
    CITY_TAX_PARAMS: dict = {
        # Alberta
        "calgary":     (0.00665, 1.00),   # A  City of Calgary 2026: 0.0038906 city + 0.0027593 province
        "edmonton":    (0.01030, 1.00),   # B  Bylaw 21442 municipal 0.0077419, education about 25% of bill
        "airdrie":     (0.00646, 1.00),   # C  third party 2026 total 0.6456%
        "chestermere": (0.00620, 1.00),   # B  municipal 3.573 per 1000, education 42% of bill
        "okotoks":     (0.00675, 1.00),   # B  2026 average bill $3,044 municipal + $1,878 education on $729,500
        "red deer":    (0.00973, 1.00),   # A  Red Deer 2026 residential total 0.0097289
        "lethbridge":  (0.01050, 1.00),   # B  municipal 7.9541 + education 2.5019 per 1000 (plus small Green Acres levy)
        "canmore":     (0.00450, 1.00),   # C  NOT verified, old figure kept (no 2026 source found)
        # British Columbia
        "kelowna":     (0.00440, 1.00),   # B  2025 total about 4.2 to 4.5 per 1000
        "vancouver":   (0.00340, 1.00),   # C  third party 2026 all in about 0.336%
        "victoria":    (0.00566, 1.00),   # B  2026 all in residential 5.6559 per 1000
        # Ontario
        "toronto":     (0.00767, 1.00),   # A  City of Toronto 2026 total residential 0.767311%
        "ottawa":      (0.01227, 1.00),   # B  2025 urban total $1,226 per $100,000 (2026 not yet found)
        # Quebec
        "montreal":    (0.00520, 1.00),   # C  municipal only (Ville-Marie), school tax and borough extras not included
        # Nova Scotia
        "halifax":     (0.01127, 1.00),   # C  third party, 2026/27 urban residential
    }

    def estimate_property_tax(
        self,
        purchase_price: float,
        community: str = "",
        city: str = "Calgary",
    ) -> float:
        """
        City-aware property tax estimate: purchase price times the effective rate.
        Falls back to a rough middle rate if the city is not in the table.
        """
        city_key = city.lower().strip()
        mill_rate, assessment_ratio = self.CITY_TAX_PARAMS.get(
            city_key,
            (self.cfg.DEFAULT_PROPERTY_TAX_RATE, 1.00),  # unknown city: rough middle rate
        )
        assessed_value = purchase_price * assessment_ratio
        return round(assessed_value * mill_rate, 2)

    @staticmethod
    def _maintenance_factor(property_type: str) -> float:
        """
        Maintenance reserve is a share of price. For a condo the building envelope, roof and
        common areas are paid from the condo fee (now counted separately), so the owner's own
        reserve is about half of what a house needs. This is a rule of thumb, not market data.
        """
        t = (property_type or "").lower()
        return 0.5 if ("condo" in t or "apartment" in t) else 1.0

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
        maintenance = price * 0.01 * self._maintenance_factor(property.property_type)  # 1% rule, half for condos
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
        maintenance = price * 0.015 * self._maintenance_factor(property.property_type)  # higher wear and tear, half for condos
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
