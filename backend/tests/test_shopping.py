from app.services.marketplaces import _offer
from app.services.shopping import matches_query, normalize_search_query
from app.services.ebay import _normalize


def test_real_listing_is_normalized_without_fabrication():
    item = _offer({"title": "Phone 128 GB", "link": "https://www.amazon.in/dp/example",
                   "extracted_price": 69999, "rating": 4.4},
                  "Amazon India", "live_amazon", "phone 128 gb")
    assert item["price"] == 69999
    assert item["retailer"] == "Amazon India"
    assert item["url"] == "https://www.amazon.in/dp/example"
    assert item["source_type"] == "live_amazon"


def test_unusable_search_row_is_omitted():
    assert _offer({"title": "Unknown", "link": "https://www.amazon.in/dp/example"},
                  "Amazon India", "live_amazon", "unknown") is None


def test_shopping_results_must_match_brand_and_model():
    assert matches_query("iphone 14", "Apple iPhone 14 128GB")
    assert not matches_query("iphone 14", "Samsung Galaxy A57 5G")
    assert not matches_query("iphone 14", "Protective Case for iPhone 14")


def test_query_intent_words_do_not_prevent_a_match():
    assert matches_query("best iPhone 14 price in India", "Apple iPhone 14 128GB")


def test_macbook_spelling_variants_match_macbook_listings():
    assert normalize_search_query("mac book") == "macbook"
    assert matches_query("mac book", "Apple MacBook Air M2 13 inch")
    assert matches_query("MacBook", "Apple MacBook Pro 14 M3")
    assert not matches_query("mac book", "Samsung Galaxy Book4")


def test_brand_and_model_matching_ignores_case():
    assert matches_query("IPHONE 14", "Apple iPhone 14 128GB")
    assert matches_query("iPhOnE 14", "APPLE IPHONE 14 128GB")
    assert matches_query("iphone 14", "Apple iPhone 14 128GB")


def test_search_handles_other_product_types_and_natural_language():
    assert matches_query("best laptops under 60000", "Lenovo IdeaPad Slim 3 15 inch laptop")
    assert matches_query("wireless headphones with noise cancellation", "Sony wireless noise cancelling headphones")
    assert matches_query("orange juice", "Tropicana Orange Juice 1 L")
    assert matches_query("running shoes for women", "Nike Women's Running Shoe")


def test_equivalent_metric_and_imperial_weight_matches_listing_without_conversion():
    query = "Nutrabay Pure Soy Protein Isolate - 1 kg (2.2 lb), Unflavoured"

    assert matches_query(query, "Nutrabay Pure Soy Protein Isolate 1kg Unflavoured")
    assert matches_query(query, "Nutrabay Pure Soy Protein Isolate 1 kg Unflavoured")
    assert not matches_query(query, "Nutrabay Pure Soy Protein Isolate 2kg Unflavoured")
    assert normalize_search_query(query) == "Nutrabay Pure Soy Protein Isolate - 1 kg, Unflavoured"


def test_ebay_listing_normalizes_actual_marketplace_currency():
    item = _normalize({"title": "Apple iPhone 14 128GB", "itemWebUrl": "https://www.ebay.com/itm/123",
                       "seller": {"username": "seller42"}, "price": {"value": "299.99", "currency": "USD"}}, None)
    assert item["price"] == 299.99
    assert item["currency"] == "USD"
    assert item["retailer"] == "eBay · seller42"
