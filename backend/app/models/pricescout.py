"""Persistent records for the PriceScout v1 comparison API."""
from sqlalchemy import Column, DateTime, Float, ForeignKey, Integer, String, Text, UniqueConstraint, func

from app.database import Base


class Comparison(Base):
    __tablename__ = "comparisons"

    id = Column(Integer, primary_key=True)
    request_id = Column(String(36), unique=True, nullable=False, index=True)
    user_id = Column(String(120), nullable=False, index=True, default="anonymous")
    query = Column(String(500), nullable=False)
    status = Column(String(40), nullable=False, default="COMPLETED")
    selection_mode = Column(String(16), nullable=False, default="auto")
    chosen_model = Column(String(120), nullable=True)
    routing_reason = Column(String(500), nullable=True)
    recommended_offer_id = Column(Integer, nullable=True)
    verification_status = Column(String(30), nullable=False, default="NOT_RUN")
    result_json = Column(Text, nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False, index=True)


class MerchantOffer(Base):
    __tablename__ = "merchant_offers"

    # Globally unique integer IDs keep /redirect/{offer_id} unambiguous across searches.
    offer_id = Column(Integer, primary_key=True, autoincrement=True)
    comparison_id = Column(Integer, ForeignKey("comparisons.id", ondelete="CASCADE"), nullable=False, index=True)
    source = Column(String(200), nullable=False)
    title = Column(String(500), nullable=False)
    price = Column(Float, nullable=False)
    currency = Column(String(3), nullable=False, default="INR")
    price_text = Column(String(100), nullable=True)
    link = Column(Text, nullable=False)  # Exact URL returned by Serper; do not normalize or rewrite.
    thumbnail = Column(Text, nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class SavedDeal(Base):
    __tablename__ = "saved_deals"
    __table_args__ = (UniqueConstraint("user_id", "product_title", "merchant", name="uq_saved_deal_user_product_merchant"),)

    id = Column(Integer, primary_key=True)
    user_id = Column(String(120), nullable=False, index=True)
    offer_id = Column(Integer, ForeignKey("merchant_offers.offer_id"), nullable=False)
    product_title = Column(String(500), nullable=False)
    merchant = Column(String(200), nullable=False)
    price = Column(Float, nullable=False)
    currency = Column(String(3), nullable=False, default="INR")
    max_budget = Column(Float, nullable=False)
    original_link = Column(Text, nullable=False)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class LlmAuditLog(Base):
    __tablename__ = "llm_audit_logs"

    id = Column(Integer, primary_key=True)
    comparison_id = Column(Integer, ForeignKey("comparisons.id", ondelete="SET NULL"), nullable=True, index=True)
    stage = Column(String(40), nullable=False)
    provider = Column(String(40), nullable=False)
    model = Column(String(120), nullable=False)
    status = Column(String(30), nullable=False)
    attempt = Column(Integer, nullable=False, default=1)
    prompt_tokens = Column(Integer, nullable=False, default=0)
    completion_tokens = Column(Integer, nullable=False, default=0)
    estimated_cost_usd = Column(Float, nullable=False, default=0)
    error = Column(String(500), nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False, index=True)


class BudgetLedger(Base):
    __tablename__ = "budget_ledger"

    id = Column(Integer, primary_key=True)
    comparison_id = Column(Integer, ForeignKey("comparisons.id", ondelete="SET NULL"), nullable=True, index=True)
    provider = Column(String(40), nullable=False)
    model = Column(String(120), nullable=False)
    prompt_tokens = Column(Integer, nullable=False, default=0)
    completion_tokens = Column(Integer, nullable=False, default=0)
    estimated_cost_usd = Column(Float, nullable=False, default=0)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False, index=True)
