import logging
import time
from urllib.parse import quote_plus
import httpx
from app.core.config import FRESHIOZ_API_URL, FRESHIOZ_CATALOG_TTL_SECONDS, FRESHIOZ_WEB_URL

logger = logging.getLogger(__name__)

_catalog_cache: list[dict] = []
_cache_expires_at: float = 0.0


def _extract_raw_items(payload) -> list[dict]:
    """Handle common API response shapes (list or {products/items/data: [...]})."""
    if isinstance(payload, list):
        return payload
    if isinstance(payload, dict):
        for key in ("products", "items", "data", "catalog"):
            val = payload.get(key)
            if isinstance(val, list):
                return val
    return []


def _normalize_product(raw: dict) -> dict | None:
    """Normalize a Freshioz catalog item into a consistent dictionary."""
    product_id = (
        raw.get("id")
        or raw.get("product_id")
        or raw.get("sku")
        or raw.get("slug")
    )
    name = raw.get("name") or raw.get("title") or raw.get("product_name")
    if not product_id or not name:
        return None

    image_url = raw.get("image_url") or raw.get("image") or raw.get("thumbnail")
    if not image_url and isinstance(raw.get("images"), list) and raw["images"]:
        first_img = raw["images"][0]
        image_url = first_img if isinstance(first_img, str) else first_img.get("url")

    in_stock = raw.get("in_stock", raw.get("is_available", raw.get("available", True)))
    if isinstance(raw.get("stock"), (int, float)) and raw["stock"] <= 0:
        in_stock = False

    return {
        "id": str(product_id),
        "name": str(name),
        "category": str(raw.get("category") or raw.get("cat") or ""),
        "pack_size": str(raw.get("pack_size") or raw.get("unit") or raw.get("weight") or ""),
        "price": raw.get("price") or raw.get("sale_price") or raw.get("selling_price"),
        "mrp": raw.get("mrp") or raw.get("original_price"),
        "image_url": image_url,
        "in_stock": bool(in_stock),
        "description": str(raw.get("description") or ""),
        "url": f"{FRESHIOZ_WEB_URL}/product/{product_id}",
    }


async def get_freshioz_catalog(force_refresh: bool = False) -> list[dict]:
    """Fetch and cache the live Freshioz product catalog."""
    global _catalog_cache, _cache_expires_at

    now = time.time()
    if not force_refresh and _catalog_cache and now < _cache_expires_at:
        return _catalog_cache

    url = f"{FRESHIOZ_API_URL}/api/catalog?_t={int(now * 1000)}"
    try:
        async with httpx.AsyncClient(timeout=httpx.Timeout(15.0, connect=8.0)) as client:
            resp = await client.get(url)
            resp.raise_for_status()
            raw_items = _extract_raw_items(resp.json())

        normalized = []
        for item in raw_items:
            if isinstance(item, dict):
                prod = _normalize_product(item)
                if prod and prod["in_stock"]:
                    normalized.append(prod)

        if normalized:
            _catalog_cache = normalized
            _cache_expires_at = now + FRESHIOZ_CATALOG_TTL_SECONDS
            return _catalog_cache
    except Exception as exc:
        logger.warning(f"Failed to fetch Freshioz catalog: {exc}")

    # Return stale cache if available rather than failing chat
    return _catalog_cache


def filter_catalog_for_user(
    products: list[dict],
    health_profile: dict | None = None,
    diet_plan: dict | None = None,
) -> list[dict]:
    """Exclude any products matching the user's allergies or avoided foods."""
    blocked_terms: set[str] = set()
    for source in (health_profile or {}, diet_plan or {}):
        for key in ("allergies", "food_allergies", "avoid_foods", "foods_to_avoid"):
            val = source.get(key)
            if isinstance(val, list):
                blocked_terms.update(str(x).strip().lower() for x in val if x)
            elif isinstance(val, str):
                blocked_terms.update(x.strip().lower() for x in val.split(",") if x.strip())

    if not blocked_terms:
        return products

    filtered = []
    for prod in products:
        searchable = f"{prod['name']} {prod['category']} {prod['description']}".lower()
        if any(term in searchable for term in blocked_terms):
            continue
        filtered.append(prod)
    return filtered


def build_catalog_search_url(query: str) -> str:
    """Fallback Freshioz search URL when a requested item isn't in the live catalog."""
    return f"{FRESHIOZ_WEB_URL}/catalog?q={quote_plus(query)}"