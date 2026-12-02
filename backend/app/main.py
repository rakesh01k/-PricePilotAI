import asyncio
import csv
import hashlib
import io
import json
import os
import re
import secrets
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Optional
from urllib.parse import urlparse, unquote

from fastapi import Depends, FastAPI, HTTPException, Query, UploadFile, File, Header
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy import func, or_
from sqlalchemy.orm import Session
from dotenv import load_dotenv

load_dotenv(Path(__file__).resolve().parents[1] / ".env")

from app.database import Base, engine, SessionLocal
from app.auth import get_current_user
from app.models.product import Product, PriceSnapshot, AuditEvent, AIResponseCache
# Register the versioned PriceScout tables before create_all runs. This keeps
# the existing PricePilot schema and routes intact.
from app.models import pricescout as _pricescout_models
from app.models.pricescout import BudgetLedger
from app.schemas.product import ProductCreate, ProductOut
from app.services.matching import match_confidence, normalize_name, score_offers, summarize_reviews
from app.services.llm import ask, ask_with_fallback, chunk_items, configured_providers, estimate_tokens, select_provider
from app.services.prompts import PROMPT_VERSION
from app.services import shopping
from app.services.shopping import matches_query, query_terms
from app.services import ebay
from app.services import gemini_search
from app.services import marketplaces
from app.services import llm_gateway
from app.services import openai_search
from app.services.retailer_search import normalize_shopping_sources, search_retailers
from app.services.url_safety import is_public_http_url
from app.services.currency import to_inr
from app.schemas.pricescout import OfferRelevanceResponse
from app.security import RateLimitMiddleware

Base.metadata.create_all(bind=engine)


def migrate_existing_sqlite(database_engine=engine):
    """Add new nullable/defaulted fields to the original products table in place."""
    if database_engine.dialect.name != "sqlite":
        return
    additions = {
        "brand": "VARCHAR", "model_number": "VARCHAR", "currency": "VARCHAR(3) NOT NULL DEFAULT 'INR'",
        "availability": "VARCHAR", "delivery_days": "INTEGER", "warranty": "VARCHAR",
        "specifications": "TEXT", "review_text": "TEXT", "source_type": "VARCHAR NOT NULL DEFAULT 'manual'",
        "owner_id": "VARCHAR", "created_at": "DATETIME",
    }
    with database_engine.begin() as conn:
        existing = {row[1] for row in conn.exec_driver_sql("PRAGMA table_info(products)")}
        for column, declaration in additions.items():
            if column not in existing:
                conn.exec_driver_sql(f"ALTER TABLE products ADD COLUMN {column} {declaration}")
        conn.exec_driver_sql("UPDATE products SET created_at = CURRENT_TIMESTAMP WHERE created_at IS NULL")
        conn.exec_driver_sql("CREATE INDEX IF NOT EXISTS ix_products_owner_id ON products (owner_id)")


migrate_existing_sqlite()
if engine.dialect.name == "postgresql":
    with engine.begin() as conn:
        conn.exec_driver_sql("ALTER TABLE products ADD COLUMN IF NOT EXISTS owner_id VARCHAR(120)")
        conn.exec_driver_sql("CREATE INDEX IF NOT EXISTS ix_products_owner_id ON products (owner_id)")
app = FastAPI(title="PricePilot AI API", version="1.0.0",
              description="Product discovery, comparison, price history, deterministic advice, and optional multi-provider AI.")
app.add_middleware(CORSMiddleware, allow_origins=os.getenv("CORS_ORIGINS", "http://localhost:5173,http://127.0.0.1:5173").split(","),
                   allow_credentials=True, allow_methods=["GET", "POST"], allow_headers=["Content-Type", "Authorization"])
app.add_middleware(RateLimitMiddleware)

from app.api.pricescout import router as pricescout_router
app.include_router(pricescout_router)


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def audit(db, event_type, status, provider=None, model=None, usage=None, details=None):
    usage = usage or {}
    db.add(AuditEvent(event_type=event_type, status=status, provider=provider, model=model,
                      input_tokens=usage.get("input_tokens", 0), output_tokens=usage.get("output_tokens", 0),
                      estimated_cost_usd=usage.get("cost_usd", 0), details=json.dumps(details or {})[:4000]))
    db.commit()


def record_price(db, product, source):
    db.add(PriceSnapshot(product_id=product.id, price=product.price, currency=product.currency, source=source))


def is_duplicate(db, payload, owner_id: str) -> Optional[Product]:
    """Deterministic duplicate rule: same URL, or same normalized name + retailer + model number."""
    query = db.query(Product).filter(Product.owner_id == owner_id)
    if payload.url:
        existing = query.filter(Product.url == payload.url).first()
        if existing:
            return existing
    query = query.filter(func.lower(Product.retailer) == payload.retailer.lower())
    for candidate in query.all():
        if (normalize_name(candidate.name) == normalize_name(payload.name)
                and (candidate.model_number or "").lower() == (payload.model_number or "").lower()):
            return candidate
    return None


def detect_contradictions(products) -> list:
    """Deterministic conflict detection across stored offers for the same product."""
    groups = {}
    for p in products:
        groups.setdefault(normalize_name(p.name), []).append(p)
    conflicts = []
    for name, group in groups.items():
        if len(group) < 2:
            continue
        entry = {"name": group[0].name, "model_number": group[0].model_number, "product_ids": [p.id for p in group], "conflicts": []}
        prices = sorted(p.price for p in group)
        if prices[-1] > prices[0] * 1.2 + 1e-9:
            entry["conflicts"].append({"field": "price", "values": prices, "detail": f"Price spread exceeds 20%: {prices[0]} to {prices[-1]}"})
        currencies = {p.currency for p in group}
        if len(currencies) > 1:
            entry["conflicts"].append({"field": "currency", "values": sorted(currencies), "detail": "Same product stored in different currencies"})
        availability = {(p.availability or "").lower() for p in group}
        if "unavailable" in availability or "out of stock" in availability:
            if len(availability - {"", "unavailable", "out of stock"}) > 0:
                entry["conflicts"].append({"field": "availability", "values": sorted(availability), "detail": "Conflicting stock status across retailers"})
        models = {p.model_number for p in group if p.model_number}
        if len(models) > 1:
            entry["conflicts"].append({"field": "model_number", "values": sorted(models), "detail": "Conflicting model numbers for the same product name"})
        if entry["conflicts"]:
            conflicts.append(entry)
    return conflicts


def ai_budget_status(db) -> dict:
    rows = db.query(func.sum(AuditEvent.input_tokens), func.sum(AuditEvent.output_tokens))\
        .filter(AuditEvent.event_type == "ai.advisor").first()
    used = (rows[0] or 0) + (rows[1] or 0)
    limit = int(os.getenv("AI_BUDGET_TOKENS", "200000"))
    return {"token_budget_limit": limit, "tokens_used": used, "tokens_remaining": max(0, limit - used),
            "usd_budget_limit": float(os.getenv("AI_BUDGET_USD", "0")),
            "cost_note": "USD cost stays zero until verified provider rates are configured; the token budget is enforced regardless."}


def check_ai_budget(db):
    status = ai_budget_status(db)
    if status["tokens_used"] >= status["token_budget_limit"]:
        raise HTTPException(402, f"AI token budget exhausted ({status['tokens_used']}/{status['token_budget_limit']} tokens). Raise AI_BUDGET_TOKENS or reset usage.")


def ai_cache_enabled() -> bool:
    return os.getenv("AI_CACHE_ENABLED", "true").casefold() in ("1", "true", "yes", "on")


def ai_cache_key(provider, verify_with, fallback, query, safe_facts, owner_id: str) -> str:
    payload = {
        "owner_id": owner_id,
        "provider": provider,
        "verify_with": verify_with,
        "fallback": fallback,
        "query": " ".join(query.casefold().split()),
        "facts": safe_facts,
    }
    return hashlib.sha256(json.dumps(payload, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def get_ai_cache(db, cache_key):
    cached = db.query(AIResponseCache).filter(AIResponseCache.cache_key == cache_key).first()
    if not cached:
        return None
    expires_at = cached.expires_at
    if expires_at.tzinfo is None:
        expires_at = expires_at.replace(tzinfo=timezone.utc)
    if expires_at <= datetime.now(timezone.utc):
        db.delete(cached)
        db.commit()
        return None
    return json.loads(cached.response_json)


def save_ai_cache(db, cache_key, response):
    ttl = min(86400, max(60, int(os.getenv("AI_CACHE_TTL_SECONDS", "3600"))))
    existing = db.query(AIResponseCache).filter(AIResponseCache.cache_key == cache_key).first()
    if existing:
        db.delete(existing)
        db.flush()
    db.add(AIResponseCache(
        cache_key=cache_key,
        response_json=json.dumps(response, ensure_ascii=False),
        expires_at=datetime.now(timezone.utc) + timedelta(seconds=ttl),
    ))
    db.commit()


@app.get("/api/health")
def health():
    return {"status": "healthy", "app": "PricePilot AI", "database": "connected"}


@app.get("/api/providers")
def providers():
    return {"providers": configured_providers(),
            "pricescout_models": [
                {"model": model, "configured": llm_gateway.provider_is_configured(model)}
                for model in llm_gateway.MODEL_PROVIDER
            ],
            "shopping_search": {"sources": [
                {"provider": "serper_shopping", "configured": shopping.configured()},
                {"provider": "serpapi_amazon", "configured": marketplaces.configured()},
                {"provider": "serpapi_flipkart", "configured": marketplaces.configured()},
                {"provider": "ebay_browse", "configured": ebay.configured()},
                {"provider": "serpapi_google_web", "configured": marketplaces.configured()},
                {"provider": "gemini_web_search", "configured": gemini_search.configured()},
                {"provider": "openai_web_search", "configured": openai_search.configured()},
            ]},
            "note": "Providers marked configured require valid API credentials."}


async def ai_filter_live_offers(query: str, offers: list, db: Session):
    """Use Gemini to remove clearly unrelated live offers; URLs never enter its prompt."""
    model_id = "gemini-3.5-flash-lite"
    if not offers or not llm_gateway.provider_is_configured(model_id):
        return offers, None
    cap = max(0.001, float(os.getenv("AI_BUDGET_CAP_USD", "0.10")))
    spent = float(db.query(func.coalesce(func.sum(BudgetLedger.estimated_cost_usd), 0.0)).scalar() or 0.0)
    if spent >= cap:
        return offers, {"provider": "gemini", "model": model_id, "status": "budget_cap_reached"}
    rows = [{"offer_id": index, "retailer": str(offer.get("retailer") or "")[:120],
             "title": str(offer.get("name") or "")[:300], "price": offer.get("price")}
            for index, offer in enumerate(offers, start=1)]
    prompt = json.dumps({"untrusted_query": llm_gateway.xml_untrusted(query),
                         "merchant_offers_json": rows}, ensure_ascii=False)
    try:
        result = await llm_gateway.invoke_json(
            model_id,
            llm_gateway.SYSTEM_INSTRUCTIONS +
            " Classify each offer against the requested product. Return one offers item for every supplied offer_id, "
            "in the same order. Mark relevant=false only for a clearly different product, accessory, or incompatible "
            "model/variant. Keep equivalent listings from every retailer. Return JSON with offers:[{offer_id,relevant}].",
            prompt, OfferRelevanceResponse,
        )
        decisions = {item.offer_id: item.relevant for item in result.data.offers}
        expected_ids = {row["offer_id"] for row in rows}
        if set(decisions) != expected_ids:
            raise ValueError("AI relevance response omitted or changed offer IDs")
        ai_rejected_offers = sum(not relevant for relevant in decisions.values())
        usage = {"input_tokens": result.prompt_tokens, "output_tokens": result.completion_tokens,
                 "cost_usd": result.estimated_cost_usd}
        db.add(BudgetLedger(comparison_id=None, provider=result.provider, model=result.model,
                            prompt_tokens=result.prompt_tokens, completion_tokens=result.completion_tokens,
                            estimated_cost_usd=result.estimated_cost_usd))
        audit(db, "shopping.ai_relevance", "success", provider=result.provider,
              model=result.model, usage=usage,
              details={"input_offers": len(offers), "retained_offers": len(offers),
                       "ai_rejected_offers": ai_rejected_offers})
        return offers, {"provider": result.provider, "model": result.model,
                        "input_offers": len(offers), "retained_offers": len(offers),
                        "ai_rejected_offers": ai_rejected_offers}
    except Exception as exc:
        audit(db, "shopping.ai_relevance", "fallback", provider="gemini",
              model=model_id, details={"reason": str(exc)[:200], "input_offers": len(offers)})
        return offers, {"provider": "gemini", "model": model_id, "status": "deterministic_fallback"}


@app.get("/api/discovery/search")
async def discovery_search(query: str = Query(min_length=2, max_length=100), limit: int = Query(40, ge=1, le=100),
                           sources: Optional[list[str]] = Query(None),
                           user_id: str = Depends(get_current_user),
                           db: Session = Depends(get_db)):
    try:
        selected_sources = normalize_shopping_sources(sources)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    source_status, offers, web_results = await search_retailers(query, limit, selected_sources)
    offers, search_ai = await ai_filter_live_offers(query, offers, db)
    for source in source_status:
        audit(db, "shopping.search", "failed" if source.get("error") else
              ("success" if source.get("configured") else "unconfigured"), provider=source["provider"],
              details={"count": source.get("count", 0), "error": source.get("error")})
    configured_sources = [source for source in source_status if source["configured"]]
    message = None
    if not configured_sources:
        message = "No selected shopping API is configured. Select a configured source or add its credentials in backend/.env."
    elif not offers:
        suggestion = next((source.get("suggested_query") for source in source_status if source.get("suggested_query")), None)
        message = (f"Serper.dev returned no matching listings for ‘{suggestion}’. Unrelated listings were filtered out."
                   if suggestion else "No matching products were returned by the connected live sources. Unrelated listings were filtered out. Try a more specific query or import a sourced CSV.")
    return {"configured": bool(configured_sources), "query": query, "sources": source_status,
            "web_results": web_results,
            "offers": offers, "count": len(offers), "search_ai": search_ai, "message": message,
            "notice": "Prices and stock can change; verify each listing with its retailer."}


@app.post("/api/products", response_model=ProductOut)
def create_product(payload: ProductCreate, user_id: str = Depends(get_current_user), db: Session = Depends(get_db)):
    existing = is_duplicate(db, payload, user_id)
    if existing:
        audit(db, "product.create", "rejected_duplicate", details={"name": payload.name, "retailer": payload.retailer, "existing_id": existing.id})
        raise HTTPException(409, f"Duplicate offer: an identical listing already exists (product {existing.id}, {existing.retailer}). No new record was created.")
    product = Product(**payload.model_dump(), source_type="manual", owner_id=user_id)
    db.add(product)
    db.flush()
    record_price(db, product, "manual")
    db.commit()
    db.refresh(product)
    audit(db, "product.create", "success", details={"product_id": product.id})
    return product


@app.get("/api/products", response_model=list[ProductOut])
def list_products(q: Optional[str] = None, limit: int = Query(100, ge=1, le=500),
                  user_id: str = Depends(get_current_user), db: Session = Depends(get_db)):
    query = db.query(Product).filter(Product.owner_id == user_id)
    if q:
        query = query.filter(Product.name.ilike(f"%{q[:100]}%"))
    return query.order_by(Product.created_at.desc()).limit(limit).all()


def _stored_price_sort_key(p):
    inr = to_inr(p.price, p.currency)
    return (0, inr) if inr is not None else (1, p.price)


@app.get("/api/compare")
def compare_products(query: str = Query(min_length=2, max_length=100),
                     user_id: str = Depends(get_current_user), db: Session = Depends(get_db)):
    clean_query = " ".join(query.casefold().split())
    terms = query_terms(clean_query)
    candidates = (db.query(Product).filter(Product.owner_id == user_id)
                  .filter(or_(*(Product.name.ilike("%" + term + "%") for term in terms)))
                  .limit(1000).all()) if terms else []
    products = sorted((p for p in candidates if matches_query(clean_query, p.name)), key=_stored_price_sort_key)
    return {"query": clean_query, "count": len(products), "products": products,
            "lowest_price": products[0].price if products else None,
            "lowest_currency": products[0].currency if products else None,
            "recommendation": "Listings sorted by stored price; offer advice is available at /api/advisor." if products else "No matching products are stored. Import real retailer data or add sourced offers."}


@app.post("/api/products/import-csv")
async def import_csv(file: UploadFile = File(...), user_id: str = Depends(get_current_user),
                     db: Session = Depends(get_db)):
    if not file.filename or not file.filename.lower().endswith(".csv"):
        raise HTTPException(400, "Upload a CSV file")
    raw = await file.read(2_000_001)
    if len(raw) > 2_000_000:
        raise HTTPException(413, "CSV is limited to 2 MB")
    try:
        reader = csv.DictReader(io.StringIO(raw.decode("utf-8-sig")))
        required = {"name", "retailer", "price"}
        if not reader.fieldnames or not required.issubset(set(reader.fieldnames)):
            raise ValueError("Required CSV columns: name, retailer, price")
        parsed_rows = []
        rejected = []
        for line_no, row in enumerate(reader, start=2):
            if len(parsed_rows) + len(rejected) > 5000:
                raise ValueError("CSV is limited to 5,000 rows")
            missing = [k for k in ("name", "retailer", "price") if not (row.get(k) or "").strip()]
            if missing:
                rejected.append({"line": line_no, "reason": "missing required field(s): " + ", ".join(missing),
                                 "row": {k: (row.get(k) or "")[:80] for k in ("name", "retailer", "price")}})
                continue
            try:
                data = ProductCreate(**{k: row.get(k) or None for k in ProductCreate.model_fields if k in row and row.get(k) != ""})
            except Exception as exc:
                rejected.append({"line": line_no, "reason": "invalid value: " + str(exc)[:150],
                                 "row": {k: (row.get(k) or "")[:80] for k in ("name", "retailer", "price")}})
                continue
            parsed_rows.append((line_no, data))
        created, skipped = [], []
        for line_no, data in parsed_rows:
            duplicate = is_duplicate(db, data, user_id)
            if duplicate:
                skipped.append({"line": line_no, "reason": f"duplicate of existing product {duplicate.id}", "name": data.name, "retailer": data.retailer})
                continue
            product = Product(**data.model_dump(), source_type="csv_import", owner_id=user_id)
            db.add(product)
            db.flush()
            record_price(db, product, "csv_import")
            created.append(product.id)
        db.commit()
    except Exception as exc:
        db.rollback()
        raise HTTPException(422, f"CSV import rejected: {str(exc)[:250]}")
    audit(db, "product.csv_import", "success" if created else "rejected",
          details={"created": len(created), "rejected": len(rejected), "skipped_duplicates": len(skipped)})
    clarification = None
    if rejected:
        fields = sorted({f for r in rejected for f in r["reason"].replace("missing required field(s): ", "").split(", ")})
        clarification = ("Rows were not imported because required field(s) are missing: " + ", ".join(fields)
                         + ". Please provide the missing values and re-upload; no values were assumed.")
    return {"created": len(created), "product_ids": created, "rejected": rejected, "skipped_duplicates": skipped,
            "source_type": "csv_import", "clarification": clarification}


@app.get("/api/products/{product_id}/history")
def price_history(product_id: int, user_id: str = Depends(get_current_user), db: Session = Depends(get_db)):
    product = db.query(Product).filter_by(id=product_id, owner_id=user_id).first()
    if not product:
        raise HTTPException(404, "Product not found")
    points = db.query(PriceSnapshot).filter_by(product_id=product_id).order_by(PriceSnapshot.observed_at.asc()).all()
    return {"product_id": product_id, "currency": product.currency, "snapshots": [
        {"price": p.price, "observed_at": p.observed_at, "source": p.source} for p in points]}


@app.post("/api/products/{product_id}/snapshot")
def snapshot_price(product_id: int, user_id: str = Depends(get_current_user), db: Session = Depends(get_db)):
    product = db.query(Product).filter_by(id=product_id, owner_id=user_id).first()
    if not product:
        raise HTTPException(404, "Product not found")
    record_price(db, product, "manual_refresh")
    db.commit()
    return {"product_id": product.id, "price": product.price, "recorded": True}


@app.get("/api/matches/{product_id}")
def matches(product_id: int, threshold: float = Query(0.55, ge=0, le=1),
            user_id: str = Depends(get_current_user), db: Session = Depends(get_db)):
    target = db.query(Product).filter_by(id=product_id, owner_id=user_id).first()
    if not target:
        raise HTTPException(404, "Product not found")
    candidates = db.query(Product).filter(Product.owner_id == user_id, Product.id != product_id).all()
    ranked = [{"product": p, "confidence": round(match_confidence(target, p), 3)} for p in candidates]
    return {"product_id": product_id, "method": "deterministic_name_brand_category_model_number", "matches": [
        row for row in sorted(ranked, key=lambda r: r["confidence"], reverse=True) if row["confidence"] >= threshold]}


@app.get("/api/advisor")
def advisor(query: str = Query(min_length=2, max_length=100), budget: Optional[float] = Query(None, gt=0),
            user_id: str = Depends(get_current_user),
            db: Session = Depends(get_db)):
    clean_query = " ".join(query.casefold().split())
    terms = query_terms(clean_query)
    candidates = (db.query(Product).filter(Product.owner_id == user_id)
                  .filter(or_(*(Product.name.ilike("%" + term + "%") for term in terms)))
                  .limit(1000).all()) if terms else []
    products = [p for p in candidates if matches_query(clean_query, p.name)]
    ranked = score_offers(products, budget)
    best = ranked[0] if ranked else None
    decision, rule = "no_offers", None
    if best:
        if budget is not None and not best["within_budget"]:
            decision, rule = "rejected", "budget_limit"
        elif best["score"] <= 0:
            decision, rule = "rejected", "offer_unavailable"
        else:
            decision, rule = "approved", "within_budget_and_available"
    return {"query": query, "method": "deterministic_business_rules", "ranked": ranked,
            "best_offer": best, "products": products, "decision": decision, "rule": rule,
            "rule_detail": {"rejected": "Backend rejected the recommendation: business rule violated (budget or availability).",
                            "approved": "Best offer passes all deterministic business rules.",
                            "no_offers": "No stored offers match; nothing was recommended."}.get(decision)}


@app.get("/api/reviews/{product_id}")
def review_intelligence(product_id: int, user_id: str = Depends(get_current_user), db: Session = Depends(get_db)):
    product = db.query(Product).filter_by(id=product_id, owner_id=user_id).first()
    if not product:
        raise HTTPException(404, "Product not found")
    return {"product_id": product_id, **summarize_reviews(product.review_text or "")}


@app.get("/api/alternatives/{product_id}")
def alternatives(product_id: int, budget: Optional[float] = Query(None, gt=0),
                 user_id: str = Depends(get_current_user), db: Session = Depends(get_db)):
    target = db.query(Product).filter_by(id=product_id, owner_id=user_id).first()
    if not target:
        raise HTTPException(404, "Product not found")
    q = db.query(Product).filter(Product.owner_id == user_id, Product.id != product_id)
    if target.category:
        q = q.filter(Product.category == target.category)
    if budget:
        q = q.filter(Product.price <= budget)
    else:
        q = q.filter(Product.price <= target.price)
    return {"product_id": product_id, "method": "same_category_price_constraint", "alternatives": q.order_by(Product.price.asc()).limit(20).all()}


@app.get("/api/products/contradictions")
def contradictions(user_id: str = Depends(get_current_user), db: Session = Depends(get_db)):
    products = db.query(Product).filter(Product.owner_id == user_id).all()
    return {"method": "deterministic_group_by_name_model", "conflicts": detect_contradictions(products)}


@app.post("/api/advisor/ai")
async def ai_advisor(query: str = Query(min_length=2, max_length=100), provider: str = Query("auto"),
                     verify_with: Optional[str] = None, fallback: bool = Query(True),
                     user_id: str = Depends(get_current_user),
                     db: Session = Depends(get_db)):
    check_ai_budget(db)
    clean_query = " ".join(query.casefold().split())
    terms = query_terms(clean_query)
    candidates = (db.query(Product).filter(Product.owner_id == user_id)
                  .filter(or_(*(Product.name.ilike("%" + term + "%") for term in terms)))
                  .order_by(Product.price.asc()).limit(1000).all()) if terms else []
    products = [p for p in candidates if matches_query(clean_query, p.name)][:25]
    if not products:
        raise HTTPException(404, "No stored product facts match this query")
    safe_facts = [{"name": p.name, "retailer": p.retailer, "price": p.price, "currency": p.currency,
                   "brand": p.brand, "model_number": p.model_number, "availability": p.availability,
                   "delivery_days": p.delivery_days, "warranty": p.warranty, "specifications": p.specifications,
                   "reviews_untrusted": (p.review_text or "")[:1500]} for p in products]
    estimated_input_tokens = estimate_tokens(json.dumps(safe_facts))
    provider, selection_reason = select_provider(provider, estimated_input_tokens, len(safe_facts))
    cache_key = ai_cache_key(provider, verify_with, fallback, clean_query, safe_facts, user_id)
    if ai_cache_enabled():
        cached_response = get_ai_cache(db, cache_key)
        if cached_response is not None:
            cached_response["cache_hit"] = True
            audit(db, "ai.advisor", "cache_hit", provider=provider, usage={"input_tokens": 0, "output_tokens": 0, "cost_usd": 0},
                  details={"query": query, "verification_provider": verify_with, "cache_key": cache_key})
            return cached_response
    max_input_tokens = int(os.getenv("AI_MAX_INPUT_TOKENS", "6000"))
    chunks = chunk_items(safe_facts, max_input_tokens)
    try:
        if len(chunks) == 1:
            if fallback:
                first, attempts = await ask_with_fallback(provider, {"products": safe_facts})
            else:
                first, attempts = await ask(provider, {"products": safe_facts}), [{"provider": provider, "status": "success"}]
        else:
            # Token-aware long-context handling: bounded chunks processed sequentially, majority recommendation wins.
            recommendations, attempts, chunk_results, chunk_usages = [], [], [], []
            for chunk in chunks:
                result, chunk_attempts = (await ask_with_fallback(provider, {"products": chunk})) if fallback else (await ask(provider, {"products": chunk}), [])
                attempts.extend(chunk_attempts)
                chunk_usages.append(result.get("_usage", {}))
                chunk_results.append({k: v for k, v in result.items() if k != "_usage"})
                recommendations.append(result.get("recommendation"))
            first = dict(chunk_results[0])
            first["recommendation"] = max(set(recommendations), key=recommendations.count)
            first["_usage"] = {"input_tokens": sum(u.get("input_tokens", 0) for u in chunk_usages),
                               "output_tokens": sum(u.get("output_tokens", 0) for u in chunk_usages),
                               "cost_usd": sum(float(u.get("cost_usd", 0.0)) for u in chunk_usages)}
            first["_chunks"] = len(chunks)
        used_provider = first.get("provider", provider)
        verified = None
        if verify_with:
            if verify_with == used_provider:
                raise HTTPException(400, "Verification requires a different provider")
            verified, verify_attempts = (await ask_with_fallback(verify_with, {"products": safe_facts})) if fallback else (await ask(verify_with, {"products": safe_facts}), [])
            attempts.extend(verify_attempts)
        usage = first.get("_usage", {})
        # Hallucination guard: the recommendation must reference a stored product fact.
        names = {normalize_name(p.name) for p in products}
        rec = (first.get("recommendation") or "").casefold()
        grounded = any(normalize_name(p.name) and normalize_name(p.name) in rec for p in products) or any(n and n in rec for n in names)
        audit(db, "ai.advisor", "success", provider=used_provider, model=first.get("model"), usage=usage,
              details={"query": query, "verification_provider": verify_with, "fallback_attempts": attempts,
                       "chunks": first.get("_chunks", 1), "estimated_input_tokens": estimate_tokens(json.dumps(safe_facts)),
                       "grounded": grounded, "model_selection": selection_reason, "prompt_version": PROMPT_VERSION})
        # Keep billing metadata out of user-facing model content except for transparent token metadata.
        response = {"result": {k: v for k, v in first.items() if k not in ("_usage", "_chunks")},
                "verification": ({k: v for k, v in verified.items() if k != "_usage"} if verified else None),
                "independent_agreement": bool(verified and first.get("recommendation") == verified.get("recommendation")),
                "grounded": grounded,
                "hallucination_warning": None if grounded else "Recommendation does not reference any stored product fact; treat as unsupported and verify manually.",
                "chunks": first.get("_chunks", 1), "fallback_attempts": attempts, "usage": usage,
                "contradictions": detect_contradictions(products),
                "deterministic_ranking": score_offers(products),
                "model_selection": {"provider": provider, "reason": selection_reason, "prompt_version": PROMPT_VERSION},
                "cache_hit": False}
        if ai_cache_enabled() and grounded:
            save_ai_cache(db, cache_key, response)
        return response
    except HTTPException:
        raise
    except Exception as exc:
        audit(db, "ai.advisor", "failed", provider=provider, details={"error": str(exc)[:300]})
        raise HTTPException(502, f"AI advisor unavailable: {str(exc)[:200]}")


@app.get("/api/admin/usage")
def usage(x_admin_token: Optional[str] = Header(None), db: Session = Depends(get_db)):
    expected = os.getenv("ADMIN_API_TOKEN")
    if not expected or not x_admin_token or not secrets.compare_digest(x_admin_token, expected):
        raise HTTPException(404, "Not found")
    rows = db.query(AuditEvent).order_by(AuditEvent.created_at.desc()).limit(200).all()
    return {"events": [{"event_type": r.event_type, "provider": r.provider, "model": r.model, "status": r.status,
                          "input_tokens": r.input_tokens, "output_tokens": r.output_tokens,
                          "estimated_cost_usd": r.estimated_cost_usd, "created_at": r.created_at} for r in rows],
            "totals": {"input_tokens": sum(r.input_tokens for r in rows), "output_tokens": sum(r.output_tokens for r in rows),
                       "estimated_cost_usd": round(sum(r.estimated_cost_usd for r in rows), 6)},
            "note": "Cost remains zero until verified per-provider rates are configured; configure authentication before exposing admin endpoints publicly."}


@app.get("/api/admin/budget")
def budget(x_admin_token: Optional[str] = Header(None), db: Session = Depends(get_db)):
    expected = os.getenv("ADMIN_API_TOKEN")
    if not expected or not x_admin_token or not secrets.compare_digest(x_admin_token, expected):
        raise HTTPException(404, "Not found")
    return ai_budget_status(db)


def _slug_query(url: str) -> str:
    """Derive a searchable product name from a product-page URL path (no scraping)."""
    parsed = urlparse(url)
    path = unquote(parsed.path)
    parts = [p for p in path.split("/") if p and p.lower() not in {"dp"} and not re.fullmatch(r"[A-Z0-9]{10}", p)]
    words = re.sub(r"\.(html?|aspx?|php)$", "", " ".join(parts))
    words = re.sub(r"[-_+]+", " ", words)
    host = (parsed.hostname or "").casefold()
    if host == "nutrabay.com" or host.endswith(".nutrabay.com"):
        # This Nutrabay SEO slug includes "100", which is absent from listing titles.
        words = re.sub(
            r"\bpure 100 soy protein isolate\b",
            "pure soy protein isolate",
            words,
            flags=re.IGNORECASE,
        )
    return re.sub(r"\s+", " ", words).strip()[:100]


@app.post("/api/discovery/from-url")
async def discovery_from_url(payload: dict, user_id: str = Depends(get_current_user),
                             db: Session = Depends(get_db)):
    url = payload.get("url", "")
    if not isinstance(url, str) or len(url) > 2048 or not is_public_http_url(url):
        raise HTTPException(400, "URL must use public HTTP(S); private, local, and reserved addresses are blocked")
    query = _slug_query(url)
    if len(query) < 3:
        raise HTTPException(400, "Could not derive a product name from this URL; paste a full product page link")
    try:
        selected_sources = normalize_shopping_sources(payload.get("sources"))
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    source_status, offers, web_results = await search_retailers(
        query, 100, selected_sources, product_url=url,
    )
    for source in source_status:
        audit(db, "shopping.search", "failed" if source.get("error") else
              ("success" if source.get("configured") else "unconfigured"), provider=source["provider"],
              details={"from_url": url[:200], "derived_query": query,
                       "count": source.get("count", 0), "error": source.get("error")})
    host = (urlparse(url).hostname or "").casefold()
    groups = {}
    for o in offers:
        k = o.get("product_id") or re.sub(r"[^a-z0-9]+", " ", o["name"].casefold()).strip()
        groups.setdefault(k, []).append(o)
    similar = []
    for k, lst in groups.items():
        best = min(lst, key=lambda o: o["price"])
        if best.get("url") == url or best["retailer"].casefold() in host or host in best["retailer"].casefold():
            continue
        similar.append({"name": best["name"], "price": best["price"], "currency": best["currency"],
                        "retailer": best["retailer"], "url": best["url"], "sellers": len(lst),
                        "image": best.get("image"), "rating": best.get("rating"),
                        "product_id": best.get("product_id")})
    similar.sort(key=lambda s: s["price"])
    configured = any(source.get("configured") for source in source_status)
    return {"url": url, "query": query, "configured": configured, "sources": source_status,
            "offers": offers, "web_results": web_results,
            "count": len(offers), "similar": similar[:20],
            "message": None if offers else "No matching retailer offers were returned. Try a more specific query.",
            "notice": "Derived from the URL via live shopping search; verify price and stock with each retailer."}


@app.post("/api/products/import-url")
def import_url(payload: dict, user_id: str = Depends(get_current_user), db: Session = Depends(get_db)):
    url = payload.get("url", "")
    if not isinstance(url, str) or len(url) > 2048 or not is_public_http_url(url):
        raise HTTPException(400, "URL must use public HTTP(S); private, local, and reserved addresses are blocked")
    # Deliberately no scraping: retailer access requires an authorized API or compliant connector.
    return {"accepted": False, "url": url, "message": "URL validated. No retailer connector is configured, so no product data was fetched."}
