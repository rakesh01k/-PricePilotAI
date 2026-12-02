"""eBay Browse API search with application-token caching."""
import asyncio
import os
import time

import httpx
from app.services.shopping import matches_query, normalize_search_query
from app.services.url_safety import is_public_http_url

TOKEN_URL = "https://api.ebay.com/identity/v1/oauth2/token"
SEARCH_URL = "https://api.ebay.com/buy/browse/v1/item_summary/search"
_token = None
_token_expires = 0
_token_lock = asyncio.Lock()


def configured():
    return bool(os.getenv("EBAY_CLIENT_ID") and os.getenv("EBAY_CLIENT_SECRET"))


async def _application_token(client):
    global _token, _token_expires
    async with _token_lock:
        if _token and time.time() < _token_expires - 60:
            return _token
        client_id = os.getenv("EBAY_CLIENT_ID")
        client_secret = os.getenv("EBAY_CLIENT_SECRET")
        if not client_id or not client_secret:
            raise RuntimeError("eBay developer credentials are not configured")
        response = await client.post(
            TOKEN_URL,
            auth=(client_id, client_secret),
            headers={"Content-Type": "application/x-www-form-urlencoded"},
            data={"grant_type": "client_credentials", "scope": "https://api.ebay.com/oauth/api_scope"},
        )
        response.raise_for_status()
        payload = response.json()
        _token = payload["access_token"]
        _token_expires = time.time() + int(payload.get("expires_in", 7200))
        return _token


def _normalize(row, observed_at):
    price = row.get("price") or {}
    try:
        amount = float(price.get("value"))
    except (TypeError, ValueError):
        return None
    title, link = row.get("title"), row.get("itemWebUrl")
    seller = row.get("seller") or {}
    retailer = seller.get("username") or seller.get("sellerAccountType") or "eBay seller"
    if not title or not link or amount <= 0 or not is_public_http_url(str(link)):
        return None
    return {"name": str(title)[:300], "retailer": ("eBay · " + str(retailer))[:120],
            "price": amount, "currency": price.get("currency", "USD"),
            "url": str(link)[:2048], "rating": None, "review_count": None,
            "image": (row.get("image") or {}).get("imageUrl"),
            "source_type": "live_ebay", "observed_at": observed_at}


async def search(query, limit=20):
    if not configured():
        return {"provider": "ebay_browse", "configured": False, "offers": [],
                "message": "eBay search needs EBAY_CLIENT_ID and EBAY_CLIENT_SECRET in backend/.env."}
    marketplace = os.getenv("EBAY_MARKETPLACE_ID", "EBAY_US")
    async with httpx.AsyncClient(timeout=25.0, follow_redirects=False) as client:
        token = await _application_token(client)
        response = await client.get(
            SEARCH_URL,
            params={"q": normalize_search_query(query)[:100], "limit": max(1, min(limit, 50))},
            headers={"Authorization": "Bearer " + token,
                     "X-EBAY-C-MARKETPLACE-ID": marketplace,
                     "Accept": "application/json"},
        )
        response.raise_for_status()
        data = response.json()
    offers = []
    for row in data.get("itemSummaries", []):
        if not matches_query(query, str(row.get("title") or "")):
            continue
        offer = _normalize(row, None)
        if offer:
            offers.append(offer)
        if len(offers) >= max(1, min(limit, 50)):
            break
    return {"provider": "ebay_browse", "configured": True, "offers": offers,
            "count": len(offers), "marketplace": marketplace}
