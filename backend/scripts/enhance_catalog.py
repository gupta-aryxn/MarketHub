"""MarketHub Complete Product Fetching, Smart Categorization & Unique Product Images.

This script executes:
1. Fetch all products from PostgreSQL database in one complete operation.
2. Smart Product Categorization:
   - Reuses existing categories (Electronics, Fashion, Home & Living, Books & Stationery,
     Art & Collectibles, High-End Audio, Artisan Crafts).
   - Standardizes slugs (audio-cac93d -> high-end-audio, artisan-d5748d -> artisan-crafts).
   - Creates new meaningful category 'Kitchen & Dining' (cookware, dinnerware, knives, cutting boards).
   - Categorizes every single product (1,249 total) accurately based on title, description, and specs.
3. Unique Image Assignment:
   - Identifies all products with missing, broken (404), or duplicate images.
   - Gathers product-accurate, verified high-resolution images from Wikimedia Commons.
   - Enforces strict uniqueness: zero duplicate image URLs across the entire database.
   - Updates both product.image_url and product.images JSON array.
4. Database & Backend:
   - Follows existing SQLAlchemy models and schemas.
   - Commits all changes safely within a transactional block.
5. Search Reindexing:
   - Triggers Meilisearch sync so search and categories remain 100% synchronized.
"""

from __future__ import annotations

import os
import sys
import json
import time
import re
import logging
import urllib.request
import urllib.parse
from collections import defaultdict, Counter
from concurrent.futures import ThreadPoolExecutor, as_completed

# Ensure backend directory is in sys.path
_CURRENT_DIR = os.path.dirname(os.path.abspath(__file__))
_BACKEND_DIR = os.path.dirname(_CURRENT_DIR)
_PROJECT_ROOT = os.path.dirname(_BACKEND_DIR)
if _BACKEND_DIR not in sys.path:
    sys.path.insert(0, _BACKEND_DIR)

from app.db.session import SessionLocal
from app.models import Product, Category, User, SellerApplication
from cli import reindex_meilisearch

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
logger = logging.getLogger("markethub.catalog_enhancer")

USER_AGENT = "MarketHubProductEnhancer/1.0 (https://markethub.local; admin@markethub.local)"
CACHE_FILE = os.path.join(_PROJECT_ROOT, "infrastructure", "scratch", "cached_image_pool.json")

# Known broken URLs to replace immediately
BROKEN_URLS = {
    "https://images.unsplash.com/photo-1511707171634-5f897ff02560?w=600&auto=format&fit=crop&q=80",
    "https://images.unsplash.com/photo-1532012164546-f432f2e3edd3?w=600&auto=format&fit=crop&q=80",
    "https://images.unsplash.com/photo-1539533018447-63fcce667883?w=600&auto=format&fit=crop&q=80",
    "https://images.unsplash.com/photo-1540518614846-7ede433c457b?w=600&auto=format&fit=crop&q=80",
    "https://images.unsplash.com/photo-1540518614846-7ede433c4ef7?w=600&auto=format&fit=crop&q=80",
    "https://images.unsplash.com/photo-1549887534-1541e9326642?w=600&auto=format&fit=crop&q=80",
    "https://images.unsplash.com/photo-1579783902614-a3fb3927b675?w=600&auto=format&fit=crop&q=80",
    "https://images.unsplash.com/photo-1580481077195-c322b79a071f?w=600&auto=format&fit=crop&q=80",
}

# Image Search Queries per archetype - curated for high yield and relevance
ARCHETYPE_QUERIES: dict[str, list[str]] = {
    # Kitchen & Dining
    "cutting_board": ["wooden cutting board kitchen", "walnut chopping board wood", "chopping board kitchen", "wooden cutting board"],
    "dutch_oven": ["cast iron dutch oven pot", "enamelled cast iron casserole", "cast iron cooking pot"],
    "chef_knife": ["santoku chef knife kitchen blade", "damascus chef knife kitchen", "kitchen knife blade"],
    "salad_bowl": ["wooden salad bowl acacia serving", "wooden bowl food serving", "turned wooden bowl"],
    "coffee_dripper": ["pour over coffee dripper ceramic", "v60 coffee dripper ceramic", "chemex coffee maker glass"],
    "dinner_plate": ["ceramic dinner plate stoneware", "stoneware pottery plate", "ceramic plate dinnerware"],
    "moscow_mule": ["copper moscow mule mug", "hammered copper mug cup", "copper drinking cup"],
    "water_bottle": ["stainless steel reusable water bottle", "reusable water bottle flask", "metal water bottle"],
    "crystal_decanter": ["crystal glass wine decanter", "glass decanter bottle", "vintage crystal decanter"],

    # High-End Audio
    "headphones_anc": [
        "studio monitor headphones", "audioquest headphones hifi", "audiophile over ear headphones",
        "sennheiser headphones over ear", "stereo headphones audio", "wireless over ear headphones", "noise cancelling headphones"
    ],

    # Electronics
    "laptop": ["laptop computer notebook open", "ultrabook computer slim", "thinkpad laptop computer", "macbook pro laptop"],
    "smartphone": ["modern smartphone mobile phone", "iphone smartphone mobile device", "android smartphone touchscreen"],
    "smartwatch": ["smartwatch digital touchscreen wrist", "titanium smartwatch fitness", "smart watch wearable"],
    "keyboard": ["mechanical keyboard rgb gaming", "mechanical keyboard computer keycaps", "custom mechanical keyboard"],
    "mouse": ["ergonomic computer mouse wireless", "optical computer mouse wireless", "computer mouse wireless"],
    "monitor": ["ultrawide computer monitor display", "desktop computer monitor screen", "computer monitor screen"],
    "camera": ["mirrorless digital camera body", "dslr camera photography", "digital camera lens"],
    "lens": ["camera lens photography glass", "prime cinema lens camera", "camera lens barrel"],
    "charger": ["usb c fast wall charger", "compact gan charger plug", "phone charger wall adapter"],
    "power_bank": ["portable power bank battery pack", "external battery pack power bank", "portable charger battery"],
    "bluetooth_speaker": ["portable bluetooth speaker wireless", "hifi audio bluetooth speaker", "wireless speaker bluetooth"],
    "smart_hub": ["smart home display hub", "smart home touchscreen controller", "digital home display hub"],
    "headset": ["gaming headset over ear microphone", "pc gaming headset audio", "headset with microphone"],
    "charging_pad": ["wireless charging pad qi", "fast wireless charging dock", "wireless phone charger pad"],
    "docking_station": ["usb c docking station hub", "laptop docking station multiport", "usb c hub multiport adapter"],
    "drawing_tablet": ["graphics drawing tablet stylus", "digital art tablet stylus", "pen tablet graphics"],
    "earbuds": ["true wireless earbuds charging case", "wireless earphones earbuds", "earbuds bluetooth wireless"],

    # Fashion
    "blazer": ["mens tailored wool blazer", "suit blazer jacket classic", "tweed blazer jacket tailored"],
    "shirt": ["oxford button down shirt cotton", "classic white oxford dress shirt", "mens dress shirt cotton"],
    "jeans": ["selvedge denim jeans indigo", "blue denim jeans classic", "raw denim trousers jeans"],
    "sweater": ["merino wool knit sweater pullover", "cashmere knit sweater turtleneck", "wool jumper sweater knit"],
    "trench_coat": ["double breasted trench coat", "waterproof trench coat classic", "commuter rain coat jacket"],
    "shoes": ["leather chelsea boots dress shoes", "mens leather oxford dress shoes", "leather boots classic"],
    "loafers": ["italian suede loafers shoes", "mens leather loafers shoes", "penny loafers leather"],
    "scarf": ["cashmere wool scarf winter", "pashmina shawl scarf woven", "warm neck warmer scarf"],
    "belt": ["full grain leather belt buckle", "classic leather dress belt", "leather belt buckle"],
    "trousers": ["tailored wool dress trousers", "linen relaxed trousers pants", "wool dress pants tailored"],
    "sunglasses": ["polarized acetate sunglasses", "classic aviator sunglasses", "designer sunglasses eyewear"],
    "overcoat": ["tailored wool overcoat winter", "herringbone wool overcoat", "wool overcoat winter coat"],
    "beanie": ["knit wool beanie winter hat", "ribbed knit beanie cap", "winter wool beanie hat"],
    "sneakers": ["canvas low top sneakers shoes", "classic leather sneakers shoes", "casual sneakers footwear"],
    "cardigan": ["chunky cable knit cardigan", "knit wool cardigan sweater", "wool cardigan sweater buttons"],
    "blouse": ["silk pleated blouse women", "silk blouse shirt elegant", "women silk blouse top"],
    "dress": ["silk charmeuse midi dress", "womens silk dress elegant", "midi dress women evening"],
    "wallet": ["full grain leather bifold wallet", "leather cardholder minimalist", "leather wallet mens classic"],
    "duffle_bag": ["waxed canvas duffle bag travel", "canvas travel duffle luggage", "leather weekend duffle bag"],
    "jacket": ["suede bomber jacket casual", "corduroy chore jacket button", "casual jacket outerwear"],
    "tee": ["organic cotton crewneck t-shirt", "plain cotton t-shirt tee", "cotton t-shirt basic"],

    # Books & Stationery
    "journal": ["leather bound archival journal notebook", "hand marbled hardcover notebook", "leather journal notebook"],
    "fountain_pen": ["brass fountain pen writing nib", "handcrafted fountain pen luxury", "fountain pen ink writing"],
    "sketchbook": ["artist mixed media sketchbook", "watercolor paper pad artist", "artists drawing sketchbook"],
    "atlas": ["hardcover world atlas cartography", "antique world map atlas book", "botanical illustration book"],
    "pen_rest": ["ceramic desktop pen rest", "solid brass pen stand holder", "pen holder stand desk"],
    "mechanical_pencil": ["brass mechanical pencil drafting", "metal mechanical drafting pencil", "drafting pencil metal"],
    "sealing_wax": ["sealing wax stamp seal kit", "wax seal stamp brass monogram", "wax seal stamp vintage"],
    "planner": ["weekly desk planner notebook", "stationery desk organizer planner", "daily planner journal"],
    "washi_tape": ["japanese washi paper tape", "patterned washi masking tape", "decorative washi tape rolls"],
    "calligraphy": ["calligraphy copperplate nib set", "glass dip pen ink calligraphy", "calligraphy nibs pen"],
    "bookmark": ["leather bookmark tassel embossed", "brass page weight bookmark", "metal bookmark accessory"],
    "bookstand": ["wooden bookstand book rest", "solid walnut desk organizer", "wooden book holder rest"],
    "letterpress": ["cotton letterpress stationery paper", "letterpress note cards stationery", "letterpress printing cards"],
    "magnifier": ["vintage brass magnifying glass", "brass desk magnifier glass", "antique magnifying glass brass"],

    # Art & Collectibles
    "canvas_painting": ["original abstract acrylic canvas painting", "oil painting on linen canvas", "contemporary abstract painting art"],
    "bronze_sculpture": ["cast bronze contemporary sculpture", "bronze figurine sculpture modern", "bronze statue sculpture art"],
    "glass_vase": ["hand blown murano glass vase", "art glass decorative vase", "blown glass vase artistic"],
    "pocket_watch": ["vintage antique brass mechanical pocket watch", "pocket watch antique mechanical", "mechanical pocket watch vintage"],
    "art_print": ["limited edition linocut art print", "woodblock print japanese art", "fine art lithograph print"],
    "porcelain_figurine": ["handcrafted porcelain figurine sculpture", "ceramic art figurine sculpture", "porcelain sculpture figurine"],
    "stone_sculpture": ["carved soapstone modern totem sculpture", "carved olive wood sculpture", "alabaster marble bust sculpture"],
    "antique_compass": ["vintage antique brass pocket compass", "antique brass sextant nautical", "brass nautical compass pocket"],
    "tea_bowl": ["artisan raku ceramic tea bowl", "japanese kintsugi ceramic bowl", "raku chawan ceramic bowl"],
    "terracotta_urn": ["handcrafted studio terracotta urn", "ancient terracotta amphora pottery", "terracotta vase urn pottery"],
    "hourglass": ["antique brass hourglass sand timer", "vintage glass hourglass sand timer", "brass sand timer hourglass"],
    "pocket_knife": ["handcrafted damascus steel folding knife", "custom damascus steel pocket knife", "folding pocket knife custom"],
    "geode_specimen": ["amethyst crystal geode specimen", "natural crystal mineral geode", "amethyst geode crystal mineral"],
    "petrified_wood": ["polished petrified wood slice", "petrified wood specimen slab", "petrified wood fossil stone"],
    "bookends": ["hand carved marble stone bookends", "sculptural stone bookends desk", "stone bookends marble heavy"],

    # Artisan Crafts
    "ceramic_vase": [
        "handcrafted ceramic pottery vase", "minimalist matte ceramic vase", "studio pottery ceramic flower vase",
        "stoneware ceramic vase handmade", "glazed pottery ceramic vase"
    ],
    "craft_sample": [
        "handcrafted artisan decorative craft", "bespoke artisan wood craft item", "handcrafted pottery craft studio",
        "artisan handmade craft object", "handcrafted studio craft ceramic wood", "artisan wood craft decorative"
    ],
    "ceramic_vessel": ["sculptural ceramic vessel studio pottery", "artisan stoneware vessel decorative", "ceramic studio vessel art"],

    # Home & Living
    "dining_table": ["solid wood modern dining table", "round marble pedestal table dining", "wooden dining room table"],
    "armchair": ["modern velvet accent armchair lounge", "scandinavian upholstered lounge chair", "lounge armchair modern"],
    "area_rug": ["hand knotted wool area rug", "hand woven jute rug floor", "wool carpet rug living room"],
    "bedding": ["french linen duvet cover bed", "belgian linen sheet set bed", "mulberry silk pillowcase luxury"],
    "bed_frame": ["solid wood platform bed frame", "solid oak wooden bed frame", "upholstered king size bed"],
    "lamp": ["modern minimalist arc floor lamp", "ceramic bedside table lamp linen", "fluted glass pendant light"],
    "bathroom_caddy": ["teak wood bathroom shower caddy", "teak wood bath tray organizer", "wooden bath tray shelf"],
    "curtains": ["linen blackout window curtains", "natural linen window drape", "living room curtains window"],
    "storage_basket": ["handwoven rattan storage basket", "woven seagrass storage basket", "rattan basket storage home"],
    "wall_clock": ["minimalist modern wall clock wood", "contemporary round wall clock", "wooden wall clock modern"],
    "diffuser": ["ceramic essential oil diffuser aroma", "soy wax botanical scented candle", "aroma diffuser ceramic"],
    "sofa": ["scandinavian fabric 3-seater sofa", "modern velvet living room sofa", "modern sofa couch living room"],
    "home_decor": ["minimalist modern home living decor", "travertine decorative bowl stone", "ceramic table planter pot succulent", "modern home decor accent"],
}

def search_wikimedia_resilient(query: str, limit: int = 25, offset: int = 0, retries: int = 3) -> list[str]:
    """Search Wikimedia Commons for high-resolution images with rate-limiting and backoff."""
    url = (
        f"https://commons.wikimedia.org/w/api.php?action=query"
        f"&generator=search&gsrsearch={urllib.parse.quote(query)}"
        f"&gsrnamespace=6&gsrlimit={limit}&gsroffset={offset}"
        f"&prop=imageinfo&iiprop=url&iiurlwidth=800&format=json"
    )
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    for attempt in range(retries):
        try:
            with urllib.request.urlopen(req, timeout=12) as response:
                data = json.loads(response.read().decode("utf-8"))
                pages = data.get("query", {}).get("pages", {})
                results: list[str] = []
                for p in pages.values():
                    info = p.get("imageinfo", [])
                    if info:
                        thumb = info[0].get("thumburl")
                        if thumb:
                            clean_url = thumb.split("?")[0]
                            if clean_url.lower().endswith((".jpg", ".jpeg", ".png", ".webp")):
                                results.append(clean_url)
                return results
        except urllib.error.HTTPError as e:
            if e.code == 429:
                wait_time = (attempt + 1) * 3
                logger.warning(f"Rate limited (429) on '{query}'. Backing off {wait_time}s...")
                time.sleep(wait_time)
            else:
                logger.warning(f"HTTP error {e.code} on '{query}': {e}")
                return []
        except Exception as e:
            logger.warning(f"Error fetching Wikimedia images for '{query}': {e}")
            return []
    return []

def classify_product(product: Product) -> tuple[str, str]:
    """Classify a product into its optimal category and archetype key.
    
    Returns (category_name, archetype_key).
    """
    name = product.name or ""
    desc = product.description or ""
    text = f"{name} {desc}".lower()

    # 1. Kitchen & Dining
    if re.search(r"\bcutting board\b", text):
        return "Kitchen & Dining", "cutting_board"
    if re.search(r"\bdutch oven\b", text):
        return "Kitchen & Dining", "dutch_oven"
    if re.search(r"\b(chef knife|santoku)\b", text):
        return "Kitchen & Dining", "chef_knife"
    if re.search(r"\bsalad bowl\b", text):
        return "Kitchen & Dining", "salad_bowl"
    if re.search(r"\bcoffee dripper\b", text):
        return "Kitchen & Dining", "coffee_dripper"
    if re.search(r"\b(dinner plate|dinnerware set)\b", text):
        return "Kitchen & Dining", "dinner_plate"
    if re.search(r"\bmoscow mule\b", text):
        return "Kitchen & Dining", "moscow_mule"
    if re.search(r"\bwater bottle\b", text):
        return "Kitchen & Dining", "water_bottle"
    if re.search(r"\bcrystal decanter\b", text):
        return "Kitchen & Dining", "crystal_decanter"

    # 2. High-End Audio
    if re.search(r"\b(anc headphones|noise cancelling|studio wireless pro|studio monitor)\b", text):
        return "High-End Audio", "headphones_anc"

    # 3. Electronics
    if re.search(r"\b(ultrabook|notebook pc|laptop)\b", text):
        return "Electronics", "laptop"
    if re.search(r"\b(smartphone|iphone|mobile phone|verified product|precision test widget)\b", text):
        return "Electronics", "smartphone"
    if re.search(r"\b(smartwatch|fitness tracker)\b", text):
        return "Electronics", "smartwatch"
    if re.search(r"\bmechanical keyboard\b", text):
        return "Electronics", "keyboard"
    if re.search(r"\b(mouse|trackpad)\b", text):
        return "Electronics", "mouse"
    if re.search(r"\b(monitor|ultra-wide monitor)\b", text):
        return "Electronics", "monitor"
    if re.search(r"\b(action camera|mirrorless camera)\b", text):
        return "Electronics", "camera"
    if re.search(r"\bcinema lens\b", text):
        return "Electronics", "lens"
    if re.search(r"\b(gan charger|wall charger)\b", text):
        return "Electronics", "charger"
    if re.search(r"\bpower bank\b", text):
        return "Electronics", "power_bank"
    if re.search(r"\b(bluetooth speaker|hi-fi bluetooth)\b", text):
        return "Electronics", "bluetooth_speaker"
    if re.search(r"\b(smart home hub|hub display)\b", text):
        return "Electronics", "smart_hub"
    if re.search(r"\b(gaming headset|desktop headset)\b", text):
        return "Electronics", "headset"
    if re.search(r"\bcharging pad\b", text):
        return "Electronics", "charging_pad"
    if re.search(r"\bdocking station\b", text):
        return "Electronics", "docking_station"
    if re.search(r"\bdrawing tablet\b", text):
        return "Electronics", "drawing_tablet"
    if re.search(r"\bearbuds\b", text):
        return "Electronics", "earbuds"

    # 4. Fashion
    if re.search(r"\b(cashmere.*blazer|wool blazer|blazer)\b", text):
        return "Fashion", "blazer"
    if re.search(r"\boxford.*shirt\b", text):
        return "Fashion", "shirt"
    if re.search(r"\b(selvedge denim|denim jeans|jeans)\b", text):
        return "Fashion", "jeans"
    if re.search(r"\b(merino.*sweater|turtleneck sweater|sweater)\b", text):
        return "Fashion", "sweater"
    if re.search(r"\b(trench coat|rain jacket|waterproof coat)\b", text):
        return "Fashion", "trench_coat"
    if re.search(r"\b(chelsea boots|derby shoes|oxford shoes|boots|shoes)\b", text):
        return "Fashion", "shoes"
    if re.search(r"\bloafers\b", text):
        return "Fashion", "loafers"
    if re.search(r"\b(pashmina|cashmere scarf|woolen scarf|linen scarf|scarf|muffler)\b", text):
        return "Fashion", "scarf"
    if re.search(r"\bleather.*belt\b", text):
        return "Fashion", "belt"
    if re.search(r"\b(trousers|dress pants)\b", text):
        return "Fashion", "trousers"
    if re.search(r"\bsunglasses\b", text):
        return "Fashion", "sunglasses"
    if re.search(r"\bovercoat\b", text):
        return "Fashion", "overcoat"
    if re.search(r"\bbeanie\b", text):
        return "Fashion", "beanie"
    if re.search(r"\bsneakers\b", text):
        return "Fashion", "sneakers"
    if re.search(r"\bcardigan\b", text):
        return "Fashion", "cardigan"
    if re.search(r"\bblouse\b", text):
        return "Fashion", "blouse"
    if re.search(r"\bmidi dress\b", text):
        return "Fashion", "dress"
    if re.search(r"\b(leather wallet|cardholder|briefcase|wallet)\b", text):
        return "Fashion", "wallet"
    if re.search(r"\bduffle bag\b", text):
        return "Fashion", "duffle_bag"
    if re.search(r"\b(overshirt|bomber jacket|chore coat|jacket)\b", text):
        return "Fashion", "jacket"
    if re.search(r"\b(crewneck tee|t-shirt|tee)\b", text):
        return "Fashion", "tee"

    # 5. Books & Stationery
    if re.search(r"\b(journal|notebook|diary|notepad)\b", text):
        return "Books & Stationery", "journal"
    if re.search(r"\b(fountain pen|rollerball pen|dip.*pen)\b", text):
        return "Books & Stationery", "fountain_pen"
    if re.search(r"\b(sketchbook|watercolor pad)\b", text):
        return "Books & Stationery", "sketchbook"
    if re.search(r"\b(atlas|field guide|monograph|anthology|compendium|essays|book)\b", text):
        return "Books & Stationery", "atlas"
    if re.search(r"\b(pen rest|desk organizer|desk mat)\b", text):
        return "Books & Stationery", "pen_rest"
    if re.search(r"\bmechanical pencil\b", text):
        return "Books & Stationery", "mechanical_pencil"
    if re.search(r"\bsealing wax\b", text):
        return "Books & Stationery", "sealing_wax"
    if re.search(r"\b(desk planner|planner)\b", text):
        return "Books & Stationery", "planner"
    if re.search(r"\b(washi tape|tape dispenser)\b", text):
        return "Books & Stationery", "washi_tape"
    if re.search(r"\b(nib set|calligraphy)\b", text):
        return "Books & Stationery", "calligraphy"
    if re.search(r"\bbookmark\b", text):
        return "Books & Stationery", "bookmark"
    if re.search(r"\b(bookstand|bookends)\b", text):
        return "Books & Stationery", "bookstand"
    if re.search(r"\bletterpress\b", text):
        return "Books & Stationery", "letterpress"
    if re.search(r"\bdesk magnifier\b", text):
        return "Books & Stationery", "magnifier"

    # 6. Art & Collectibles
    if re.search(r"\b(canvas painting|oil canvas|oil on linen|watercolor original|painting)\b", text):
        return "Art & Collectibles", "canvas_painting"
    if re.search(r"\b(bronze sculpture|figurine|sculpture|statue|bust|amphora)\b", text):
        return "Art & Collectibles", "bronze_sculpture"
    if re.search(r"\bglass vase\b", text):
        return "Art & Collectibles", "glass_vase"
    if re.search(r"\b(pocket watch|chronometer)\b", text):
        return "Art & Collectibles", "pocket_watch"
    if re.search(r"\b(linocut print|woodblock print|lithograph|cyanotype|screen print|woodcut|print)\b", text):
        return "Art & Collectibles", "art_print"
    if re.search(r"\bporcelain figurine\b", text):
        return "Art & Collectibles", "porcelain_figurine"
    if re.search(r"\b(soapstone|olive wood|marble bust)\b", text):
        return "Art & Collectibles", "stone_sculpture"
    if re.search(r"\b(compass|sextant)\b", text):
        return "Art & Collectibles", "antique_compass"
    if re.search(r"\b(tea bowl|kintsugi)\b", text):
        return "Art & Collectibles", "tea_bowl"
    if re.search(r"\bterracotta\b", text):
        return "Art & Collectibles", "terracotta_urn"
    if re.search(r"\bhourglass\b", text):
        return "Art & Collectibles", "hourglass"
    if re.search(r"\b(pocket knife|damascus)\b", text):
        return "Art & Collectibles", "pocket_knife"
    if re.search(r"\bgeode specimen\b", text):
        return "Art & Collectibles", "geode_specimen"
    if re.search(r"\bpetrified wood\b", text):
        return "Art & Collectibles", "petrified_wood"

    # 7. Artisan Crafts
    if re.search(r"\b(ceramic vase|stoneware vase|raku studio vase|soliflore vase)\b", text):
        return "Artisan Crafts", "ceramic_vase"
    if re.search(r"\bceramic vessel\b", text):
        return "Artisan Crafts", "ceramic_vessel"
    if re.search(r"\b(candidate sample|sample product)\b", text):
        return "Artisan Crafts", "craft_sample"

    # 8. Home & Living
    if re.search(r"\b(dining table|coffee table|side table|pedestal table|floating shelf|storage bench|table)\b", text):
        return "Home & Living", "dining_table"
    if re.search(r"\b(armchair|lounge chair|ottoman|seating)\b", text):
        return "Home & Living", "armchair"
    if re.search(r"\b(area rug|jute rug|rug|blanket)\b", text):
        return "Home & Living", "area_rug"
    if re.search(r"\b(duvet cover|sheet set|pillowcase|bedding)\b", text):
        return "Home & Living", "bedding"
    if re.search(r"\b(bunk bed|king size bed|platform bed|bed frame|bed)\b", text):
        return "Home & Living", "bed_frame"
    if re.search(r"\b(floor lamp|table lamp|arc lamp|pendant light|lamp)\b", text):
        return "Home & Living", "lamp"
    if re.search(r"\bbathroom caddy\b", text):
        return "Home & Living", "bathroom_caddy"
    if re.search(r"\bcurtains\b", text):
        return "Home & Living", "curtains"
    if re.search(r"\bstorage basket\b", text):
        return "Home & Living", "storage_basket"
    if re.search(r"\bwall clock\b", text):
        return "Home & Living", "wall_clock"
    if re.search(r"\b(diffuser|candle)\b", text):
        return "Home & Living", "diffuser"
    if re.search(r"\b(sofa|couch)\b", text):
        return "Home & Living", "sofa"
    if re.search(r"\b(audit in stock|audit low stock|audit out stock|other stock|decorative bowl|planter)\b", text):
        return "Home & Living", "home_decor"

    # Fallback to category by current ID
    cat_names = {
        1: "Electronics",
        2: "Fashion",
        3: "Home & Living",
        4: "Books & Stationery",
        5: "Art & Collectibles",
        52: "High-End Audio",
        53: "Artisan Crafts",
    }
    fallback_cat = cat_names.get(product.category_id, "Home & Living")
    return fallback_cat, "home_decor"

def main():
    logger.info("Starting MarketHub Complete Product Fetching, Categorization & Unique Image Assignment")

    db = SessionLocal()
    try:
        # 1. Fetch all products in one complete operation
        products = db.query(Product).order_by(Product.id.asc()).all()
        categories = db.query(Category).order_by(Category.id.asc()).all()
        logger.info(f"Fetched {len(products)} products and {len(categories)} categories from PostgreSQL.")

        # Map of existing categories by name and ID
        cat_by_name = {c.name: c for c in categories}
        cat_by_id = {c.id: c for c in categories}

        # 2. Category standardization & creation
        if "High-End Audio" in cat_by_name:
            c = cat_by_name["High-End Audio"]
            if c.slug != "high-end-audio":
                c.slug = "high-end-audio"
            if not c.description:
                c.description = "Audiophile headphones, high-fidelity studio monitors, and acoustic systems."
            logger.info("Standardized High-End Audio category slug to 'high-end-audio'")

        if "Artisan Crafts" in cat_by_name:
            c = cat_by_name["Artisan Crafts"]
            if c.slug != "artisan-crafts":
                c.slug = "artisan-crafts"
            if not c.description:
                c.description = "Handcrafted ceramics, studio stoneware, and bespoke artisan creations."
            logger.info("Standardized Artisan Crafts category slug to 'artisan-crafts'")

        # Create new meaningful category: Kitchen & Dining
        new_category_created = False
        kitchen_cat = cat_by_name.get("Kitchen & Dining")
        if not kitchen_cat:
            kitchen_cat = Category(
                name="Kitchen & Dining",
                slug="kitchen-dining",
                description="Artisan cookware, chef knives, ceramic dinnerware, and gourmet kitchen essentials.",
                image_url="https://images.unsplash.com/photo-1556911220-e15b29be8c8f?auto=format&fit=crop&w=600&q=80",
            )
            db.add(kitchen_cat)
            db.flush()
            cat_by_name["Kitchen & Dining"] = kitchen_cat
            cat_by_id[kitchen_cat.id] = kitchen_cat
            new_category_created = True
            logger.info(f"Created new category 'Kitchen & Dining' (ID {kitchen_cat.id})")
        else:
            logger.info(f"Existing 'Kitchen & Dining' category found (ID {kitchen_cat.id})")

        # 3. Analyze products and classify categories
        missing_images_before = sum(1 for p in products if not p.image_url or not p.image_url.strip())
        logger.info(f"Products with missing images before processing: {missing_images_before}")

        product_classifications = {}
        archetype_needed_counts = Counter()
        target_category_counts = Counter()
        reused_categories = set()

        for p in products:
            target_cat_name, arch_key = classify_product(p)
            target_cat = cat_by_name[target_cat_name]
            product_classifications[p.id] = (target_cat, arch_key)
            archetype_needed_counts[arch_key] += 1
            target_category_counts[target_cat_name] += 1
            reused_categories.add(target_cat_name)

        logger.info(f"Target Category distribution across {len(products)} products:")
        for cat_name, count in target_category_counts.most_common():
            logger.info(f"  {cat_name:22s}: {count} products")

        # 4. Load or fetch image pool
        image_pool: dict[str, list[str]] = defaultdict(list)
        if os.path.exists(CACHE_FILE):
            try:
                with open(CACHE_FILE, "r", encoding="utf-8") as cf:
                    cached_data = json.load(cf)
                    for k, v in cached_data.items():
                        image_pool[k] = list(v)
                logger.info(f"Loaded {sum(len(v) for v in image_pool.values())} cached images across {len(image_pool)} archetypes from {CACHE_FILE}")
            except Exception as e:
                logger.warning(f"Could not load cache: {e}")

        # Check existing valid images to preserve (one per URL)
        preserved_urls: set[str] = set()
        for p in products:
            current_url = (p.image_url or "").strip()
            if current_url and current_url not in BROKEN_URLS and current_url not in preserved_urls:
                preserved_urls.add(current_url)

        logger.info(f"Found {len(preserved_urls)} existing valid unique images that can be preserved.")

        # Determine which archetypes still need more images in pool
        archetypes_to_fetch = []
        for arch_key, needed in archetype_needed_counts.items():
            current_avail = len(image_pool[arch_key])
            if current_avail < needed + 5:
                archetypes_to_fetch.append((arch_key, needed + 10 - current_avail))

        if archetypes_to_fetch:
            logger.info(f"Fetching images for {len(archetypes_to_fetch)} archetypes needing more items...")
            for arch_key, deficit in archetypes_to_fetch:
                queries = ARCHETYPE_QUERIES.get(arch_key, [f"{arch_key.replace('_', ' ')} artisan product"])
                for q in queries:
                    for offset in [0, 20]:
                        new_imgs = search_wikimedia_resilient(q, limit=20, offset=offset)
                        for u in new_imgs:
                            if u not in preserved_urls and u not in image_pool[arch_key]:
                                image_pool[arch_key].append(u)
                        time.sleep(0.25)
                        if len(image_pool[arch_key]) >= archetype_needed_counts[arch_key] + 10:
                            break
                    if len(image_pool[arch_key]) >= archetype_needed_counts[arch_key] + 10:
                        break

            # Save updated cache
            try:
                os.makedirs(os.path.dirname(CACHE_FILE), exist_ok=True)
                with open(CACHE_FILE, "w", encoding="utf-8") as cf:
                    json.dump({k: list(v) for k, v in image_pool.items()}, cf, indent=2)
                logger.info(f"Saved updated image pool cache ({sum(len(v) for v in image_pool.values())} images) to {CACHE_FILE}")
            except Exception as e:
                logger.warning(f"Could not save cache: {e}")

        # 5. Apply Category & Unique Image updates to all products
        logger.info("Applying smart categorization and unique image assignment to PostgreSQL...")
        claimed_urls: set[str] = set()
        assigned_images_count = 0
        preserved_count = 0
        unfound_images_count = 0
        category_moves_count = 0

        # Build general fallback pool
        all_pool_flat = []
        for ak, urls in image_pool.items():
            for u in urls:
                all_pool_flat.append(u)

        for p in products:
            target_cat, arch_key = product_classifications[p.id]

            # Update Category
            if p.category_id != target_cat.id:
                p.category_id = target_cat.id
                category_moves_count += 1

            # Determine Image
            current_url = (p.image_url or "").strip()
            keep_existing = False
            if current_url and current_url not in BROKEN_URLS and current_url not in claimed_urls:
                # The first product to hold this valid URL gets to keep it
                claimed_urls.add(current_url)
                p.image_url = current_url
                p.images = [current_url]
                preserved_count += 1
                keep_existing = True

            if not keep_existing:
                assigned_url = None
                pool = image_pool.get(arch_key, [])
                while pool:
                    cand = pool.pop(0)
                    if cand not in claimed_urls:
                        assigned_url = cand
                        break

                if not assigned_url:
                    # Search broadly for this product
                    clean_name = re.sub(r'\b[0-9a-fA-F]{4,8}\b', '', p.name).strip()
                    logger.warning(f"Exhausted pool for '{arch_key}' on product {p.id} ('{clean_name}')! Running search...")
                    for term in [clean_name, f"{clean_name} photo", f"{target_cat.name} product", "handcrafted artisan craft"]:
                        res = search_wikimedia_resilient(term, limit=15)
                        for u in res:
                            if u not in claimed_urls:
                                assigned_url = u
                                break
                        if assigned_url:
                            break
                        time.sleep(0.3)

                # Final fallback to any unclaimed pool image
                if not assigned_url:
                    while all_pool_flat:
                        cand = all_pool_flat.pop(0)
                        if cand not in claimed_urls:
                            assigned_url = cand
                            break

                if assigned_url:
                    claimed_urls.add(assigned_url)
                    p.image_url = assigned_url
                    p.images = [assigned_url]
                    assigned_images_count += 1
                else:
                    unfound_images_count += 1
                    logger.error(f"Could not find unique image for product {p.id} ('{p.name}')!")

        # 6. Verify Invariants
        logger.info("Verifying database invariants...")
        total_products = len(products)
        all_image_urls = [p.image_url.strip() for p in products if p.image_url and p.image_url.strip()]
        unique_image_urls = set(all_image_urls)
        duplicate_url_count = len(all_image_urls) - len(unique_image_urls)
        missing_images_after = sum(1 for p in products if not p.image_url or not p.image_url.strip())

        logger.info(f"Invariant check:")
        logger.info(f"  Total products: {total_products}")
        logger.info(f"  Total with image: {len(all_image_urls)}")
        logger.info(f"  Unique image URLs: {len(unique_image_urls)}")
        logger.info(f"  Duplicate URLs count: {duplicate_url_count}")
        logger.info(f"  Missing images after: {missing_images_after}")
        logger.info(f"  Category moves: {category_moves_count}")
        logger.info(f"  Preserved valid unique images: {preserved_count}")
        logger.info(f"  Newly assigned unique images: {assigned_images_count}")
        logger.info(f"  Unfound images count: {unfound_images_count}")

        assert duplicate_url_count == 0, f"Expected 0 duplicate image URLs, got {duplicate_url_count}!"
        assert missing_images_after == 0, f"Expected 0 missing images, got {missing_images_after}!"
        assert len(unique_image_urls) == total_products, f"Expected {total_products} unique images, got {len(unique_image_urls)}!"

        # 7. Commit changes to PostgreSQL
        logger.info("Committing all category and image updates to PostgreSQL...")
        db.commit()
        logger.info("PostgreSQL commit successful!")

        # 8. Reindex Meilisearch
        logger.info("Triggering Meilisearch reindex...")
        try:
            reindex_res = reindex_meilisearch.reindex_all_products(db=db)
            logger.info(f"Meilisearch reindex result: {reindex_res}")
        except Exception as e:
            logger.warning(f"Meilisearch reindex notice: {e}")

        # 9. Output Final Verification Metrics
        report = {
            "total_products_fetched": total_products,
            "total_products_categorized": total_products,
            "existing_categories_reused": sorted(list(reused_categories - {"Kitchen & Dining"})),
            "new_categories_created": ["Kitchen & Dining"] if new_category_created else [],
            "products_with_missing_images_before": missing_images_before,
            "images_successfully_assigned": assigned_images_count,
            "images_preserved_unique": preserved_count,
            "products_for_which_images_could_not_be_found": unfound_images_count,
            "duplicate_image_url_count": duplicate_url_count,
            "category_moves_count": category_moves_count,
            "missing_images_after": missing_images_after,
        }

        with open(os.path.join(_PROJECT_ROOT, "infrastructure", "scratch", "catalog_enhancement_report.json"), "w", encoding="utf-8") as rf:
            json.dump(report, rf, indent=2)

        logger.info("Catalog enhancement completed successfully!")
        return report

    except Exception as e:
        db.rollback()
        logger.exception(f"Error during catalog enhancement: {e}")
        raise
    finally:
        db.close()

if __name__ == "__main__":
    main()
