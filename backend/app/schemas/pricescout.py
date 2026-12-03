import os
from typing import Literal, Optional

from pydantic import BaseModel, Field, HttpUrl, model_validator


ModelId = Literal[
    "gemini-4-hydrogen",
    "gemini-3.5-flash-lite",
    "openai/gpt-oss-120b",
    "qwen/qwen3-32b",
]

ShoppingSourceId = Literal[
    "serper_shopping",
    "serpapi_amazon",
    "serpapi_flipkart",
    "ebay_browse",
    "serpapi_google_web",
    "gemini_web_search",
    "openai_web_search",
]


class SearchOfferInput(BaseModel):
    name: str = Field(min_length=1, max_length=500)
    retailer: str = Field(min_length=1, max_length=200)
    price: float = Field(gt=0)
    currency: str = Field(default="INR", min_length=3, max_length=3)
    url: HttpUrl
    image: Optional[str] = Field(default=None, max_length=2048)


class WebResearchInput(BaseModel):
    title: str = Field(min_length=1, max_length=300)
    site: str = Field(min_length=1, max_length=160)
    url: HttpUrl
    snippet: str = Field(default="", max_length=700)


class CompareRequest(BaseModel):
    query: str = Field(min_length=2, max_length=500)
    user_id: str = Field(default="anonymous", min_length=1, max_length=120)
    selection_mode: Literal["auto", "manual"] = "auto"
    manual_model: Optional[ModelId] = None
    shopping_sources: list[ShoppingSourceId] = Field(
        default_factory=lambda: [
            "serper_shopping",
            "serpapi_amazon",
            "serpapi_flipkart",
            "ebay_browse",
            "serpapi_google_web",
            "gemini_web_search",
            "openai_web_search",
        ],
        max_length=7,
    )
    search_offers: Optional[list[SearchOfferInput]] = Field(default=None, max_length=100)
    web_research: Optional[list[WebResearchInput]] = Field(default=None, max_length=10)
    extra_context: Optional[str] = Field(default=None, max_length=200_000)
    question: Optional[str] = Field(default=None, max_length=1_000)
    simulate_malformed_json: bool = False
    simulate_primary_failure: bool = False

    @model_validator(mode="after")
    def require_manual_model(self):
        if self.selection_mode == "manual" and not self.manual_model:
            raise ValueError("manual_model is required when selection_mode='manual'")
        if (self.simulate_malformed_json or self.simulate_primary_failure) and os.getenv("ALLOW_LLM_SIMULATION", "false").casefold() not in {"1", "true", "yes", "on"}:
            raise ValueError("simulation flags are disabled; set ALLOW_LLM_SIMULATION=true for tests")
        return self


class OfferForModel(BaseModel):
    offer_id: int = Field(gt=0)
    source: str = Field(min_length=1, max_length=200)
    title: str = Field(min_length=1, max_length=500)
    price: float = Field(gt=0)
    currency: str = Field(default="INR", min_length=3, max_length=3)
    price_inr: Optional[float] = None


class ProductDetail(BaseModel):
    detail: str = Field(min_length=1, max_length=500)
    source_id: int = Field(gt=0)


class ComparisonDecision(BaseModel):
    recommended_offer_id: Optional[int]
    rationale: str = Field(min_length=1, max_length=2000)
    confidence: float = Field(ge=0, le=1)
    rejected_offer_ids: list[int] = Field(default_factory=list, max_length=100)
    product_details: list[ProductDetail] = Field(default_factory=list, max_length=8)


class ClarificationDecision(BaseModel):
    specific_enough: bool
    missing_fields: list[str] = Field(default_factory=list, max_length=10)
    clarification_question: str = Field(default="", max_length=500)


class ContextSummary(BaseModel):
    summary: str = Field(min_length=1, max_length=12_000)


class OfferRelevanceItem(BaseModel):
    offer_id: int = Field(gt=0)
    relevant: bool


class OfferRelevanceResponse(BaseModel):
    offers: list[OfferRelevanceItem] = Field(max_length=40)


class DealSaveRequest(BaseModel):
    user_id: str = Field(min_length=1, max_length=120)
    offer_id: int = Field(gt=0)
    max_budget: float = Field(gt=0, le=100_000_000)


class SavedDealResponse(BaseModel):
    id: int
    user_id: str
    offer_id: int
    product_title: str
    merchant: str
    price: float
    currency: str
    max_budget: float
    redirect_url: str


class OfferResponse(BaseModel):
    offer_id: int
    source: str
    title: str
    price: float
    currency: str
    price_text: Optional[str] = None
    thumbnail: Optional[str] = None
    link: str
    redirect_url: str
