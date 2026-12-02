"""Serper.dev Google Shopping connector; merchant links are stored verbatim."""
import os
import re

import httpx

from app.services.url_safety import is_public_http_url


SERPER_SHOPPING_URL = "https://google.serper.dev/shopping"


class ShoppingProviderError(RuntimeError):
    pass


def _price_number(value):
    if isinstance(value, (int, float)):
        return float(value)
    if not isinstance(value, str):
        return None
    match = re.search(r"\d[\d,]*(?:\.\d+)?", value)
    if not match:
        return None
    try:
        return float(match.group(0).replace(",", ""))
    except ValueError:
        return None


def _safe_http_link(value):
    return is_public_http_url(value)


async def search_shopping(query: str, limit: int = 20):
    api_key = os.getenv("SERPER_API_KEY")
    if not api_key:
        raise ShoppingProviderError("SERPER_API_KEY is not configured")
    body = {"q": query[:500], "gl": "in", "hl": "en", "num": max(1, min(limit, 20))}
    try:
        async with httpx.AsyncClient(timeout=20.0, follow_redirects=False) as client:
            response = await client.post(
                SERPER_SHOPPING_URL,
                headers={"X-API-KEY": api_key, "Content-Type": "application/json"},
                json=body,
            )
            response.raise_for_status()
            payload = response.json()
    except httpx.HTTPStatusError as exc:
        status = exc.response.status_code
        raise ShoppingProviderError(f"Serper shopping API returned HTTP {status}") from exc
    except (httpx.HTTPError, ValueError) as exc:
        raise ShoppingProviderError("Serper shopping API request failed") from exc

    offers = []
    for item in payload.get("shopping") or []:
        title = item.get("title")
        source = item.get("source")
        link = item.get("link")
        price_text = item.get("price")
        price = _price_number(item.get("extractedPrice")) or _price_number(price_text)
        if not title or not source or not price or price <= 0 or not _safe_http_link(link):
            continue
        # `link` is copied byte-for-byte from the Serper response. Do not use an
        # LLM, URL normalizer, redirect unwrapping, or a generated substitute.
        offers.append({
            "source": str(source)[:200],
            "title": str(title)[:500],
            "price": price,
            "price_text": str(price_text)[:100] if price_text is not None else None,
            "currency": "INR",
            "link": link,
            "thumbnail": (item.get("imageUrl") or item.get("thumbnail"))
            if isinstance(item.get("imageUrl") or item.get("thumbnail"), str) else None,
        })
    return offers
