"""MarketHub 1,000 Realistic Marketplace Products Seeding Utility.
==============================================================
Populates MarketHub PostgreSQL database with exactly 1,000 unique, realistic
marketplace products distributed across existing approved seller accounts and
valid categories.

Features:
- Generates exactly 1,000 unique products (200 items across all 5 categories).
- Dynamically queries existing approved seller accounts (User.role IN ('SELLER', 'ADMIN')
  and SellerApplication.status == 'APPROVED').
- Distributes products evenly across approved sellers.
- Validates against existing categories (IDs 1-5).
- Enforces unique SKUs (e.g. MKTHUB-ELEC-0001) and realistic names, descriptions,
  prices (₹12.99 - ₹1,999.00), and stock levels (8 - 100).
- Sets is_active=True and moderation_status='APPROVED' for marketplace eligibility.
- Uses high-quality, verified Unsplash image URLs per category.
- Bulk inserts in configurable batches (default: 100) with safe transactional commits.
- Fully idempotent: checks existing SKUs and names to avoid duplicate insertions on reruns.
- Supports dry-run simulation mode (--dry-run).
- Prints comprehensive summary: total inserted, skipped, failed, per category, per seller.
"""

from __future__ import annotations

import argparse
import logging
import os
import sys
from collections import Counter
from decimal import Decimal
from typing import Any

# Ensure backend directory is in sys.path
_BACKEND_DIR = os.path.dirname(os.path.abspath(__file__))
if _BACKEND_DIR not in sys.path:
    sys.path.insert(0, _BACKEND_DIR)

from app.db.session import SessionLocal
from app.models import Product, Category, User, SellerApplication

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
logger = logging.getLogger("markethub.seed_1000")

# Valid Category Definitions
CATEGORIES_CATALOG = [
    {"id": 1, "code": "ELEC", "name": "Electronics"},
    {"id": 2, "code": "FASH", "name": "Fashion"},
    {"id": 3, "code": "HOME", "name": "Home & Living"},
    {"id": 4, "code": "BOOK", "name": "Books & Stationery"},
    {"id": 5, "code": "ART", "name": "Art & Collectibles"},
]

# Archetypes for generating 200 distinct products per category (20 types x 10 variants = 200)
CATEGORY_TEMPLATES: dict[int, dict[str, Any]] = {
    1: {  # Electronics
        "types": [
            ("Pro Laptop", "high-performance laptop notebook equipped with blazing fast processor, vibrant IPS display, extended battery life, and ultra-quiet dual-fan cooling system.", (749.99, 1899.99)),
            ("Slim Ultrabook", "featherlight slim ultrabook computer featuring edge-to-edge OLED screen, all-day 16-hour battery, precision glass trackpad, and rapid charging support.", (699.00, 1499.50)),
            ("Flagship Smartphone", "flagship 5G smartphone mobile phone with pro multi-lens camera array, 120Hz AMOLED display, wireless charging, and ceramic shield protection.", (599.99, 1299.00)),
            ("Compact Mobile Phone", "compact dual-SIM mobile phone engineered for pocket portability with crisp HDR display, robust drop resistance, and dual high-res cameras.", (249.99, 649.99)),
            ("Wireless ANC Headphones", "over-ear wireless noise cancelling headphones featuring studio-grade dynamic drivers, plush memory foam earcups, and 40-hour wireless playtime.", (129.99, 399.99)),
            ("True Wireless Earbuds", "ergonomic true wireless earbuds with active ambient mode, IPX7 sweat resistance, crystal clear microphone array, and pocket wireless charging case.", (49.99, 199.99)),
            ("Smartwatch Ultra", "premium titanium smartwatch featuring continuous heart rate tracking, GPS route tracking, sleep monitoring, and interchangeable quick-release straps.", (179.99, 449.99)),
            ("Mechanical Keyboard", "hot-swappable mechanical gaming keyboard with aircraft-grade aluminum chassis, customizable RGB backlighting, and factory-lubed linear switches.", (79.99, 219.99)),
            ("Ergonomic Wireless Mouse", "precision ergonomic wireless mouse with multi-device Bluetooth pairing, hyper-fast scroll wheel, and silent click acoustic dampening.", (39.99, 119.99)),
            ("4K Ultra-Wide Monitor", "curved 4K ultra-wide desktop monitor featuring factory color calibration, 144Hz refresh rate, USB-C power delivery hub, and anti-glare coating.", (349.99, 899.99)),
            ("Mirrorless Camera", "compact mirrorless camera featuring high-resolution full-frame sensor, 4K 60fps video capture, in-body image stabilization, and dual SD card slots.", (799.00, 1999.00)),
            ("Prime Cinema Lens", "fast aperture prime lens designed for cinematic bokeh, multi-coated glass elements, silent autofocus motor, and weather-sealed metal barrel.", (299.99, 849.00)),
            ("Portable GaN Charger", "ultra-compact 100W GaN wall charger with triple USB-C ports, intelligent power distribution, and universal fast-charging compatibility.", (29.99, 79.99)),
            ("High-Capacity Power Bank", "26800mAh high-capacity portable power bank with airline-approved capacity, 65W laptop delivery, and integrated LED digital power display.", (39.99, 99.99)),
            ("Hi-Fi Bluetooth Speaker", "room-filling portable Hi-Fi Bluetooth speaker featuring dual passive radiators, rich bass depth, IP67 waterproof exterior, and 24-hour battery.", (69.99, 249.99)),
            ("Smart Home Hub Display", "touchscreen smart home hub with integrated voice assistant, zigbee home automation controller, ambient light sensor, and video calling camera.", (89.99, 229.99)),
            ("Gaming Desktop Headset", "immersive surround sound gaming headset with detachable broadcast-grade boom mic, breathable mesh cushions, and low-latency USB connection.", (59.99, 169.99)),
            ("Wireless Charging Pad", "sleek aluminum fast wireless charging pad with non-slip silicone base, smart thermal management, and foreign object safety detection.", (24.99, 69.99)),
            ("USB-C Docking Station", "12-in-1 multi-port USB-C docking station supporting dual 4K displays, gigabit ethernet, SD card reader, and 100W power pass-through.", (79.99, 189.99)),
            ("Digital Drawing Tablet", "precision graphics drawing tablet with battery-free stylus, 8192 pressure levels, tilt recognition, and customizable shortcut express keys.", (99.99, 379.99)),
        ],
        "brands": ["Apex", "Nova", "Vanguard", "Kromium", "Hyperion", "Quantum", "Pulse", "Zenith", "Titan", "Lumina"],
        "adjectives": ["Pro", "Elite", "Ultra", "Max", "Prime", "Studio", "Carbon", "Air", "Precision", "Stealth"],
        "images": [
            "https://images.unsplash.com/photo-1496181133206-80ce9b88a853?w=600&auto=format&fit=crop&q=80",
            "https://images.unsplash.com/photo-1517336714731-489689fd1ca8?w=600&auto=format&fit=crop&q=80",
            "https://images.unsplash.com/photo-1511707171634-5f897ff02560?w=600&auto=format&fit=crop&q=80",
            "https://images.unsplash.com/photo-1598327105666-5b89351aff97?w=600&auto=format&fit=crop&q=80",
            "https://images.unsplash.com/photo-1505740420928-5e560c06d30e?w=600&auto=format&fit=crop&q=80",
            "https://images.unsplash.com/photo-1587829741301-dc798b83add3?w=600&auto=format&fit=crop&q=80",
            "https://images.unsplash.com/photo-1523275335684-37898b6baf30?w=600&auto=format&fit=crop&q=80",
            "https://images.unsplash.com/photo-1526170375885-4d8ecf77b99f?w=600&auto=format&fit=crop&q=80",
            "https://images.unsplash.com/photo-1546868871-7041f2a55e12?w=600&auto=format&fit=crop&q=80",
            "https://images.unsplash.com/photo-1572569511254-d8f925fe2cbb?w=600&auto=format&fit=crop&q=80",
        ],
    },
    2: {  # Fashion
        "types": [
            ("Cashmere Wool Blazer", "tailored single-breasted blazer expertly crafted from luxurious double-faced cashmere wool blend with horn buttons and structured natural shoulders.", (189.99, 449.99)),
            ("Oxford Slim Shirt", "classic button-down Oxford cotton shirt featuring mother-of-pearl buttons, tailored silhouette, and durable breathable weave for all-day comfort.", (49.99, 129.50)),
            ("Selvedge Denim Jeans", "Japanese shuttle-loomed selvedge denim jeans cut in a contemporary tapered fit with copper rivets, raw indigo finish, and custom leather patch.", (89.99, 219.00)),
            ("Merino Turtleneck Sweater", "fine-gauge Australian merino wool turtleneck sweater offering exceptional warmth without bulk, ribbed cuffs, and soft non-itch finish.", (69.99, 179.99)),
            ("Waterproof Trench Coat", "double-breasted commuter trench coat cut from weatherproof cotton gabardine featuring storm flap, belted waist, and horn buckle detailing.", (149.99, 399.99)),
            ("Leather Chelsea Boots", "Goodyear-welted full-grain leather Chelsea boots with elasticated side gussets, stacked leather heel, and non-slip rubber outsole.", (129.99, 329.99)),
            ("Minimalist Leather Sneakers", "handcrafted low-top leather sneakers featuring full leather lining, cushioned cork footbed, and durable Margom vulcanized rubber soles.", (89.99, 229.00)),
            ("Italian Suede Loafers", "luxurious unlined Italian suede penny loafers with hand-stitched apron toe, flexible leather sole, and timeless understated elegance.", (119.99, 289.99)),
            ("Vegetable-Tanned Briefcase", "full-grain vegetable-tanned leather work briefcase with padded laptop sleeve, solid brass hardware, and detachable canvas shoulder strap.", (159.99, 429.99)),
            ("Waxed Canvas Duffle Bag", "rugged 18oz water-resistant waxed canvas weekender duffle bag with bridle leather accents, heavy-duty YKK brass zipper, and travel strap.", (79.99, 199.99)),
            ("Silk Charmeuse Midi Dress", "elegant bias-cut silk charmeuse midi dress featuring delicate cowl neckline, fluid draping silhouette, and lustrous satin sheen.", (129.99, 319.99)),
            ("Linen Resort Trousers", "relaxed wide-leg trousers tailored from 100% natural European linen with drawstring elastic waist, front pleats, and breezy drape.", (59.99, 149.99)),
            ("Chunky Cable-Knit Cardigan", "cozy oversized cable-knit cardigan spun from soft alpaca wool blend with tortoiseshell buttons and deep patch pockets.", (89.99, 229.99)),
            ("Pleated Silk Blouse", "refined pleated silk georgette blouse featuring delicate French cuffs, hidden front placket, and subtle feminine volume.", (79.99, 189.99)),
            ("Titanium Aviator Sunglasses", "classic aviator sunglasses crafted with ultralight Japanese titanium frame, anti-reflective polarized lenses, and 100% UV400 protection.", (69.99, 189.99)),
            ("Handcrafted Leather Belt", "classic 35mm dress belt handcrafted from full-grain bridle leather with burnished beveled edges and satin nickel pin buckle.", (34.99, 89.99)),
            ("Cashmere Fringe Scarf", "generously sized winter scarf woven from 100% pure Mongolian cashmere with hand-twisted tassel fringes and feather-soft handfeel.", (49.99, 139.99)),
            ("Minimalist Leather Cardholder", "slim front-pocket cardholder handcrafted from Italian buttero leather featuring 4 card slots and central cash compartment.", (24.99, 59.99)),
            ("Tailored Wool Overcoat", "classic knee-length double-breasted overcoat tailored from heavy melton wool with viscose lining and deep welt pockets.", (199.99, 499.99)),
            ("Waxed Field Jacket", "timeless utility field jacket crafted from weatherproof waxed cotton with corduroy collar, storm cuffs, and four spacious cargo pockets.", (139.99, 349.99)),
        ],
        "brands": ["Atelier", "Heritage", "Sovereign", "Solstice", "Veritas", "Kashmir", "Savile", "Nordic", "Elysian", "Loom"],
        "adjectives": ["Bespoke", "Classic", "Refined", "Essential", "Signature", "Artisan", "Modern", "Vintage", "Tailored", "Heritage"],
        "images": [
            "https://images.unsplash.com/photo-1489987707025-afc232f7ea0f?w=600&auto=format&fit=crop&q=80",
            "https://images.unsplash.com/photo-1544441893-675973e31985?w=600&auto=format&fit=crop&q=80",
            "https://images.unsplash.com/photo-1521572267360-ee0c2909d518?w=600&auto=format&fit=crop&q=80",
            "https://images.unsplash.com/photo-1515886657613-9f3515b0c78f?w=600&auto=format&fit=crop&q=80",
            "https://images.unsplash.com/photo-1490481651871-ab68de25d43d?w=600&auto=format&fit=crop&q=80",
            "https://images.unsplash.com/photo-1539109136881-3be0616acf4b?w=600&auto=format&fit=crop&q=80",
            "https://images.unsplash.com/photo-1445205170230-053b83016050?w=600&auto=format&fit=crop&q=80",
            "https://images.unsplash.com/photo-1479064555552-3ef4979f8908?w=600&auto=format&fit=crop&q=80",
            "https://images.unsplash.com/photo-1485230895905-ec40ba36b9bc?w=600&auto=format&fit=crop&q=80",
            "https://images.unsplash.com/photo-1509631179647-0177331693ae?w=600&auto=format&fit=crop&q=80",
        ],
    },
    3: {  # Home & Living
        "types": [
            ("Walnut Coffee Table", "mid-century modern coffee table handcrafted from solid American black walnut with gently rounded edges and satin oil-wax finish.", (249.99, 699.99)),
            ("Scandinavian Armchair", "cozy accent armchair upholstered in textured boucle fabric with solid ash wood angled legs and ergonomic deep-seat cushioning.", (199.99, 549.99)),
            ("Belgian Linen Sheet Set", "breathable 4-piece bed sheet set pre-washed for vintage softness from 100% natural Belgian flax linen, getting softer with every wash.", (119.99, 279.99)),
            ("Ceramic Dinnerware Set", "16-piece handcrafted stoneware dinnerware collection featuring organic rippled rims and reactive matte glaze finish for 4 place settings.", (89.99, 229.99)),
            ("Enamelled Cast Iron Dutch Oven", "heavy-gauge cast iron Dutch oven with vibrant porcelain enamel coating, tight-fitting condensation lid, and stainless steel knob.", (79.99, 199.99)),
            ("Damascus Chef Knife", "8-inch professional chef knife forged with 67 layers of Japanese Damascus steel, razor-sharp 15-degree edge, and ergonomic pakkawood handle.", (69.99, 189.99)),
            ("Brushed Brass Arc Lamp", "dramatic architectural floor lamp featuring brushed solid brass stem, heavy white marble base, and adjustable warm ambient dome shade.", (129.99, 349.99)),
            ("Fluted Glass Pendant Light", "contemporary ceiling pendant fixture with hand-blown ribbed fluted glass shade and antique brass mounting canopy hardware.", (49.99, 149.99)),
            ("Hand-Woven Jute Rug", "durable natural fiber area rug hand-braided by skilled artisans from eco-friendly unbleached jute with organic textural appeal.", (89.99, 299.99)),
            ("Solid Teak Floating Shelf", "minimalist wall-mounted floating shelf crafted from reclaimed solid teak wood with concealed heavy-duty steel mounting brackets.", (39.99, 119.99)),
            ("Soy Wax Botanical Candle", "clean-burning hand-poured soy wax scented candle infused with pure essential oils of cedar, vetiver, and amber in reusable ceramic jar.", (18.99, 44.99)),
            ("Travertine Decorative Bowl", "sculptural centerpiece shallow bowl carved from a single block of natural unfilled beige travertine stone with organic pitted texture.", (49.99, 139.99)),
            ("Pour-Over Coffee Dripper", "handcrafted heat-resistant borosilicate glass coffee dripper carafe set with reusable dual-layer stainless steel mesh filter.", (29.99, 74.99)),
            ("Wool Throw Blanket", "thick and cozy waffle-weave throw blanket woven from 100% pure virgin New Zealand wool with hand-knotted fringe edges.", (59.99, 159.99)),
            ("Hand-Thrown Stoneware Vase", "organic bulbous ceramic vase featuring earthy speckled sand glaze and water-tight interior for fresh botanicals or dried grasses.", (34.99, 89.99)),
            ("Oak Wood Storage Bench", "versatile entryway storage bench built from solid white oak with slatted shoe shelf and natural woven rope seat cushion.", (149.99, 379.99)),
            ("Linen Blackout Curtains", "pair of heavy textured blackout curtain panels tailored with Belgian linen blend face fabric and insulating triple-weave liner.", (69.99, 189.99)),
            ("Minimalist Wall Clock", "silent non-ticking 12-inch modern wall clock featuring spun matte aluminum casing, genuine wooden hands, and quartz movement.", (29.99, 79.99)),
            ("Teak Wood Cutting Board", "end-grain butcher block cutting board handcrafted from sustainable teak wood with perimeter juice groove and carved finger grips.", (44.99, 119.99)),
            ("Ceramic Table Planter", "modern cylindrical indoor plant pot with unglazed raw ceramic pedestal base and integrated internal drainage saucer.", (24.99, 64.99)),
        ],
        "brands": ["Nordic", "Haven", "Terracotta", "Arbor", "Loom & Timber", "Earthy", "Oasis", "Hygge", "Artisan", "Ceramica"],
        "adjectives": ["Handcrafted", "Minimalist", "Organic", "Modern", "Artisanal", "Rustic", "Serene", "Timeless", "Natural", "Zen"],
        "images": [
            "https://images.unsplash.com/photo-1513694203232-719a280e022f?w=600&auto=format&fit=crop&q=80",
            "https://images.unsplash.com/photo-1586023492125-27b2c045efd7?w=600&auto=format&fit=crop&q=80",
            "https://images.unsplash.com/photo-1555041469-a586c61ea9bc?w=600&auto=format&fit=crop&q=80",
            "https://images.unsplash.com/photo-1507473885765-e6ed057f782c?w=600&auto=format&fit=crop&q=80",
            "https://images.unsplash.com/photo-1538688525198-9b88f6f53126?w=600&auto=format&fit=crop&q=80",
            "https://images.unsplash.com/photo-1540518614846-7ede433c457b?w=600&auto=format&fit=crop&q=80",
            "https://images.unsplash.com/photo-1616046229478-9901c5536a45?w=600&auto=format&fit=crop&q=80",
            "https://images.unsplash.com/photo-1618221195710-dd6b41faaea6?w=600&auto=format&fit=crop&q=80",
            "https://images.unsplash.com/photo-1513519245088-0e12902e5a38?w=600&auto=format&fit=crop&q=80",
            "https://images.unsplash.com/photo-1616486338812-3dadae4b4ace?w=600&auto=format&fit=crop&q=80",
        ],
    },
    4: {  # Books & Stationery
        "types": [
            ("Leather Bound Journal", "heirloom-quality journal bound in rich distressed saddle leather with 240 pages of bleed-resistant 120gsm cream fountain-pen paper.", (24.99, 64.99)),
            ("Brass Fountain Pen", "precision CNC-machined solid brass fountain pen featuring German iridium medium nib, balanced weight, and refillable ink converter.", (39.99, 119.99)),
            ("Hardcover Dot Grid Notebook", "archival hardcover dot-grid notebook with lay-flat thread binding, expandable inner back pocket, and dual ribbon bookmarks.", (14.99, 34.99)),
            ("Solid Walnut Desk Organizer", "minimalist desk caddy milled from solid American walnut wood with carved slots for fountain pens, smartphone, and stationery notes.", (34.99, 89.99)),
            ("Full-Grain Leather Desk Mat", "spacious executive desk mat handcrafted from supple vegetable-tanned leather that develops a rich natural patina over years of use.", (59.99, 149.99)),
            ("Architectural Monograph Book", "hardcover clothbound art monograph documenting groundbreaking modernist residential architecture with full-color photographic plates.", (39.99, 89.99)),
            ("Coffee Brewing Compendium", "comprehensive hardcover coffee encyclopedia detailing origin sourcing, roasting science, and sensory extraction brewing methods.", (24.99, 54.99)),
            ("Cotton Watercolor Pad", "heavyweight 300gsm cold-pressed 100% cotton watercolor paper block bound on four sides to prevent buckling during wet washes.", (19.99, 49.99)),
            ("Letterpress Stationery Set", "boxed set of 20 hand-printed cotton note cards with gold foil borders and matching self-adhesive peel-and-seal tissue envelopes.", (18.99, 44.99)),
            ("Brass Page Weight Bookmark", "sculptural arched solid brass paperweight clip designed to keep cookbooks and textbooks open completely flat on any surface.", (16.99, 39.99)),
            ("Wax Seal Stamp Kit", "bespoke brass wax seal stamp set featuring wooden handle, melting spoon, and tin of metallic antique gold wax beads.", (22.99, 52.99)),
            ("Calligraphy Dip Pen Set", "classic oblique calligraphy holder turned from curly maple with 6 interchangeable stainless steel nibs and carbon sumi black ink.", (29.99, 69.99)),
            ("Titanium Rollerball Pen", "minimalist titanium EDC rollerball pen with textured grip rings and smooth German ceramic liquid ink cartridge refill.", (34.99, 89.99)),
            ("Japanese Washi Tape Box", "curated collector box of 10 decorative Japanese washi paper tape rolls featuring botanical, geometric, and gold foil motifs.", (12.99, 29.99)),
            ("Minimalist Steel Bookends", "pair of heavy gauge powder-coated laser-cut steel bookends with non-slip cork padding to keep book collections upright.", (24.99, 59.99)),
            ("Typography Design Essays", "hardcover compilation of foundational essays on typography, grids, layout theory, and Swiss graphic design philosophy.", (28.99, 64.99)),
            ("Linen Sketchbook", "hardcover artist sketchbook bound in raw unbleached natural linen containing 160 pages of heavyweight smooth tooth drawing paper.", (16.99, 38.99)),
            ("Wooden Mechanical Pencil", "0.5mm drafting mechanical pencil crafted from natural incense cedar wood with brass push-mechanism and internal lead reservoir.", (14.99, 32.99)),
            ("Glass Dip Ink Pen", "hand-blown spiral fluted crystal glass dip pen with fine pointed tip that holds generous ink for sketching and journaling.", (15.99, 36.99)),
            ("Desktop Brass Tape Dispenser", "heavy solid cast brass desktop tape dispenser with serrated stainless steel cutting blade and non-marring felt base.", (29.99, 74.99)),
        ],
        "brands": ["Monograph", "Scribe", "Bespoke", "Chronicle", "Folio", "Vellum", "Archival", "Quill", "Parchment", "Ex Libris"],
        "adjectives": ["Archival", "Hand-Bound", "Artisan", "Refined", "Classic", "Deluxe", "Vintage", "Minimalist", "Bespoke", "Fine"],
        "images": [
            "https://images.unsplash.com/photo-1512820790803-83ca734da794?w=600&auto=format&fit=crop&q=80",
            "https://images.unsplash.com/photo-1544716278-ca5e3f4abd8c?w=600&auto=format&fit=crop&q=80",
            "https://images.unsplash.com/photo-1456513080510-7bf3a84b82f8?w=600&auto=format&fit=crop&q=80",
            "https://images.unsplash.com/photo-1497633762265-9d179a990aa6?w=600&auto=format&fit=crop&q=80",
            "https://images.unsplash.com/photo-1516962215378-7fa2e137ae93?w=600&auto=format&fit=crop&q=80",
            "https://images.unsplash.com/photo-1589829085413-56de8ae18c73?w=600&auto=format&fit=crop&q=80",
            "https://images.unsplash.com/photo-1544947950-fa07a98d237f?w=600&auto=format&fit=crop&q=80",
            "https://images.unsplash.com/photo-1506880018603-83d5b814b5a6?w=600&auto=format&fit=crop&q=80",
            "https://images.unsplash.com/photo-1476275466078-4007374efbbe?w=600&auto=format&fit=crop&q=80",
            "https://images.unsplash.com/photo-1532012164546-f432f2e3edd3?w=600&auto=format&fit=crop&q=80",
        ],
    },
    5: {  # Art & Collectibles
        "types": [
            ("Textured Abstract Oil Canvas", "original textured abstract oil and mixed media painting on stretched Belgian linen canvas with rich impasto brushwork and signed certificate.", (249.99, 899.99)),
            ("Limited Edition Linocut Print", "hand-pulled original linocut relief print on Japanese mulberry paper, numbered and signed by the printmaker in a limited edition of 50.", (69.99, 219.00)),
            ("Architectural Monochrome Print", "museum-quality archival giclee photographic print capturing brutalist architectural forms on 310gsm rag cotton art paper.", (49.99, 149.99)),
            ("Hand-Thrown Raku Studio Vase", "one-of-a-kind studio pottery vase fired using traditional Japanese Raku methods with metallic crackle glaze and smoky carbon finish.", (79.99, 249.99)),
            ("Kintsugi Ceramic Bowl", "authentic stoneware tea bowl lovingly repaired with traditional Urushi lacquer and genuine 24-karat gold powder dusting.", (89.99, 289.99)),
            ("Cast Bronze Geometric Sculpture", "solid cast bronze tabletop sculpture featuring brutalist geometric angles with hand-rubbed verdigris patina on marble base.", (149.99, 499.99)),
            ("Carved Alabaster Marble Bust", "sculptural modern face bust hand-carved from translucent white Italian alabaster stone with polished and chiseled surfaces.", (119.99, 379.99)),
            ("Vintage Mechanical Chronometer", "fully restored vintage mechanical pocket watch movement encased in polished brass presentation box with exposed balance wheel.", (139.99, 429.99)),
            ("Hand-Blown Crystal Decanter", "mouth-blown crystal spirits decanter crafted by master glassblowers with flame-polished ground stopper and heavy star-cut base.", (89.99, 249.99)),
            ("Polished Petrified Wood Plate", "rare natural fossilized petrified wood slab slice polished to high gloss on face with organic natural bark perimeter edge.", (59.99, 189.99)),
            ("Minimalist Watercolor Original", "intimate atmospheric original watercolor painting on handmade deckle-edge paper mounted in float glass oak wood gallery frame.", (69.99, 199.99)),
            ("Cast Brass Sculptural Figurine", "stylized cast brass figurative sculpture featuring sinuous organic curves and warm satin brushed brass finish.", (74.99, 229.99)),
            ("Handmade Terracotta Amphora", "rustic terracotta display amphora vessel inspired by ancient Mediterranean pottery with twin looped handles and raw matte slip.", (49.99, 139.99)),
            ("Signed Silk Screen Print", "vibrant 4-color hand-pulled silkscreen serigraph on archival Somerset paper featuring bold modernist graphic composition.", (59.99, 179.99)),
            ("Antique Brass Sextant Replica", "solid antiqued brass nautical navigation sextant featuring working optical mirrors, vernier scale, and velvet-lined teak gift box.", (69.99, 189.99)),
            ("Amethyst Crystal Geode Specimen", "natural raw crystal geode cluster with deep purple amethyst points mounted on minimalist custom blackened steel museum stand.", (79.99, 269.99)),
            ("Studio Glass Soliflore Vase", "contemporary hand-blown studio art glass single-stem vase featuring embedded iridescent copper aventurine ribbons.", (44.99, 129.99)),
            ("Woodcut Landscape Artwork", "original two-tone relief woodcut print depicting mist-shrouded mountain pine trees printed on warm cream washi paper.", (54.99, 159.99)),
            ("Sculptural Ceramic Vessel", "asymmetrical hand-built ceramic sculptural vessel featuring raw unglazed stoneware exterior and glossy black glazed interior.", (64.99, 199.99)),
            ("Hand-Carved Stone Bookends", "pair of heavy sculpted bookends carved from natural banded onyx stone showing unique subterranean mineral layers.", (69.99, 189.99)),
        ],
        "brands": ["Gallery", "Studio", "Atelier", "Masterwork", "Heritage", "Sculpt", "Foundry", "Artisan", "Epoch", "Curator"],
        "adjectives": ["Original", "Limited Edition", "Hand-Crafted", "Rare", "Signed", "Archival", "Curated", "Bespoke", "Vintage", "Masterpiece"],
        "images": [
            "https://images.unsplash.com/photo-1514432324607-a09d9b4aefdd?w=600&auto=format&fit=crop&q=80",
            "https://images.unsplash.com/photo-1579783900882-c0d3dad7b119?w=600&auto=format&fit=crop&q=80",
            "https://images.unsplash.com/photo-1578925518470-4def7a0f08bb?w=600&auto=format&fit=crop&q=80",
            "https://images.unsplash.com/photo-1549887534-1541e9326642?w=600&auto=format&fit=crop&q=80",
            "https://images.unsplash.com/photo-1561214115-f2f134cc4912?w=600&auto=format&fit=crop&q=80",
            "https://images.unsplash.com/photo-1513364776144-60967b0f800f?w=600&auto=format&fit=crop&q=80",
            "https://images.unsplash.com/photo-1577083552431-6e5fd01aa342?w=600&auto=format&fit=crop&q=80",
            "https://images.unsplash.com/photo-1582561424760-0321d75e81fa?w=600&auto=format&fit=crop&q=80",
            "https://images.unsplash.com/photo-1579783902614-a3fb3927b675?w=600&auto=format&fit=crop&q=80",
            "https://images.unsplash.com/photo-1579783901586-d88db74b4fe4?w=600&auto=format&fit=crop&q=80",
        ],
    },
}


def load_approved_sellers(db: Any) -> list[dict[str, Any]]:
    """Retrieve all approved boutique merchants eligible to sell products."""
    rows = (
        db.query(User.id, User.name, SellerApplication.shop_name)
        .join(SellerApplication, User.id == SellerApplication.user_id)
        .filter(User.role.in_(["SELLER", "ADMIN"]), SellerApplication.status == "APPROVED")
        .order_by(User.id.asc())
        .distinct()
        .all()
    )
    sellers = [{"id": r[0], "name": r[1], "shop_name": r[2] or f"Shop of {r[1]}"} for r in rows]
    return sellers


def generate_catalog_definitions() -> list[dict[str, Any]]:
    """Generate 1,000 distinct product dictionaries (200 items per category)."""
    catalog: list[dict[str, Any]] = []

    for cat_cfg in CATEGORIES_CATALOG:
        cat_id = cat_cfg["id"]
        cat_code = cat_cfg["code"]
        template = CATEGORY_TEMPLATES.get(cat_id)
        if not template:
            continue

        types = template["types"]          # 20 archetypes
        brands = template["brands"]        # 10 brands
        adjectives = template["adjectives"]# 10 adjectives
        images = template["images"]        # 10 verified URLs

        count = 0
        # 20 types * 10 variants = 200 items
        for t_idx, (t_name, t_desc, (min_p, max_p)) in enumerate(types):
            for v_idx in range(10):
                count += 1
                brand = brands[v_idx % len(brands)]
                adj = adjectives[(t_idx + v_idx) % len(adjectives)]
                name = f"{brand} {adj} {t_name}"
                sku = f"MKTHUB-{cat_code}-{count:04d}"

                price_step = (max_p - min_p) / 9.0
                price = round(Decimal(str(min_p)) + (Decimal(str(v_idx)) * Decimal(str(price_step))), 2)

                # Deterministic varied stock levels between 8 and 100
                stock = 8 + ((t_idx * 7 + v_idx * 11) % 93)

                img = images[(t_idx + v_idx) % len(images)]
                description = f"{adj} {t_name.lower()} by {brand}. Hand-finished {t_desc}"

                catalog.append({
                    "category_id": cat_id,
                    "name": name,
                    "description": description,
                    "price": price,
                    "sku": sku,
                    "image_url": img,
                    "stock_quantity": stock,
                    "is_active": True,
                    "moderation_status": "APPROVED",
                    "moderation_reason": "Marketplace catalog bulk seed approved",
                })

    return catalog


def seed_1000_products(
    batch_size: int = 100,
    dry_run: bool = False,
    limit: int | None = None,
) -> dict[str, Any]:
    """Execute or simulate bulk seeding of 1,000 marketplace products."""
    db = SessionLocal()

    try:
        # 1. Verify categories exist
        db_categories = {c.id: c.name for c in db.query(Category.id, Category.name).all()}
        for cat in CATEGORIES_CATALOG:
            if cat["id"] not in db_categories:
                raise RuntimeError(
                    f"Category ID {cat['id']} ({cat['name']}) is missing from database! "
                    f"Existing categories: {db_categories}"
                )

        # 2. Fetch approved sellers
        approved_sellers = load_approved_sellers(db)
        if not approved_sellers:
            raise RuntimeError(
                "No approved sellers found in database! Products require an approved seller."
            )
        seller_count = len(approved_sellers)
        logger.info("Found %d approved merchant accounts for distribution.", seller_count)

        # 3. Load existing SKUs and names to ensure strict idempotency
        existing_skus = {r[0] for r in db.query(Product.sku).all() if r[0]}
        existing_names = {r[0].strip().lower() for r in db.query(Product.name).all() if r[0]}
        logger.info(
            "Found %d existing products (%d with SKU) in database.",
            len(existing_names),
            len(existing_skus),
        )

        # 4. Generate catalog
        raw_catalog = generate_catalog_definitions()
        if limit is not None and limit > 0:
            raw_catalog = raw_catalog[:limit]

        total_candidates = len(raw_catalog)
        logger.info("Generated %d candidate products to evaluate.", total_candidates)

        # 5. Filter duplicates & assign sellers round-robin
        to_insert: list[dict[str, Any]] = []
        skipped_products: list[dict[str, str]] = []

        seller_distribution: Counter[int] = Counter()
        category_distribution: Counter[int] = Counter()

        for idx, item in enumerate(raw_catalog):
            sku = item["sku"]
            name_lower = item["name"].strip().lower()

            if sku in existing_skus:
                skipped_products.append({"sku": sku, "name": item["name"], "reason": "SKU already exists"})
                continue

            if name_lower in existing_names:
                skipped_products.append({"sku": sku, "name": item["name"], "reason": "Name already exists"})
                continue

            # Assign seller in a deterministic round-robin manner across approved merchants
            assigned_seller = approved_sellers[idx % seller_count]
            item["seller_id"] = assigned_seller["id"]

            to_insert.append(item)
            seller_distribution[assigned_seller["id"]] += 1
            category_distribution[item["category_id"]] += 1

        logger.info(
            "Eligible for insertion: %d, Skipped (duplicates): %d",
            len(to_insert),
            len(skipped_products),
        )

        # 6. Dry-run Mode Check
        if dry_run:
            logger.info("DRY-RUN mode enabled. No changes will be written to the database.")
            return {
                "dry_run": True,
                "total_candidates": total_candidates,
                "ready_to_insert": len(to_insert),
                "skipped_count": len(skipped_products),
                "failed_count": 0,
                "category_distribution": {
                    db_categories[cat_id]: count
                    for cat_id, count in sorted(category_distribution.items())
                },
                "sellers_involved": len(seller_distribution),
                "sample_items": [
                    {
                        "sku": p["sku"],
                        "name": p["name"],
                        "category": db_categories[p["category_id"]],
                        "seller_id": p["seller_id"],
                        "price": str(p["price"]),
                        "stock": p["stock_quantity"],
                    }
                    for p in to_insert[:5]
                ],
            }

        # 7. Live Insertion in Batches
        inserted_count = 0
        failed_count = 0

        for i in range(0, len(to_insert), batch_size):
            chunk = to_insert[i : i + batch_size]
            batch_num = (i // batch_size) + 1
            total_batches = (len(to_insert) + batch_size - 1) // batch_size

            try:
                db_objs = [Product(**p) for p in chunk]
                db.add_all(db_objs)
                db.commit()
                inserted_count += len(chunk)
                logger.info(
                    "Batch %d/%d committed successfully (%d items, total inserted: %d).",
                    batch_num,
                    total_batches,
                    len(chunk),
                    inserted_count,
                )
            except Exception as ex:
                db.rollback()
                failed_count += len(chunk)
                logger.error("Batch %d/%d failed to commit: %s", batch_num, total_batches, ex)

        # Check final count in database
        final_db_count = db.query(Product).count()

        return {
            "dry_run": False,
            "total_candidates": total_candidates,
            "inserted_count": inserted_count,
            "skipped_count": len(skipped_products),
            "failed_count": failed_count,
            "category_distribution": {
                db_categories[cat_id]: count
                for cat_id, count in sorted(category_distribution.items())
            },
            "sellers_involved": len(seller_distribution),
            "seller_distribution": dict(seller_distribution),
            "final_db_count": final_db_count,
        }

    finally:
        db.close()


def print_summary(report: dict[str, Any]) -> None:
    """Print a clean, structured summary table of the execution."""
    print("\n" + "=" * 70)
    if report.get("dry_run"):
        print("          MARKETHUB BULK SEED REPORT (DRY-RUN SIMULATION)          ")
    else:
        print("          MARKETHUB BULK SEED REPORT (LIVE DATABASE SEED)          ")
    print("=" * 70)

    print(f"Total Products Generated  : {report.get('total_candidates', 0):,}")
    if report.get("dry_run"):
        print(f"Products Ready to Insert  : {report.get('ready_to_insert', 0):,}")
    else:
        print(f"Total Inserted Into DB    : {report.get('inserted_count', 0):,}")
    print(f"Skipped (Already Exists)  : {report.get('skipped_count', 0):,}")
    print(f"Failed Insertions         : {report.get('failed_count', 0):,}")
    if "final_db_count" in report:
        print(f"Final Total DB Products   : {report['final_db_count']:,}")

    print("\n--- Products Per Category ---")
    for cat_name, cnt in report.get("category_distribution", {}).items():
        print(f"  * {cat_name:<24}: {cnt:,} products")

    print(f"\n--- Approved Sellers Distribution ---")
    print(f"  * Approved Merchants Assigned : {report.get('sellers_involved', 0)}")
    if report.get("dry_run") and "sample_items" in report:
        print("\n--- Sample Prepared Products (Dry Run) ---")
        for sample in report["sample_items"]:
            print(
                f"  [{sample['sku']}] {sample['name'][:35]:<35} | "
                f"Cat: {sample['category'][:15]:<15} | "
                f"Seller: {sample['seller_id']} | "
                f"Price: ₹{sample['price']} | Stock: {sample['stock']}"
            )
    print("=" * 70)


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Seed exactly 1,000 realistic marketplace products into MarketHub PostgreSQL."
    )
    parser.add_argument(
        "--batch-size",
        type=int,
        default=100,
        help="Batch size for commits (default: 100)",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Simulate generation, validation, and seller mapping without inserting",
    )
    parser.add_argument(
        "--limit",
        type=int,
        default=None,
        help="Limit number of generated products (default: 1000)",
    )

    args = parser.parse_args()

    report = seed_1000_products(
        batch_size=args.batch_size,
        dry_run=args.dry_run,
        limit=args.limit,
    )
    print_summary(report)


if __name__ == "__main__":
    main()
