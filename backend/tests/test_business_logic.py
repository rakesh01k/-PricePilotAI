from types import SimpleNamespace

from app.services.matching import match_confidence, score_offers, summarize_reviews
from app.services.currency import to_inr
from app.services.llm import _extract_json, _request_spec, _parse_response, select_provider
from app.services.prompts import PROMPT_VERSION


def product(**kwargs):
    defaults = {"name": "Acme Phone 128 GB", "brand": "Acme", "category": "phone", "model_number": "A-128",
                "price": 100, "availability": "in stock", "delivery_days": 2, "warranty": "1 year", "id": 1}
    defaults.update(kwargs)
    return SimpleNamespace(**defaults)


def test_model_number_mismatch_blocks_match():
    assert match_confidence(product(), product(model_number="A-256")) == 0


def test_scoring_is_deterministic_and_respects_budget():
    offers = [product(id=1, price=120), product(id=2, price=80)]
    first = score_offers(offers, 100)
    assert first == score_offers(offers, 100)
    assert first[0]["product_id"] == 2 and first[0]["within_budget"]


def test_currency_conversion_uses_configured_rates(monkeypatch):
    monkeypatch.setenv("FX_RATE_USD_TO_INR", "80")
    assert to_inr(10, "USD") == 800.0
    assert to_inr(10, "INR") == 10.0
    monkeypatch.delenv("FX_RATE_USD_TO_INR", raising=False)
    assert to_inr(10, "USD") is None


def test_score_offers_does_not_rank_unknown_currency_above_inr_budget():
    offers = [product(id=1, price=100, currency="INR"), product(id=2, price=1, currency="USD")]
    ranked = score_offers(offers, budget=150)
    assert ranked[0]["product_id"] == 1
    assert ranked[1]["within_budget"] is False
    assert ranked[1]["price_inr"] is None


def test_review_summary_labels_its_simple_method():
    summary = summarize_reviews("Great battery. Poor camera.")
    assert summary["method"] == "deterministic_keyword_baseline"
    assert summary["positive_count"] == 1 and summary["negative_count"] == 1


def test_structured_llm_output_is_validated():
    parsed = _extract_json('{"recommendation":"A","rationale":"Evidence","risks":[],"confidence":0.8}')
    assert parsed["confidence"] == 0.8


def test_gemini_uses_native_generate_content_api():
    endpoint, headers, body = _request_spec("google", "gemini-test", "secret", "facts")
    assert endpoint.endswith("/gemini-test:generateContent")
    assert headers["x-goog-api-key"] == "secret"
    assert body["generationConfig"]["responseMimeType"] == "application/json"


def test_gemini_response_and_usage_are_parsed():
    content, usage = _parse_response("google", {
        "candidates": [{"content": {"parts": [{"text": '{"recommendation":"A","rationale":"Facts","risks":[],"confidence":0.7}'}]}}],
        "usageMetadata": {"promptTokenCount": 12, "candidatesTokenCount": 8},
    })
    assert _extract_json(content)["recommendation"] == "A"
    assert usage["input_tokens"] == 12 and usage["output_tokens"] == 8


def test_ollama_request_and_response_are_supported(monkeypatch):
    monkeypatch.setenv("OLLAMA_ENABLED", "true")
    monkeypatch.setenv("OLLAMA_BASE_URL", "http://127.0.0.1:11434")
    endpoint, headers, body = _request_spec("ollama", "llama3.2:3b", "", "facts")
    assert endpoint == "http://127.0.0.1:11434/api/chat"
    assert headers == {}
    assert body["format"] == "json"
    assert body["options"]["temperature"] == 0.1
    content, usage = _parse_response("ollama", {
        "message": {"content": '{"recommendation":"A","rationale":"Facts","risks":[],"confidence":0.6}'},
        "prompt_eval_count": 15,
        "eval_count": 9,
    })
    assert _extract_json(content)["recommendation"] == "A"
    assert usage["input_tokens"] == 15 and usage["output_tokens"] == 9


def test_prompt_registry_and_top_p_are_applied(monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "test-key")
    _, _, openai_body = _request_spec("openai", "gpt-test", "test-key", "facts")
    assert openai_body["temperature"] == 0.1
    assert openai_body["top_p"] == 0.9
    assert "Prompt version:" in openai_body["messages"][0]["content"]
    assert PROMPT_VERSION


def test_auto_model_selection_has_documented_rules(monkeypatch):
    monkeypatch.delenv("OLLAMA_ENABLED", raising=False)
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.delenv("GOOGLE_API_KEY", raising=False)
    provider, reason = select_provider("auto", estimated_input_tokens=100, product_count=2)
    assert provider == "openai"
    assert "No provider is configured" in reason
