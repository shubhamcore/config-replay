"""Money splitting for invoices."""
from decimal import Decimal


def split(amount: str, parts: int) -> list[str]:
    total = Decimal(amount)
    share = (total / parts).quantize(Decimal("0.01"))
    return [str(share)] * parts
