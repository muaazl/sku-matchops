"""Domain and catalog schema constants for the Backend API Gateway."""

DOMAIN_MARKET = "market"
DOMAIN_FOOD = "food"
DOMAINS = (DOMAIN_MARKET, DOMAIN_FOOD)

AUTO_THRESHOLD = 0.80
REVIEW_THRESHOLD = 0.50
CACHE_SALT = "MatchOps_v4"

FOOD_CATALOG_SHEET = "Food Catalog"
MARKET_CATALOG_SHEET = "Market Catalog"

CATALOG_COL_MAP_FOOD = {
    "Dish Name": "name",
    "Item Name": "name",
    "Name": "name",
    "Description": "description",
    "SellerCategory": "seller_category",
    "Seller Category": "seller_category",
    "Seller_Category": "seller_category",
    "GenericKeywords": "generic_keywords",
    "Generic Keywords": "generic_keywords",
    "Generic keywords": "generic_keywords",
    "generic keywords": "generic_keywords",
    "BasicType": "basic_type",
    "Basic Type": "basic_type",
    "Basic_Type": "basic_type",
    "basictype": "basic_type",
    "Flavor": "flavor",
    "Flavour": "flavor",
    "Price": "price",
    "Region": "region",
    "Category": "region",
}

CATALOG_COL_MAP_MARKET = {
    "Item Name": "name",
    "Name": "name",
    "Description": "description",
    "SellerCategory": "seller_category",
    "Seller Category": "seller_category",
    "Seller_Category": "seller_category",
    "GenericKeywords": "generic_keywords",
    "Generic Keywords": "generic_keywords",
    "Generic keywords": "generic_keywords",
    "generic keywords": "generic_keywords",
    "BasicType": "basic_type",
    "Basic Type": "basic_type",
    "Basic_Type": "basic_type",
    "basictype": "basic_type",
    "Brand": "brand",
    "Category": "category",
    "Price": "price",
}

BRANDS_COL_MAP = {
    "Brand Name": "name",
    "Flavor Name": "name",
    "Aliases": "aliases",
    "Is_Weak": "is_weak",
    "Is_Meat": "is_meat",
    "Is_Vegetable": "is_vegetable",
    "Is_Seafood": "is_seafood",
}


def get_third_tag_col(domain: str = DOMAIN_MARKET) -> str:
    """Returns the third taxonomy column name for the given domain."""
    return "region" if domain == DOMAIN_FOOD else "category"
