"""Authoritative server-side pricing and Indian GST calculation (integer paise)."""
from dataclasses import dataclass
from decimal import Decimal, ROUND_HALF_UP
from app.core.config import Settings


def round_half_up_int(numerator: int, denominator: int) -> int:
    if denominator <= 0:
        raise ValueError("Denominator must be positive")
    val = (Decimal(numerator) / Decimal(denominator)).quantize(
        Decimal("1"), rounding=ROUND_HALF_UP
    )
    return int(val)


@dataclass(frozen=True)
class TaxSplit:
    taxable_value_paise: int
    tax_paise: int
    cgst_paise: int
    sgst_paise: int
    igst_paise: int
    cess_paise: int = 0


def compute_line_tax_inclusive(
    *,
    line_gross_paise: int,
    gst_rate_bps: int,
    place_of_supply_state: str,
    seller_state_code: str,
) -> TaxSplit:
    """
    Split a tax-inclusive gross line amount (paise) into taxable base + GST components.
    BR-02: tax = round_half_up(price * rate / (10000 + rate))
    BR-03: Intra-state -> equal CGST + SGST; Inter-state -> IGST.
    """
    if line_gross_paise < 0:
        raise ValueError("line_gross_paise cannot be negative")
    if gst_rate_bps == 0:
        return TaxSplit(
            taxable_value_paise=line_gross_paise,
            tax_paise=0,
            cgst_paise=0,
            sgst_paise=0,
            igst_paise=0,
        )

    line_tax = round_half_up_int(line_gross_paise * gst_rate_bps, 10000 + gst_rate_bps)
    taxable = line_gross_paise - line_tax

    if place_of_supply_state == seller_state_code:
        cgst = line_tax // 2
        sgst = line_tax - cgst
        igst = 0
    else:
        cgst = 0
        sgst = 0
        igst = line_tax

    return TaxSplit(
        taxable_value_paise=taxable,
        tax_paise=line_tax,
        cgst_paise=cgst,
        sgst_paise=sgst,
        igst_paise=igst,
    )


def compute_shipping_paise(*, subtotal_paise: int, settings: Settings) -> tuple[int, int | None]:
    """Return (shipping_paise, free_shipping_remaining_paise)."""
    if subtotal_paise == 0:
        return 0, settings.SHIPPING_FREE_OVER_PAISE
    if subtotal_paise >= settings.SHIPPING_FREE_OVER_PAISE:
        return 0, 0
    remaining = max(0, settings.SHIPPING_FREE_OVER_PAISE - subtotal_paise)
    return settings.SHIPPING_FLAT_FEE_PAISE, remaining
