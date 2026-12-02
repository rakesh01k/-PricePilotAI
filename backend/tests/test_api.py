import os
import tempfile
from types import SimpleNamespace

from sqlalchemy import create_engine
from sqlalchemy.pool import StaticPool

db_file = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
db_file.close()
os.environ["DATABASE_URL"] = "sqlite:///" + db_file.name

from fastapi.testclient import TestClient
import app.main as main_module
from app.main import app, _slug_query
from app.database import SessionLocal
from app.models.pricescout import Comparison, MerchantOffer
from app.services.shopping import matches_query
from app.services.url_safety import is_public_http_url

client = TestClient(app)


def test_empty_search_and_providers():
    assert client.get("/api/health").json()["status"] == "healthy"
    assert len(client.get("/api/providers").json()["providers"]) >= 3
    assert client.get("/api/compare", params={"query": "Gadget"}).json()["count"] == 0


def test_authenticated_api_rejects_missing_bearer_token(monkeypatch):
    monkeypatch.setenv("AUTH_REQUIRED", "true")
    monkeypatch.setenv("SUPABASE_URL", "https://project.example")

    response = client.get("/api/products")

    assert response.status_code == 401


def test_existing_sqlite_products_are_unassigned_after_owner_migration():
    legacy_engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    with legacy_engine.begin() as connection:
        connection.exec_driver_sql(
            "CREATE TABLE products (id INTEGER PRIMARY KEY, created_at DATETIME)"
        )
        connection.exec_driver_sql(
            "INSERT INTO products (id, created_at) VALUES (1, CURRENT_TIMESTAMP)"
        )

    main_module.migrate_existing_sqlite(legacy_engine)

    with legacy_engine.connect() as connection:
        row = connection.exec_driver_sql("SELECT owner_id FROM products WHERE id = 1").one()
        indexes = {result[1] for result in connection.exec_driver_sql("PRAGMA index_list(products)")}
    assert row.owner_id is None
    assert "ix_products_owner_id" in indexes


def test_saved_products_are_private_per_authenticated_user():
    main_module.app.dependency_overrides[main_module.get_current_user] = lambda: "user-a"
    payload = {"name": "Private Test Phone 128 GB", "retailer": "Example Store", "price": 500}
    try:
        created = client.post("/api/products", json=payload)
        assert created.status_code == 200, created.text
        product_id = created.json()["id"]

        main_module.app.dependency_overrides[main_module.get_current_user] = lambda: "user-b"
        assert client.get("/api/products").json() == []
        assert client.get("/api/compare", params={"query": "Private Test Phone"}).json()["count"] == 0
        assert client.get(f"/api/products/{product_id}/history").status_code == 404

        other_user_product = client.post("/api/products", json=payload)
        assert other_user_product.status_code == 200, other_user_product.text
        assert other_user_product.json()["id"] != product_id
    finally:
        main_module.app.dependency_overrides.pop(main_module.get_current_user, None)


def test_pricescout_redirect_is_scoped_to_comparison_owner():
    db = SessionLocal()
    comparison = Comparison(request_id="private-redirect-test", user_id="user-a",
                            query="private phone", status="COMPLETED")
    db.add(comparison)
    db.commit()
    db.refresh(comparison)
    offer = MerchantOffer(comparison_id=comparison.id, source="Amazon India",
                         title="Private phone", price=100, currency="INR",
                         link="https://www.amazon.in/dp/private-test")
    db.add(offer)
    db.commit()
    db.refresh(offer)
    offer_id = offer.offer_id
    db.close()
    try:
        main_module.app.dependency_overrides[main_module.get_current_user] = lambda: "user-b"
        assert client.get(f"/api/v1/redirect/{offer_id}", follow_redirects=False).status_code == 404
        main_module.app.dependency_overrides[main_module.get_current_user] = lambda: "user-a"
        response = client.get(f"/api/v1/redirect/{offer_id}", follow_redirects=False)
        assert response.status_code == 302
        assert response.headers["location"] == "https://www.amazon.in/dp/private-test"
    finally:
        main_module.app.dependency_overrides.pop(main_module.get_current_user, None)


def test_live_search_preserves_matched_offers_when_ai_flags_them(monkeypatch):
    offers = [
        {"retailer": "Amazon.in", "name": "Acme Phone X", "price": 100},
        {"retailer": "Flipkart", "name": "Acme Phone X", "price": 101},
        {"retailer": "Croma", "name": "Acme Phone X", "price": 102},
    ]

    async def fake_search(query, limit, selected_sources):
        return ([{"provider": "serper_shopping", "configured": True, "count": 3}], offers, [])

    async def fake_invoke_json(*args, **kwargs):
        return SimpleNamespace(
            data=SimpleNamespace(offers=[
                SimpleNamespace(offer_id=1, relevant=True),
                SimpleNamespace(offer_id=2, relevant=False),
                SimpleNamespace(offer_id=3, relevant=False),
            ]),
            provider="gemini",
            model="gemini-3.5-flash-lite",
            prompt_tokens=1,
            completion_tokens=1,
            estimated_cost_usd=0.0001,
        )

    monkeypatch.setattr(main_module, "search_retailers", fake_search)
    monkeypatch.setattr(main_module.llm_gateway, "provider_is_configured", lambda model: True)
    monkeypatch.setattr(main_module.llm_gateway, "invoke_json", fake_invoke_json)

    response = client.get(
        "/api/discovery/search",
        params={"query": "Acme Phone X", "sources": "serper_shopping"},
    )

    assert response.status_code == 200
    result = response.json()
    assert result["count"] == 3
    assert {offer["retailer"] for offer in result["offers"]} == {"Amazon.in", "Flipkart", "Croma"}
    assert result["search_ai"]["retained_offers"] == 3
    assert result["search_ai"]["ai_rejected_offers"] == 2


def test_product_history_advisor_and_reviews():
    response = client.post("/api/products", json={"name": "Acme Phone 128 GB", "retailer": "Retailer One", "price": 500,
      "brand": "Acme", "category": "phone", "model_number": "A-128", "review_text": "Great battery. Poor camera."})
    assert response.status_code == 200, response.text
    product_id = response.json()["id"]
    assert client.get("/api/compare", params={"query": "ACME PHONE"}).json()["count"] == 1
    assert client.get("/api/compare", params={"query": "acme phone"}).json()["count"] == 1
    assert client.get("/api/compare", params={"query": "Acme phone under 60000"}).json()["count"] == 1
    assert len(client.get(f"/api/products/{product_id}/history").json()["snapshots"]) == 1
    assert client.get(f"/api/reviews/{product_id}").json()["positive_count"] == 1
    assert client.get("/api/advisor", params={"query": "Acme Phone"}).json()["best_offer"]["product_id"] == product_id


def test_ssrf_guard_rejects_local_addresses():
    assert client.post("/api/products/import-url", json={"url": "http://127.0.0.1/admin"}).status_code == 400


def test_admin_endpoints_fail_closed_without_configured_token(monkeypatch):
    monkeypatch.delenv("ADMIN_API_TOKEN", raising=False)
    assert client.get("/api/admin/usage").status_code == 404
    assert client.get("/api/admin/budget").status_code == 404
    assert client.get("/api/v1/audit-logs").status_code == 404
    assert client.get("/api/v1/budget").status_code == 404


def test_admin_endpoints_accept_configured_token(monkeypatch):
    monkeypatch.setenv("ADMIN_API_TOKEN", "test-admin-token")
    headers = {"x-admin-token": "test-admin-token"}
    assert client.get("/api/admin/usage", headers=headers).status_code == 200
    assert client.get("/api/admin/budget", headers=headers).status_code == 200
    assert client.get("/api/v1/audit-logs", headers=headers).status_code == 200
    assert client.get("/api/v1/budget", headers=headers).status_code == 200


def test_url_safety_rejects_private_targets():
    assert not is_public_http_url("http://127.0.0.1/admin")
    assert not is_public_http_url("http://localhost/admin")
    assert not is_public_http_url("ftp://example.com/file")


def test_nutrabay_product_url_matches_listing_title_without_slug_only_100():
    url = ("https://nutrabay.com/product/nutrabay-pure-100-soy-protein-isolate/"
           "?pId=4186049&vId=1886437&pa_weight=1+kg+%282.2+lb%29&pa_flavour=Unflavoured"
           "&utm_source=facebook")
    query = _slug_query(url)

    assert query == "product nutrabay pure soy protein isolate"
    assert matches_query(query, "Nutrabay Pure Soy Protein Isolate - 1 kg (2.2 lb), Unflavoured")
    assert "100" in _slug_query("https://example.com/product/pure-100-soy-protein-isolate")


def test_redirect_rejects_non_public_stored_url():
    db = SessionLocal()
    comparison = Comparison(request_id="redirect-test", user_id="local-dev", query="test", status="COMPLETED")
    db.add(comparison)
    db.commit()
    db.refresh(comparison)
    offer = MerchantOffer(comparison_id=comparison.id, source="Local", title="Local offer", price=10,
                         currency="INR", link="http://127.0.0.1/evil")
    db.add(offer)
    db.commit()
    db.refresh(offer)
    offer_id = offer.offer_id
    db.close()
    response = client.get(f"/api/v1/redirect/{offer_id}", follow_redirects=False)
    assert response.status_code == 400
