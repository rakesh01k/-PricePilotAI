import asyncio

import pytest
from pydantic import ValidationError
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.api import pricescout
from app.database import Base
from app.schemas.pricescout import (
    CompareRequest,
    ComparisonDecision,
    ClarificationDecision,
    ProductDetail,
)
from app.services import retailer_search


def run_async(coroutine):
    try:
        loop = asyncio.get_event_loop()
    except RuntimeError:
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
    return loop.run_until_complete(coroutine)


def test_retailer_search_calls_only_selected_sources(monkeypatch):
    calls = []

    def fake_search(provider):
        async def run(search_query, search_limit, **kwargs):
            calls.append(provider)
            return {"provider": provider, "configured": True, "offers": [], "count": 0}
        return run

    for provider, module, name in (
        ("serper_shopping", retailer_search.shopping, "search"),
        ("serpapi_amazon", retailer_search.marketplaces, "search_amazon"),
        ("serpapi_flipkart", retailer_search.marketplaces, "search_flipkart"),
        ("ebay_browse", retailer_search.ebay, "search"),
        ("serpapi_google_web", retailer_search.marketplaces, "search_web"),
        ("gemini_web_search", retailer_search.gemini_search, "search"),
        ("openai_web_search", retailer_search.openai_search, "search"),
    ):
        monkeypatch.setattr(module, name, fake_search(provider))

    sources, offers, web_results = run_async(
        retailer_search.search_retailers("test product", 10, ["serpapi_amazon", "serpapi_google_web"])
    )

    assert calls == ["serpapi_amazon", "serpapi_google_web"]
    assert [source["provider"] for source in sources] == calls
    assert offers == []
    assert web_results == []


def test_gemini_search_receives_product_url_as_context(monkeypatch):
    calls = []

    async def fake_search(query, limit, product_url=None):
        calls.append((query, limit, product_url))
        return {
            "provider": "gemini_web_search",
            "configured": True,
            "offers": [],
            "results": [{"title": "Product page", "site": "Example", "url": "https://example.com/item",
                         "snippet": "Current product details"}],
            "count": 1,
        }

    monkeypatch.setattr(retailer_search.gemini_search, "search", fake_search)

    sources, offers, web_results = run_async(retailer_search.search_retailers(
        "Nutrabay Pure Soy Protein Isolate",
        100,
        ["gemini_web_search"],
        product_url="https://nutrabay.com/product/nutrabay-pure-soy-protein-isolate/",
    ))

    assert calls == [(
        "Nutrabay Pure Soy Protein Isolate",
        10,
        "https://nutrabay.com/product/nutrabay-pure-soy-protein-isolate/",
    )]
    assert sources[0]["provider"] == "gemini_web_search"
    assert offers == []
    assert web_results[0]["url"] == "https://example.com/item"


def test_retailer_source_selection_rejects_unknown_provider():
    with pytest.raises(ValueError, match="unsupported"):
        retailer_search.normalize_shopping_sources(["unknown_provider"])


def test_pricescout_comparison_normalizes_only_requested_source_results(monkeypatch):
    calls = []

    async def fake_search(query, limit, selected_sources):
        calls.append(selected_sources)
        return ([{"provider": "serpapi_amazon", "configured": True}], [{
            "retailer": "Amazon India",
            "name": "Example phone",
            "price": 12000,
            "currency": "INR",
            "url": "https://www.amazon.in/dp/example",
            "image": "https://images.example/phone.jpg",
        }], [{
            "title": "Phone specifications",
            "site": "Example review site",
            "url": "https://reviews.example/phone",
            "snippet": "The phone has a 6.1-inch display.",
        }])

    monkeypatch.setattr(pricescout, "search_retailers", fake_search)

    sources, offers, research = run_async(
        pricescout._search_comparison_offers("Example phone", ["serpapi_amazon"])
    )

    assert calls == [["serpapi_amazon"]]
    assert sources[0]["provider"] == "serpapi_amazon"
    assert offers == [{
        "source": "Amazon India",
        "title": "Example phone",
        "price": 12000,
        "currency": "INR",
        "price_text": "INR 12000",
        "link": "https://www.amazon.in/dp/example",
        "thumbnail": "https://images.example/phone.jpg",
    }]
    assert research == [{
        "source_id": 1,
        "title": "Phone specifications",
        "site": "Example review site",
        "snippet": "The phone has a 6.1-inch display.",
        "url": "https://reviews.example/phone",
    }]


def test_pricescout_comparison_owner_comes_from_authenticated_identity():
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    test_db = sessionmaker(bind=engine)()
    payload = CompareRequest.model_validate({
        "query": "Apple iPhone 15",
        "user_id": "untrusted-client-owner",
    })

    comparison = pricescout._new_comparison(test_db, payload, "verified-account")

    assert comparison.user_id == "verified-account"
    test_db.close()
    Base.metadata.drop_all(engine)
    engine.dispose()


def test_compare_request_rejects_unknown_shopping_source():
    with pytest.raises(ValidationError):
        CompareRequest(query="Example phone", shopping_sources=["unknown_provider"])


def test_compare_request_blocks_simulation_flags_by_default(monkeypatch):
    monkeypatch.delenv("ALLOW_LLM_SIMULATION", raising=False)
    with pytest.raises(ValidationError):
        CompareRequest(query="Example phone", simulate_malformed_json=True)
    monkeypatch.setenv("ALLOW_LLM_SIMULATION", "true")
    request = CompareRequest(query="Example phone", simulate_primary_failure=True)
    assert request.simulate_primary_failure is True


def test_compare_request_accepts_search_offers_and_global_research_evidence():
    request = CompareRequest(
        query="Example phone",
        shopping_sources=["serpapi_google_web"],
        search_offers=[],
        web_research=[{
            "title": "Phone specifications",
            "site": "Example review site",
            "url": "https://reviews.example/phone",
            "snippet": "The phone has a 6.1-inch display.",
        }],
    )

    assert request.shopping_sources == ["serpapi_google_web"]
    assert request.web_research[0].url.host == "reviews.example"


def test_model_research_prompt_omits_urls_and_only_returns_known_source_citations():
    research = [{
        "source_id": 1,
        "title": "Phone specifications",
        "site": "Example review site",
        "snippet": "The phone has a 6.1-inch display.",
        "url": "https://reviews.example/phone",
    }]

    prompt_rows = pricescout._research_prompt_rows(research)
    cited = pricescout._cite_product_details([
        ProductDetail(detail="6.1-inch display", source_id=1),
        ProductDetail(detail="Unsupported claim", source_id=99),
    ], research)

    assert prompt_rows == [{
        "source_id": 1,
        "site": "<untrusted_data>Example review site</untrusted_data>",
        "title": "<untrusted_data>Phone specifications</untrusted_data>",
        "snippet": "<untrusted_data>The phone has a 6.1-inch display.</untrusted_data>",
    }]
    assert "https://" not in str(prompt_rows)
    assert len(cited) == 1
    assert cited[0]["source_url"] == "https://reviews.example/phone"


def test_compare_uses_supplied_web_results_without_searching_again(monkeypatch):
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    test_db = sessionmaker(bind=engine)()
    captured = {}

    async def no_search(*args, **kwargs):
        raise AssertionError("supplied results should prevent another search")

    async def specific_enough(*args, **kwargs):
        return ClarificationDecision(specific_enough=True)

    async def fake_model(_model, _system, prompt, _schema, **kwargs):
        captured["prompt"] = prompt
        return type("Result", (), {
            "data": ComparisonDecision(
                recommended_offer_id=None,
                rationale="No priced offers were supplied.",
                confidence=0.5,
                product_details=[ProductDetail(detail="6.1-inch display", source_id=1)],
            ),
            "attempts": [],
            "model": "gemini-3.5-flash-lite",
            "provider": "gemini",
            "prompt_tokens": 0,
            "completion_tokens": 0,
            "estimated_cost_usd": 0.0,
        })()

    monkeypatch.setattr(pricescout, "_search_comparison_offers", no_search)
    monkeypatch.setattr(pricescout, "_specificity_check", specific_enough)
    monkeypatch.setattr(pricescout.llm_gateway, "choose_model", lambda *args: ("gemini-3.5-flash-lite", "test"))
    monkeypatch.setattr(pricescout.llm_gateway, "run_with_fallback", fake_model)
    monkeypatch.setattr(pricescout.llm_gateway, "model_is_configured", lambda _model: False)

    response = run_async(pricescout.compare(CompareRequest(
        query="Apple iPhone 15",
        shopping_sources=["serpapi_google_web"],
        search_offers=[],
        web_research=[{
            "title": "Phone specifications",
            "site": "Example review site",
            "url": "https://reviews.example/phone",
            "snippet": "The phone has a 6.1-inch display.",
        }],
    ), "test-user", test_db))

    assert response["status"] == "NO_RECOMMENDATION"
    assert response["product_details"][0]["source_url"] == "https://reviews.example/phone"
    assert "The phone has a 6.1-inch display." in captured["prompt"]
    assert "https://reviews.example/phone" not in captured["prompt"]

    test_db.close()
    Base.metadata.drop_all(engine)
    engine.dispose()
