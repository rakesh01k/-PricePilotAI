import re
from difflib import SequenceMatcher

from app.services.currency import to_inr


def normalize_name(value: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", value.lower()).strip()


def match_confidence(left, right) -> float:
    """Deterministic candidate score; model number mismatches block a confident match."""
    lm, rm = normalize_name(left.model_number or ""), normalize_name(right.model_number or "")
    if lm and rm and lm != rm:
        return 0.0
    names = SequenceMatcher(None, normalize_name(left.name), normalize_name(right.name)).ratio()
    brand_match = bool(left.brand and right.brand and left.brand.lower() == right.brand.lower())
    category_match = bool(left.category and right.category and left.category.lower() == right.category.lower())
    return min(1.0, names * 0.78 + brand_match * 0.15 + category_match * 0.07)


def summarize_reviews(text: str) -> dict:
    """Small, auditable lexicon baseline; never presented as an LLM result."""
    positive = ("good", "great", "excellent", "reliable", "fast", "value", "comfortable", "quality")
    negative = ("bad", "poor", "broken", "slow", "overheat", "defect", "expensive", "issue", "complaint")
    sentences = [s.strip() for s in re.split(r"(?<=[.!?])\s+", text or "") if s.strip()]
    pos = [s for s in sentences if any(w in s.lower() for w in positive)]
    neg = [s for s in sentences if any(w in s.lower() for w in negative)]
    return {"method": "deterministic_keyword_baseline", "positive_count": len(pos), "negative_count": len(neg),
            "positive_examples": pos[:5], "negative_examples": neg[:5],
            "sentiment": "positive" if len(pos) > len(neg) else "negative" if len(neg) > len(pos) else "mixed_or_unknown"}


def score_offers(products, budget=None):
    if not products:
        return []
    prepared = [(p, (getattr(p, "currency", None) or "INR").upper(), to_inr(p.price, getattr(p, "currency", None))) for p in products]
    use_inr = all(inr is not None for _, _, inr in prepared)
    values = [inr for _, _, inr in prepared] if use_inr else [p.price for p, _, _ in prepared]
    floor, ceiling = min(values), max(values)
    ranked = []
    for p, currency, inr in prepared:
        base_price = inr if use_inr else p.price
        price_score = 1.0 if ceiling == floor else 1 - (base_price - floor) / (ceiling - floor)
        delivery_score = 1.0 if p.delivery_days is None else max(0.0, 1 - p.delivery_days / 30)
        warranty_score = 0.5 if not p.warranty else 1.0
        available = (p.availability or "").lower() not in {"unavailable", "out of stock"}
        score = 0.65 * price_score + 0.2 * delivery_score + 0.15 * warranty_score
        if not available:
            score = 0
        within_budget = True if budget is None else (inr is not None and inr <= budget)
        ranked.append({"product_id": p.id, "score": round(score, 4), "within_budget": within_budget,
                       "currency": currency, "price_inr": inr,
                       "explanation": "Deterministic score from relative price, delivery time, warranty presence, and availability.",
                       "method": "business_rules"})
    currency_penalty = 0 if use_inr else 1
    return sorted(ranked, key=lambda row: (not row["within_budget"], currency_penalty if row["currency"] != "INR" else 0, -row["score"]))
