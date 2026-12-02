from sqlalchemy import Column, DateTime, Float, ForeignKey, Integer, String, Text, func
from sqlalchemy.orm import relationship

from app.database import Base


class Product(Base):
    __tablename__ = "products"

    id = Column(Integer, primary_key=True, index=True)
    name = Column(String, nullable=False, index=True)
    retailer = Column(String, nullable=False, index=True)
    price = Column(Float, nullable=False)
    url = Column(String, nullable=True)
    category = Column(String, nullable=True, index=True)
    brand = Column(String, nullable=True)
    model_number = Column(String, nullable=True)
    currency = Column(String(3), nullable=False, default="INR")
    availability = Column(String, nullable=True)
    delivery_days = Column(Integer, nullable=True)
    warranty = Column(String, nullable=True)
    specifications = Column(Text, nullable=True)
    review_text = Column(Text, nullable=True)
    source_type = Column(String, nullable=False, default="manual")
    owner_id = Column(String(120), nullable=False)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    snapshots = relationship("PriceSnapshot", back_populates="product", cascade="all, delete-orphan")


class PriceSnapshot(Base):
    __tablename__ = "price_snapshots"

    id = Column(Integer, primary_key=True)
    product_id = Column(Integer, ForeignKey("products.id", ondelete="CASCADE"), nullable=False, index=True)
    price = Column(Float, nullable=False)
    currency = Column(String(3), nullable=False, default="INR")
    observed_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False, index=True)
    source = Column(String, nullable=False, default="manual")
    product = relationship("Product", back_populates="snapshots")


class AuditEvent(Base):
    __tablename__ = "audit_events"

    id = Column(Integer, primary_key=True)
    event_type = Column(String, nullable=False, index=True)
    provider = Column(String, nullable=True)
    model = Column(String, nullable=True)
    status = Column(String, nullable=False)
    input_tokens = Column(Integer, nullable=False, default=0)
    output_tokens = Column(Integer, nullable=False, default=0)
    estimated_cost_usd = Column(Float, nullable=False, default=0)
    details = Column(Text, nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False, index=True)


class AIResponseCache(Base):
    __tablename__ = "ai_response_cache"

    id = Column(Integer, primary_key=True)
    cache_key = Column(String(64), unique=True, nullable=False, index=True)
    response_json = Column(Text, nullable=False)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    expires_at = Column(DateTime(timezone=True), nullable=False)
