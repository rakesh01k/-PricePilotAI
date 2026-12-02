import asyncio

from app.services import gemini_search
from app.services import openai_search


def test_openai_search_request_uses_cited_web_search(monkeypatch):
    monkeypatch.setenv("OPENAI_SEARCH_MODEL", "test-web-search-model")

    body = openai_search._request_body("Apple iPhone 16")

    assert body["model"] == "test-web-search-model"
    assert body["tools"] == [{"type": "web_search"}]
    assert "Apple iPhone 16" in body["input"]


def test_openai_search_extracts_cited_retailer_pages(monkeypatch):
    monkeypatch.setattr(openai_search, "is_public_http_url", lambda url: url.startswith("https://"))
    text = "Current iPhone 16 offers at the retailer."
    payload = {
        "output": [{
            "type": "message",
            "content": [{
                "type": "output_text",
                "text": text,
                "annotations": [{
                    "type": "url_citation",
                    "url": "https://shop.example/iphone-16",
                    "title": "iPhone 16 offer",
                    "start_index": 0,
                    "end_index": len(text),
                }],
            }],
        }],
    }

    results = openai_search._web_results(payload, 10)

    assert results == [{
        "title": "iPhone 16 offer",
        "site": "shop.example",
        "url": "https://shop.example/iphone-16",
        "snippet": text,
    }]


def test_gemini_search_request_uses_grounding_and_url_context(monkeypatch):
    monkeypatch.setenv("GEMINI_SEARCH_MODEL", "test-grounding-model")
    monkeypatch.setattr(gemini_search, "is_public_http_url", lambda url: True)

    body = gemini_search._request_body(
        "Nutrabay Pure Soy Protein Isolate",
        "https://nutrabay.com/product/nutrabay-pure-soy-protein-isolate/"
        "?pId=4186049&vId=1886437&utm_source=facebook&fbclid=tracking",
    )

    assert body["model"] == "test-grounding-model"
    assert body["tools"] == [{"type": "google_search"}, {"type": "url_context"}]
    assert "Nutrabay Pure Soy Protein Isolate" in body["input"]
    assert "pId=4186049" in body["input"]
    assert "vId=1886437" in body["input"]
    assert "utm_source" not in body["input"]
    assert "fbclid" not in body["input"]


def test_gemini_search_extracts_deduplicated_cited_pages(monkeypatch):
    monkeypatch.setattr(
        gemini_search,
        "is_public_http_url",
        lambda url: url.startswith("https://"),
    )
    text = "Product page with verified details."
    payload = {
        "steps": [{
            "type": "model_output",
            "content": [{
                "type": "text",
                "text": text,
                "annotations": [
                    {"type": "url_citation", "url": "https://shop.example/product",
                     "title": "Product listing", "start_index": 0, "end_index": len(text)},
                    {"type": "url_citation", "url": "https://shop.example/product/",
                     "title": "Duplicate listing", "start_index": 0, "end_index": len(text)},
                    {"type": "url_citation", "url": "javascript:alert(1)", "title": "Unsafe"},
                ],
            }],
        }],
    }

    results = gemini_search._web_results(payload, 10)

    assert len(results) == 1
    assert results[0] == {
        "title": "Product listing",
        "site": "Product listing",
        "url": "https://shop.example/product",
        "snippet": text,
    }


def test_gemini_search_posts_to_interactions_api_and_returns_citations(monkeypatch):
    calls = []
    cited_text = "Nutrabay product page"
    payload = {
        "steps": [{
            "type": "model_output",
            "content": [{
                "type": "text",
                "text": cited_text,
                "annotations": [{
                    "type": "url_citation",
                    "url": "https://nutrabay.com/product/item",
                    "title": "Nutrabay",
                    "start_index": 0,
                    "end_index": len(cited_text),
                }],
            }],
        }],
    }

    class FakeResponse:
        def raise_for_status(self):
            pass

        def json(self):
            return payload

    class FakeAsyncClient:
        def __init__(self, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, exc_type, exc_value, traceback):
            pass

        async def post(self, url, headers, json):
            calls.append((url, headers, json))
            return FakeResponse()

    monkeypatch.setenv("GOOGLE_API_KEY", "test-key")
    monkeypatch.setattr(gemini_search.httpx, "AsyncClient", FakeAsyncClient)
    monkeypatch.setattr(gemini_search, "is_public_http_url", lambda url: True)

    result = asyncio.run(gemini_search.search(
        "Nutrabay Pure Soy Protein Isolate",
        product_url="https://nutrabay.com/product/item",
    ))

    assert calls[0][0] == gemini_search.INTERACTIONS_URL
    assert calls[0][1]["x-goog-api-key"] == "test-key"
    assert calls[0][1]["Api-Revision"] == gemini_search.API_REVISION
    assert calls[0][2]["tools"] == [{"type": "google_search"}, {"type": "url_context"}]
    assert result["count"] == 1
    assert result["results"][0]["url"] == "https://nutrabay.com/product/item"
    assert result["offers"] == []
