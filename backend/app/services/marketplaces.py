"""Direct Amazon.in and Flipkart search adapters via the configured SerpApi account."""
import os
from urllib.parse import quote_plus, urlparse

import httpx

from app.services.shopping import matches_query, normalize_search_query
from app.services.url_safety import is_public_http_url

SERPAPI_URL = "https://serpapi.com/search.json"


def configured():
    return bool(os.getenv("SERPAPI_API_KEY"))


def _offer(row, retailer, source_type, query):
    title = row.get("title")
    link = row.get("link_clean") or row.get("link")
    try:
        price = row.get("extracted_price")
        if price is None:
            price = float("".join(c for c in str(row.get("price") or "").replace(",", "") if c.isdigit() or c == "."))
        price = float(price)
    except (TypeError, ValueError):
        return None
    if not title or not link or price <= 0 or not matches_query(query, str(title)):
        return None
    expected_domain = "amazon.in" if source_type == "live_amazon" else "flipkart.com"
    try:
        host = (urlparse(str(link)).hostname or "").casefold()
    except ValueError:
        host = ""
    if not (host == expected_domain or host.endswith("." + expected_domain)):
        # Keep marketplace offers on their own site even when a provider returns
        # a search-engine redirect instead of a retailer product URL.
        if source_type == "live_amazon":
            link = "https://www.amazon.in/s?k=" + quote_plus(str(title))
        else:
            link = "https://www.flipkart.com/search?q=" + quote_plus(str(title))
    if not is_public_http_url(str(link)):
        return None
    return {
        "name": str(title)[:300],
        "retailer": retailer,
        "price": price,
        "currency": "INR",
        "url": str(link)[:2048],
        "rating": row.get("rating"),
        "review_count": row.get("reviews") or row.get("ratings_count"),
        "image": row.get("thumbnail"),
        "source_type": source_type,
        "observed_at": None,
        "product_id": row.get("asin") or row.get("product_id"),
    }


async def _search(engine, query, limit):
    api_key = os.getenv("SERPAPI_API_KEY")
    if not api_key:
        return {"provider": f"serpapi_{engine}", "configured": False, "offers": [],
                "message": "SERPAPI_API_KEY is not configured."}
    params = {"engine": engine, "api_key": api_key}
    if engine == "amazon":
        params.update({"k": normalize_search_query(query)[:100], "amazon_domain": "amazon.in"})
        retailer, source_type = "Amazon India", "live_amazon"
    else:
        params["q"] = normalize_search_query(query)[:100]
        retailer, source_type = "Flipkart", "live_flipkart"
    async with httpx.AsyncClient(timeout=15.0, follow_redirects=False) as client:
        response = await client.get(SERPAPI_URL, params=params)
        response.raise_for_status()
        data = response.json()
    if data.get("error"):
        raise RuntimeError(str(data["error"])[:250])
    rows = data.get("organic_results", []) or []
    offers = []
    for row in rows:
        offer = _offer(row, retailer, source_type, query)
        if offer:
            offers.append(offer)
        if len(offers) >= max(1, min(limit, 40)):
            break
    return {"provider": f"serpapi_{engine}", "configured": True,
            "offers": offers, "count": len(offers)}


async def search_amazon(query, limit=20):
    return await _search("amazon", query, limit)


async def search_flipkart(query, limit=20):
    return await _search("flipkart", query, limit)


async def search_web(query, limit=10):
    """Return Google organic web pages separately from priced retailer offers."""
    api_key = os.getenv("SERPAPI_API_KEY")
    if not api_key:
        return {"provider": "serpapi_google_web", "configured": False, "offers": [], "results": [],
                "message": "SERPAPI_API_KEY is not configured."}
    params = {"engine": "google", "q": normalize_search_query(query)[:100], "api_key": api_key,
              "gl": os.getenv("SHOPPING_COUNTRY", "in"),
              "hl": os.getenv("SHOPPING_LANGUAGE", "en")}
    location = os.getenv("SHOPPING_LOCATION", "").strip()
    if location:
        params["location"] = location[:100]
    async with httpx.AsyncClient(timeout=15.0, follow_redirects=False) as client:
        response = await client.get(SERPAPI_URL, params=params)
        response.raise_for_status()
        data = response.json()
    if data.get("error"):
        raise RuntimeError(str(data["error"])[:250])
    results = []
    for row in data.get("organic_results", []) or []:
        link = row.get("link")
        title = row.get("title")
        if not isinstance(link, str) or not is_public_http_url(link) or not title:
            continue
        snippet = str(row.get("snippet") or "")[:700]
        if not matches_query(query, f"{title} {snippet}"):
            continue
        results.append({"title": str(title)[:300], "url": link[:2048],
                        "site": str(row.get("source") or row.get("displayed_link") or "Website")[:160],
                        "snippet": snippet,
                        "image": row.get("thumbnail")})
        if len(results) >= max(1, min(limit, 20)):
            break
    return {"provider": "serpapi_google_web", "configured": True,
            "offers": [], "results": results, "count": len(results)}
