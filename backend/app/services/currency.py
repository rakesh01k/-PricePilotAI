import os
from typing import Optional


def fx_rate_to_inr(currency: Optional[str]) -> Optional[float]:
    code = (currency or "INR").upper()
    if code == "INR":
        return 1.0
    raw = os.getenv(f"FX_RATE_{code}_TO_INR")
    if not raw:
        return None
    try:
        rate = float(raw)
    except ValueError:
        return None
    return rate if rate > 0 else None


def to_inr(price: float, currency: Optional[str]) -> Optional[float]:
    rate = fx_rate_to_inr(currency)
    if rate is None:
        return None
    return round(float(price) * rate, 6)
