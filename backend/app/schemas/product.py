from datetime import datetime
from typing import Optional

from pydantic import BaseModel, ConfigDict, Field, HttpUrl, field_validator


class ProductCreate(BaseModel):
    name: str = Field(min_length=2, max_length=300)
    retailer: str = Field(min_length=2, max_length=120)
    price: float = Field(gt=0, le=100_000_000)
    url: Optional[str] = Field(default=None, max_length=2048)
    category: Optional[str] = Field(default=None, max_length=100)
    brand: Optional[str] = Field(default=None, max_length=100)
    model_number: Optional[str] = Field(default=None, max_length=120)
    currency: str = Field(default="INR", min_length=3, max_length=3)
    availability: Optional[str] = Field(default=None, max_length=100)
    delivery_days: Optional[int] = Field(default=None, ge=0, le=365)
    warranty: Optional[str] = Field(default=None, max_length=200)
    specifications: Optional[str] = Field(default=None, max_length=10000)
    review_text: Optional[str] = Field(default=None, max_length=20000)

    @field_validator("url")
    @classmethod
    def validate_url(cls, value):
        if value:
            parsed = HttpUrl(value)
            if parsed.scheme not in {"http", "https"}:
                raise ValueError("Only HTTP(S) product URLs are allowed")
        return value

    @field_validator("currency")
    @classmethod
    def uppercase_currency(cls, value):
        return value.upper()


class ProductOut(ProductCreate):
    model_config = ConfigDict(from_attributes=True)
    id: int
    source_type: str = "manual"
    created_at: Optional[datetime] = None
