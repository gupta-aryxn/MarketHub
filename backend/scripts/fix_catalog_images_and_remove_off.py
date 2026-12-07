"""Remove MRP/OFF badges from MH-IN-* products, populate missing Category images, and replace fallback/shared product images with verified name-matching photos."""

from __future__ import annotations

import json
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from collections import defaultdict
from typing import Any, Dict, List, Set

BACKEND_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
CATALOG_PATH = os.path.join(BACKEND_DIR, "data", "india_master_catalog.json")
if BACKEND_DIR not in sys.path:
    sys.path.insert(0, BACKEND_DIR)

from scripts.build_india_catalog_json import BAD_IMAGE_SUBSTRINGS, CATALOG_SPECS

UA = {"User-Agent": "MarketHubCatalogBuilder/2.0 (https://markethub.local; dev@markethub.local)"}
WATCH_FALLBACK_TOKEN = "1523275335684"

CATEGORY_IMAGE_QUERIES: Dict[int, str] = {
    1199: "running sneakers shoes",
    1200: "leather handbag sunglasses",
    1201: "skincare serum cosmetic bottle",
    1202: "dumbbells gym fitness",
    1203: "wooden building blocks toys",
    1204: "motorcycle helmet car",
    1205: "camping tent hiking backpack",
    1206: "golden retriever dog pet",
}


def _http_get_json(url: str, retries: int = 3) -> Dict[str, Any]:
    for attempt in range(retries):
        req = urllib.request.Request(url, headers=UA)
        try:
            with urllib.request.urlopen(req, timeout=12) as resp:
                return json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as e:
            if e.code == 429 and attempt < retries - 1:
                time.sleep(2.5 * (attempt + 1))
                continue
            return {}
        except Exception:
            if attempt < retries - 1:
                time.sleep(1.0)
                continue
            return {}
    return {}


def _is_valid_image_url(url: str) -> bool:
    if not url or not url.startswith("https://"):
        return False
    low = url.lower()
    if any(bad in low for bad in BAD_IMAGE_SUBSTRINGS):
        return False
    if WATCH_FALLBACK_TOKEN in low:
        return False
    return True


def _verify_live_image(url: str) -> bool:
    if not _is_valid_image_url(url):
        return False
    for method in ("HEAD", "GET"):
        req = urllib.request.Request(url, headers=UA, method=method)
        try:
            with urllib.request.urlopen(req, timeout=8) as resp:
                ct = (resp.headers.get("Content-Type") or "").lower()
                if resp.status == 200 and ("image/" in ct or url.lower().endswith((".jpg", ".jpeg", ".png", ".webp"))):
                    return True
        except urllib.error.HTTPError as e:
            if e.code == 405 and method == "HEAD":
                continue
            return False
        except Exception:
            return False
    return False


def fetch_openverse_images(query: str, limit: int = 6) -> List[str]:
    q = urllib.parse.quote(query)
    data = _http_get_json(f"https://api.openverse.org/v1/images/?q={q}&page_size={max(limit * 2, 10)}")
    urls: List[str] = []
    for item in data.get("results") or []:
        url = item.get("url") or ""
        w = int(item.get("width") or 0)
        h = int(item.get("height") or 0)
        if w and h and (w < 350 or h < 250):
            continue
        title = (item.get("title") or "").lower()
        if any(bad in title for bad in BAD_IMAGE_SUBSTRINGS):
            continue
        if _verify_live_image(url):
            urls.append(url)
            if len(urls) >= limit:
                break
    return urls


def fetch_wikimedia_images(query: str, limit: int = 6) -> List[str]:
    params = urllib.parse.urlencode({
        "action": "query",
        "generator": "search",
        "gsrnamespace": "6",
        "gsrsearch": f"{query} filetype:bitmap",
        "gsrlimit": str(max(limit * 2, 10)),
        "prop": "imageinfo",
        "iiprop": "url|mime|size",
        "iiurlwidth": "800",
        "format": "json",
    })
    data = _http_get_json(f"https://commons.wikimedia.org/w/api.php?{params}")
    pages = (data.get("query") or {}).get("pages") or {}
    urls: List[str] = []
    for p in pages.values():
        title = (p.get("title") or "").lower()
        info = (p.get("imageinfo") or [{}])[0]
        url = info.get("thumburl") or info.get("url") or ""
        mime = (info.get("mime") or "").lower()
        if mime not in ("image/jpeg", "image/png", "image/webp"):
            continue
        if int(info.get("width") or 0) < 350 or int(info.get("height") or 0) < 250:
            continue
        if any(bad in (url.lower() + " " + title) for bad in BAD_IMAGE_SUBSTRINGS):
            continue
        if _verify_live_image(url):
            urls.append(url)
            if len(urls) >= limit:
                break
    return urls


def fetch_wikipedia_images(query: str, limit: int = 4) -> List[str]:
    params = urllib.parse.urlencode({
        "action": "query",
        "generator": "search",
        "gsrsearch": query,
        "gsrlimit": "8",
        "prop": "pageimages",
        "pithumbsize": "800",
        "format": "json",
    })
    data = _http_get_json(f"https://en.wikipedia.org/w/api.php?{params}")
    pages = (data.get("query") or {}).get("pages") or {}
    urls: List[str] = []
    for p in pages.values():
        url = (p.get("thumbnail") or {}).get("source") or ""
        if _verify_live_image(url):
            urls.append(url)
            if len(urls) >= limit:
                break
    return urls


def fetch_best_images(subcat: str, noun: str, wiki_q: str, limit: int = 6) -> List[str]:
    # Try Openverse first for crisp product photography
    urls = fetch_openverse_images(wiki_q, limit=limit)
    if len(urls) < 3:
        extra = fetch_openverse_images(noun, limit=limit - len(urls))
        for u in extra:
            if u not in urls:
                urls.append(u)
    if len(urls) < 2:
        wm = fetch_wikimedia_images(wiki_q, limit=limit - len(urls))
        for u in wm:
            if u not in urls:
                urls.append(u)
    if not urls:
        wp = fetch_wikipedia_images(noun, limit=4)
        urls.extend(wp)
    if not urls:
        urls = fetch_wikimedia_images(subcat, limit=4)
    return urls


def main() -> None:
    with open(CATALOG_PATH, "r", encoding="utf-8") as f:
        catalog = json.load(f)
    products: List[Dict[str, Any]] = catalog["products"]

    # Map subcategory -> (noun, wiki_q)
    spec_map: Dict[str, tuple[str, str]] = {
        subcat: (noun, wiki_q)
        for _, _, subcat, noun, wiki_q, *_ in CATALOG_SPECS
    }

    # Detect which subcategories have watch fallback OR share URLs with another subcategory
    url_to_subcats: Dict[str, Set[str]] = defaultdict(set)
    subcat_to_prods: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
    for p in products:
        p.pop("mrp", None)
        if isinstance(p.get("specifications"), dict):
            p["specifications"].pop("mrp", None)
        subcat = (p.get("specifications") or {}).get("subcategory") or ""
        subcat_to_prods[subcat].append(p)
        url_to_subcats[p.get("image_url") or ""].add(subcat)

    bad_subcats: Set[str] = set()
    for p in products:
        u = p.get("image_url") or ""
        subcat = (p.get("specifications") or {}).get("subcategory") or ""
        if WATCH_FALLBACK_TOKEN in u or not u or len(url_to_subcats[u]) > 1:
            bad_subcats.add(subcat)

    print(f"Total subcategories: {len(subcat_to_prods)}, needing image refresh: {len(bad_subcats)}")

    # Refresh images for all bad_subcats
    refreshed = 0
    for idx, subcat in enumerate(sorted(bad_subcats), start=1):
        noun, wiki_q = spec_map.get(subcat, (subcat, subcat))
        urls = fetch_best_images(subcat, noun, wiki_q, limit=6)
        if urls:
            for p_idx, p in enumerate(subcat_to_prods[subcat]):
                chosen = urls[p_idx % len(urls)]
                p["image_url"] = chosen
                p["images"] = [chosen]
            refreshed += 1
        print(f"[{idx}/{len(bad_subcats)}] {subcat}: {len(urls)} verified imgs")
        time.sleep(0.25)

        if idx % 25 == 0:
            with open(CATALOG_PATH, "w", encoding="utf-8") as f:
                json.dump({"count": len(products), "products": products}, f, indent=2, ensure_ascii=False)

    with open(CATALOG_PATH, "w", encoding="utf-8") as f:
        json.dump({"count": len(products), "products": products}, f, indent=2, ensure_ascii=False)
    print(f"Updated catalog JSON ({refreshed}/{len(bad_subcats)} subcategories refreshed, MRP removed from all {len(products)} products).")

    # Update PostgreSQL: Categories + Products + Meilisearch
    from sqlalchemy.orm.attributes import flag_modified

    from app.db.session import SessionLocal
    from app.models import Category, Product
    from app.search import search_sync

    db = SessionLocal()
    try:
        # 1. Category images
        for cid, q in CATEGORY_IMAGE_QUERIES.items():
            cat = db.query(Category).filter(Category.id == cid).first()
            if cat:
                c_urls = fetch_best_images(cat.name, cat.name, q, limit=2)
                if c_urls:
                    cat.image_url = c_urls[0]
                    print(f"Category {cid} ({cat.name}) -> {c_urls[0]}")

        # 2. Products in DB (image_url, images, remove specifications['mrp'])
        sku_map = {p["sku"]: p for p in products}
        db_prods = db.query(Product).filter(Product.sku.like("MH-IN-%")).all()
        updated_ids: List[int] = []
        for dp in db_prods:
            item = sku_map.get(dp.sku)
            if not item:
                continue
            dp.image_url = item["image_url"]
            dp.images = item["images"]
            specs = dict(dp.specifications or {})
            if "mrp" in specs:
                specs.pop("mrp", None)
                dp.specifications = specs
                flag_modified(dp, "specifications")
            updated_ids.append(dp.id)

        db.commit()
        print(f"PostgreSQL updated: {len(updated_ids)} products (MRP removed + images updated).")

        # 3. Re-sync Meilisearch
        if updated_ids:
            sync_res = search_sync.sync_products_to_meilisearch(db, updated_ids)
            print(f"Meilisearch sync: {sync_res}")
    finally:
        db.close()


if __name__ == "__main__":
    main()
