import asyncio

import httpx

from app.services import ebay, gemini_search, marketplaces, openai_search, shopping


SUPPORTED_SHOPPING_SOURCES = (
    "serper_shopping",
    "serpapi_amazon",
    "serpapi_flipkart",
    "ebay_browse",
    "serpapi_google_web",
    "gemini_web_search",
    "openai_web_search",
)


def normalize_shopping_sources(sources=None):
    if sources is None:
        return list(SUPPORTED_SHOPPING_SOURCES)
    if not isinstance(sources, (list, tuple)):
        raise ValueError("sources must be a list of supported shopping API identifiers")
    if any(not isinstance(source, str) or source not in SUPPORTED_SHOPPING_SOURCES for source in sources):
        raise ValueError("sources contains an unsupported shopping API identifier")
    return list(dict.fromkeys(sources))


async def search_retailers(query: str, limit: int, selected_sources=None, product_url=None):
    selected = normalize_shopping_sources(selected_sources)
    providers = {
        "serper_shopping": shopping.search,
        "serpapi_amazon": marketplaces.search_amazon,
        "serpapi_flipkart": marketplaces.search_flipkart,
        "ebay_browse": ebay.search,
        "serpapi_google_web": lambda query, limit: marketplaces.search_web(query, min(limit, 10)),
        "gemini_web_search": lambda query, limit: gemini_search.search(
            query, min(limit, 10), product_url=product_url,
        ),
        "openai_web_search": lambda query, limit: openai_search.search(query, min(limit, 10)),
    }
    configured_by_name = {
        "serper_shopping": shopping.configured(),
        "serpapi_amazon": marketplaces.configured(),
        "serpapi_flipkart": marketplaces.configured(),
        "ebay_browse": ebay.configured(),
        "serpapi_google_web": marketplaces.configured(),
        "gemini_web_search": gemini_search.configured(),
        "openai_web_search": openai_search.configured(),
    }
    results = await asyncio.gather(
        *(providers[source](query, limit) for source in selected),
        return_exceptions=True,
    )
    sources, offers, web_results, offer_positions, seen_web = [], [], [], {}, set()
    for result, provider in zip(results, selected):
        if isinstance(result, Exception):
            if isinstance(result, httpx.HTTPStatusError):
                status = result.response.status_code
                if status == 429:
                    error = f"HTTP 429 from {provider}; rate limit or quota exceeded."
                elif status in {401, 403}:
                    error = f"HTTP {status} from {provider}; check API credentials and access."
                else:
                    error = f"HTTP {status} from {provider}."
            elif isinstance(result, httpx.TimeoutException):
                error = f"{provider} search timed out."
            elif isinstance(result, httpx.TransportError):
                error = f"{provider} network request failed."
            else:
                error = "Source search failed. Check credentials, access, and quota."
            sources.append({"provider": provider, "configured": configured_by_name[provider],
                            "error": error})
            continue
        sources.append({"provider": result["provider"], "configured": result["configured"],
                        "count": result.get("count", 0), "message": result.get("message"),
                        "rejected_irrelevant_count": result.get("rejected_irrelevant_count"),
                        "error": result.get("error"), "suggested_query": result.get("suggested_query")})
        for offer in result.get("offers", []):
            url = offer.get("url")
            key = (url.rstrip("/").casefold() if url else
                   "unlinked:" + "|".join((offer.get("source_type", ""),
                                            offer.get("retailer", "").casefold(),
                                            offer.get("name", "").casefold(),
                                            str(offer.get("price", "")))))
            if key not in offer_positions:
                offer_positions[key] = len(offers)
                offers.append(offer)
            else:
                index = offer_positions[key]
                current = offers[index]
                priority = {"live_amazon": 3, "live_flipkart": 3, "live_ebay": 3,
                            "live_serper_shopping": 1}
                if priority.get(offer.get("source_type"), 0) > priority.get(current.get("source_type"), 0):
                    offers[index] = offer
        for item in result.get("results", []):
            url = item.get("url")
            if url and url.rstrip("/").casefold() not in offer_positions and url not in seen_web:
                seen_web.add(url)
                web_results.append(item)
    return sources, offers, web_results
