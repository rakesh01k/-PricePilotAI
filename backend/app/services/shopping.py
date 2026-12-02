"""Live retailer shopping search through Serper.dev."""
import math
import os
import re
from difflib import SequenceMatcher
from datetime import datetime, timezone

from app.services.serper_shopping import ShoppingProviderError, search_shopping as serper_search

QUERY_STOPWORDS = {
    "the", "a", "an", "for", "with", "and", "or", "price", "prices", "buy", "shop", "online",
    "best", "cheap", "cheapest", "compare", "under", "below", "above", "over", "upto", "up", "to",
    "in", "india", "available", "new", "latest", "popular", "affordable", "good", "great",
    "smartphone", "mobile", "phone", "product", "deal", "deals", "that", "has", "have", "by",
}
PRICE_WORDS = {"under", "below", "above", "over", "upto"}
ACCESSORY_WORDS = {"case", "cover", "protector", "tempered", "glass", "screen", "charger", "charging",
                    "cable", "adapter", "skin", "stand", "holder", "replacement", "spare", "backcover"}
MODEL_VARIANTS = {"pro", "plus", "mini", "max", "ultra", "fe", "lite", "se", "fold", "flip"}
QUERY_CORRECTIONS = {"protien": "protein"}
# Shopping titles say "sneakers"/"trainers" where users type "shoe(s)"; normalize both sides.
SYNONYMS = {"shoe": "sneaker", "shoes": "sneaker", "trainer": "sneaker", "trainers": "sneaker",
            "footwear": "sneaker", "sneakers": "sneaker"}
# Generic words shared by many unrelated listings; a matched phrase made only of these
# (e.g. "tennis sneaker") is not evidence of the requested product.
GENERIC_WORDS = {"men", "man", "men's", "women", "woman", "women's", "unisex", "adult", "kid", "kids",
                 "child", "children", "youth", "boy", "girl", "tennis", "sneaker", "court", "indoor",
                 "outdoor", "sport", "sports", "running", "gym", "walking", "badminton", "wide", "fit",
                 "at", "for", "the", "and"}


def _stem(token):
    return token[:-1] if len(token) > 4 and token.endswith("s") and not token.endswith("ss") else token


# Tokens are stemmed/synonym-normalized before comparison, so normalize the generic set too.
GENERIC_WORDS = {SYNONYMS.get(_stem(w), _stem(w)) for w in GENERIC_WORDS}
WEIGHT_UNIT_GRAMS = {"kg": 1000, "g": 1, "lb": 453.59237, "lbs": 453.59237, "oz": 28.349523125}
MEASUREMENT_UNITS = r"(?:kg|g|lb|lbs|oz|ml|l|cm|mm|gb|tb|mb)"


def query_terms(query):
    compact = re.sub(rf"(?<=\d)\s+(?={MEASUREMENT_UNITS}\b)", "", query.casefold())
    raw = re.findall(r"\d+(?:\.\d+)?[a-z]+|\d+(?:\.\d+)?|[a-z]+", compact)
    terms = []
    skip_budget_value = False
    for token in raw:
        if skip_budget_value:
            skip_budget_value = False
            if token.isdigit() or re.match(r"^\d+(?:\.\d+)?k$", token):
                continue
        if token in PRICE_WORDS:
            skip_budget_value = True
            continue
        if token not in QUERY_STOPWORDS:
            terms.append(_stem(token))
    return list(dict.fromkeys(terms))


def _remove_equivalent_imperial_weight(query):
    metric_text = re.sub(r"\([^)]*\)", " ", query)
    metric = re.search(r"(?<!\w)(\d+(?:\.\d+)?)\s*(kg|g)\b", metric_text, flags=re.IGNORECASE)
    if not metric:
        return query
    metric_grams = float(metric.group(1)) * WEIGHT_UNIT_GRAMS[metric.group(2).casefold()]

    def remove_conversion(match):
        imperial = re.fullmatch(r"\s*(\d+(?:\.\d+)?)\s*(lb|lbs|oz)\s*", match.group(1), flags=re.IGNORECASE)
        if not imperial:
            return match.group(0)
        imperial_grams = float(imperial.group(1)) * WEIGHT_UNIT_GRAMS[imperial.group(2).casefold()]
        return " " if math.isclose(metric_grams, imperial_grams, rel_tol=0.03) else match.group(0)

    return re.sub(r"\(([^()]*)\)", remove_conversion, query)


def normalize_search_query(query):
    normalized = re.sub(
        r"\s+([,.;])",
        r"\1",
        " ".join(_remove_equivalent_imperial_weight(query).split()),
    )
    normalized = re.sub(r"\bmac\s*[- ]?book\b", "macbook", normalized, flags=re.IGNORECASE)
    for misspelling, correction in QUERY_CORRECTIONS.items():
        normalized = re.sub(rf"\b{misspelling}\b", correction, normalized, flags=re.IGNORECASE)
    return normalized


def matches_query(query, title):
    normalized_query = normalize_search_query(query)
    query_tokens = [QUERY_CORRECTIONS.get(SYNONYMS.get(token, token), SYNONYMS.get(token, token))
                    for token in query_terms(normalized_query)]
    title_sequence = [SYNONYMS.get(_stem(token), _stem(token)) for token in query_terms(title)]
    title_tokens = set(title_sequence)
    if not query_tokens:
        return False
    # Keep product families distinct even when a brand or broad modifier overlaps.
    # For example, searching for protein should not return a creatine-only powder.
    product_families = (
        {"protein", "whey", "casein", "albumin"},
        {"creatine"},
        {"bcaa"},
    )
    for family in product_families:
        if set(query_tokens) & family and not title_tokens & family:
            return False
    def term_matches(token):
        if token in title_tokens:
            return True
        # Allow a small typo in ordinary words, but never fuzz numeric model identifiers.
        # This keeps case/typo tolerant searches from crossing between model numbers.
        if len(token) < 5 or any(char.isdigit() for char in token):
            return False
        return any(
            len(candidate) >= 5 and SequenceMatcher(None, token, candidate).ratio() >= 0.82
            for candidate in title_tokens
        )
    # Preserve exact short product/model searches. For longer natural-language queries,
    # require model identifiers and a strong overlap while allowing descriptive words to vary.
    identifiers = [token for token in query_tokens if any(char.isdigit() for char in token)]
    if not all(token in title_tokens for token in identifiers):
        return False
    requested_variants = set(query_tokens) & MODEL_VARIANTS
    returned_variants = title_tokens & MODEL_VARIANTS
    if requested_variants and (returned_variants - requested_variants):
        return False
    descriptive_terms = [token for token in query_tokens if token not in identifiers]
    if identifiers and descriptive_terms and not any(term_matches(token) for token in descriptive_terms):
        return False
    overlap = sum(term_matches(token) for token in query_tokens)
    if overlap == 0:
        return False
    # A consecutive brand/model phrase (e.g. "varion ii") in the title is a strong signal even
    # when natural-language filler words (audience, use case) are absent from shopping titles.
    # Phrases made only of generic words ("tennis sneaker") do not count.
    title_bigrams = {tuple(title_sequence[i:i + 2]) for i in range(len(title_sequence) - 1)}
    query_bigrams = {tuple(query_tokens[i:i + 2]) for i in range(len(query_tokens) - 1)}
    strong_phrase_match = any(
        pair in title_bigrams and not all(token in GENERIC_WORDS for token in pair)
        for pair in query_bigrams
    )
    # Live shopping titles omit descriptive intent words (audience, use case, and budget).
    # Model identifiers stay exact; other words use a conservative token-overlap threshold,
    # relaxed when a full model phrase matches consecutively.
    threshold = 0.5 if not strong_phrase_match else 0.3
    if overlap / float(len(query_tokens)) < threshold:
        return False
    accessory_intent = bool(set(query_tokens) & ACCESSORY_WORDS)
    if not accessory_intent and title_tokens & ACCESSORY_WORDS:
        return False
    return True


def configured():
    return bool(os.getenv("SERPER_API_KEY"))


async def search(query, limit=20, allow_spelling_retry=True):
    if not configured():
        return {"configured": False, "provider": "serper_shopping", "offers": [],
                "message": "Live shopping search needs SERPER_API_KEY in backend/.env."}
    normalized_query = normalize_search_query(query)
    try:
        rows = await serper_search(normalized_query, limit)
    except ShoppingProviderError as exc:
        return {"configured": True, "provider": "serper_shopping", "offers": [], "count": 0,
                "error": str(exc)}
    timestamp = datetime.now(timezone.utc).isoformat()
    offers, rejected = [], 0
    seen = set()
    for row in rows:
        if not matches_query(query, row["title"]):
            rejected += 1
            continue
        key = (re.sub(r"[^a-z0-9]+", " ", row["title"].casefold()).strip(),
               row["source"].casefold(), round(row["price"], 2))
        if key in seen:
            continue
        seen.add(key)
        offers.append({"name": row["title"], "retailer": row["source"], "price": row["price"],
                       "currency": row["currency"], "url": row["link"], "rating": None,
                       "review_count": None, "image": row["thumbnail"],
                       "source_type": "live_serper_shopping", "observed_at": timestamp,
                       "product_id": None, "direct": True})
    offers.sort(key=lambda item: item["price"])
    return {"configured": True, "provider": "serper_shopping", "query": query,
            "offers": offers[:max(1, min(limit, 100))], "count": min(len(offers), limit),
            "observed_at": timestamp, "rejected_irrelevant_count": rejected,
            "message": ("No matching products were returned by Serper.dev. Unrelated listings were filtered out. Try a more specific query."
                        if not offers else None),
            "notice": "Prices and stock are third-party listings; verify them with the retailer before purchase."}
