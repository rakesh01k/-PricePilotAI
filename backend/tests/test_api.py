import os
import tempfile

db_file = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
db_file.close()
os.environ["DATABASE_URL"] = "sqlite:///" + db_file.name

from fastapi.testclient import TestClient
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
    comparison = Comparison(request_id="redirect-test", user_id="anonymous", query="test", status="COMPLETED")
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
