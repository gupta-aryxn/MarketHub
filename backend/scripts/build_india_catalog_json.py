"""Generate ~1,020+ India-focused products across all 13 MarketHub categories into backend/data/india_master_catalog.json."""

from __future__ import annotations

import json
import os
import sys
import time
import urllib.parse
import urllib.request
from typing import Any, Dict, List, Tuple

BACKEND_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
OUT_PATH = os.path.join(BACKEND_DIR, "data", "india_master_catalog.json")

BAD_IMAGE_SUBSTRINGS = (
    "dpla", "page_", "page%20", "fruit", "munition", "1914", "1918",
    "illustrator", "diagram", ".svg", "thumbnail.jpg", "logo", "flag_of_",
    "coat_of_arms", "grave", "cemetery", "battle", "soldier", "war_",
    "crack", "broken", "damaged", "journal", "catalogue", "1906", "1910", "1915",
)

# (seller_id, category_id, subcategory, item_noun, wiki_query, base_inr, mrp_mult, styles, variant_type, warranty)
# seller_id: 2 = Blue Lagoon, 148 = Zam Zam Electronics
CATALOG_SPECS: List[Tuple[int, int, str, str, str, int, float, List[str], str, str | None]] = [
    # 1. Fashion & Clothing (cat 2)
    (2, 2, "Men Jeans", "Denim Jeans", "blue denim jeans trousers", 1199, 1.65, ["Slim Fit Stretch", "Relaxed Straight", "Tapered Dark Indigo", "Washed Light Blue", "Cargo Utility", "Selvedge Raw"], "waist", None),
    (2, 2, "Men Shirts", "Casual Shirt", "mens cotton button shirt", 899, 1.6, ["Oxford Cotton", "Linen Mandarin Collar", "Checked Flannel", "Chambray Denim", "Poplin Formal White", "Cuban Collar Print"], "size_m", None),
    (2, 2, "Men T-Shirts", "Cotton T-Shirt", "cotton crew neck t-shirt", 499, 1.6, ["Supima Crew Neck", "Polo Collar Pique", "Henley Buttoned", "Striped Jersey", "Athletic Dry-Fit", "Solid V-Neck"], "size_m", None),
    (2, 2, "Men Hoodies", "Fleece Hoodie", "cotton pullover hoodie", 1299, 1.7, ["Heavyweight Fleece Pullover", "Zip-Up Winter", "Colorblock Street", "Brushed Cotton Minimal", "Sherpa Lined Warm", "Varsity Graphic"], "size_m", None),
    (2, 2, "Men Jackets", "Winter Jacket", "mens winter bomber jacket", 2199, 1.75, ["Quilted Puffer", "Classic Bomber", "Faux Leather Biker", "Denim Trucker", "Windcheater Rain", "Suede Harrington"], "size_m", None),
    (2, 2, "Men Trousers", "Chino Trousers", "mens chino trousers pants", 1099, 1.65, ["Slim Tapered Chino", "Pleated Formal", "Stretch Linen", "Cargo Jogger", "Cotton Twill", "Ankle-Length Smart"], "waist", None),
    (2, 2, "Men Shorts", "Chino Shorts", "mens cotton shorts", 599, 1.6, ["Cotton Chino", "Cargo Pocket", "French Terry Lounge", "Dri-Fit Running", "Denim Cut-Off", "Linen Beach"], "size_m", None),
    (2, 2, "Men Suits", "Tailored Blazer Suit", "mens formal suit blazer", 4999, 1.6, ["2-Piece Charcoal Wool", "Navy Slim Tuxedo", "Beige Linen Summer", "Checked Bandhgala", "Midnight Formal", "Textured Executive"], "size_m", None),
    (2, 2, "Men Ethnic Wear", "Silk Kurta Pajama", "indian kurta pajama", 1499, 1.7, ["Jacquard Silk Festive", "Cotton Chikankari", "Nehru Jacket Set", "Linen Pathani", "Embroidered Bandhgala", "Handloom Khadi"], "size_m", None),
    (2, 2, "Women Sarees", "Designer Saree", "indian silk saree", 2199, 1.8, ["Banarasi Zari Silk", "Kanjivaram Temple Border", "Floral Organza", "Cotton Handloom Tant", "Georgette Sequin Party", "Chiffon Pastel Print"], "free", None),
    (2, 2, "Women Kurtis", "Cotton Kurti Set", "indian kurti dress", 999, 1.7, ["Lucknowi Chikankari", "Anarkali Printed", "A-Line Indigo Block", "Rayon Embroidered", "Festive Silk Blend", "Straight Office Wear"], "size_w", None),
    (2, 2, "Women Dresses", "Midi Dress", "womens summer midi dress", 1399, 1.7, ["Floral Wrap Midi", "Cotton Tiered Maxi", "Satin Slip Evening", "A-Line Linen", "Pleated Shirt Dress", "Boho Smocked"], "size_w", None),
    (2, 2, "Women Tops", "Casual Top", "womens blouse top", 699, 1.65, ["Ruffled Chiffon", "Puff Sleeve Cotton", "Ribbed Knit Crop", "Peplum Floral", "Satin Work Blouse", "Boho Embroidered"], "size_w", None),
    (2, 2, "Women Jeans", "High-Waist Jeans", "womens denim jeans", 1299, 1.65, ["High-Rise Straight", "Mom Fit Vintage", "Wide-Leg Flared", "Skinny Stretch", "Distressed Ankle", "Bootcut Classic"], "waist_w", None),
    (2, 2, "Women Leggings", "Stretch Leggings", "womens leggings activewear", 499, 1.6, ["Churidar Cotton", "High-Waist Yoga", "Ankle-Length Lycra", "Thermal Winter Fleece", "Sculpt Gym Tight", "Seamless Comfort"], "size_w", None),
    (2, 2, "Women Lehengas", "Bridal Festive Lehenga", "indian lehenga choli", 4499, 1.8, ["Velvet Zardozi Bridal", "Georgette Mirror Work", "Silk Banarasi Brocade", "Pastel Net Floral", "Organza Sangeet", "Cotton Navratri Chaniya"], "free", None),
    (2, 2, "Women Jackets", "Cropped Jacket", "womens denim leather jacket", 1899, 1.7, ["Cropped Denim", "Faux Leather Moto", "Quilted Longline Puffer", "Tweed Boucle Blazer", "Corduroy Shacket", "Windproof Trench"], "size_w", None),
    (2, 2, "Women Sweaters", "Knit Sweater", "womens knitted sweater", 1199, 1.65, ["Cable-Knit Pullover", "Cashmere Blend Turtleneck", "Buttoned Cardigan", "Oversized Ribbed", "Argyle Preppy", "Soft Mohair V-Neck"], "size_w", None),
    (2, 2, "Unisex Sweatshirts", "Crewneck Sweatshirt", "cotton crewneck sweatshirt", 999, 1.65, ["French Terry Solid", "Acid-Wash Vintage", "Drop-Shoulder Minimal", "Varsity Chenille", "Fleece Winter", "Graphic Streetwear"], "size_m", None),
    (2, 2, "Unisex Tracksuits", "Athleisure Tracksuit", "sport tracksuit jacket pants", 1799, 1.7, ["Tricot Zip Track", "Fleece Jogger Co-ord", "Dry-Fit Training", "Colorblock Retro", "Tech-Fleece Slim", "Cotton Lounge"], "size_m", None),
    (2, 2, "Unisex Oversized Tees", "Oversized T-Shirt", "oversized cotton t-shirt", 649, 1.65, ["240 GSM Heavyweight", "Puff Print Back", "Tie-Dye Street", "Boxy Solid Pastel", "Washed Charcoal", "Minimal Chest Logo"], "size_m", None),
    (2, 2, "Kids Baby Clothing", "Baby Romper Set", "baby cotton clothes romper", 599, 1.6, ["Organic Cotton Onesie", "Printed Sleepsuit 3-Pack", "Fleece Winter Dungaree", "Muslin Swaddle & Cap", "Summer Shorts Co-ord", "Festive Kurta Set"], "kids_age", None),
    (2, 2, "Kids School Uniforms", "School Uniform Set", "school uniform shirt", 799, 1.5, ["White Shirt & Navy Trouser", "Pleated Skirt & Blouse", "House Sports Track", "Winter V-Neck Sweater", "Belted Pinafore", "Cotton Polo Set"], "kids_age", None),
    (2, 2, "Kids Party Wear", "Kids Festive Outfit", "kids party dress suit", 1499, 1.7, ["Sequined Tulle Gown", "Boys 3-Piece Waistcoat", "Silk Dhoti Kurta", "Velvet Blazer Set", "Floral Organza Frock", "Ethnic Lehenga Choli"], "kids_age", None),

    # 2. Footwear (cat 1199)
    (2, 1199, "Sneakers", "Low-Top Sneakers", "white leather sneakers", 1599, 1.7, ["Classic White Court", "Chunky Retro Dad", "Suede Skate", "Colorblock Street", "Canvas Low-Top", "Slip-On Knit"], "uk_m", None),
    (2, 1199, "Running Shoes", "Running Shoes", "running athletic shoes", 1899, 1.7, ["Breathable Mesh Marathon", "Air-Cushion Jogger", "Carbon-Plate Tempo", "Trail Grip Runner", "Lightweight Knit", "Shock-Absorb Daily"], "uk_m", None),
    (2, 1199, "Formal Shoes", "Leather Oxford Shoes", "mens leather oxford dress shoes", 2199, 1.65, ["Cap-Toe Oxford", "Brogue Wingtip Tan", "Monk-Strap Black", "Derby Lace-Up", "Patent Tuxedo", "Cushioned Office"], "uk_m", None),
    (2, 1199, "Boots", "Chelsea Boots", "leather chelsea boots", 2499, 1.7, ["Suede Chelsea", "Lace-Up Combat", "Chukka Desert", "Waterproof Hiking", "Zippered Ankle", "Rugged Work"], "uk_m", None),
    (2, 1199, "Loafers", "Penny Loafers", "leather penny loafers", 1699, 1.65, ["Classic Penny Leather", "Tassel Suede", "Driving Mocassin", "Canvas Boat Slip-On", "Horsebit Dress", "Cushioned Knit"], "uk_m", None),
    (2, 1199, "Heels", "Block Heels", "womens high heels shoes", 1399, 1.7, ["Strappy Block Heel", "Pointed Stiletto", "Kitten Heel Slingback", "Metallic Festive Wedge", "Platform Party", "Clear Strap Mule"], "uk_w", None),
    (2, 1199, "Flats", "Ballerina Flats", "womens flat shoes", 899, 1.65, ["Pointed Toe Ballerina", "Embroidered Mojari", "Cushioned Mule", "Buckle Mary Jane", "Woven Espadrille", "Bow-Detail Comfort"], "uk_w", None),
    (2, 1199, "Sandals", "Strappy Sandals", "leather sandals footwear", 999, 1.65, ["Dual-Buckle Cork", "Kolhapuri Handcrafted", "Velcro Outdoor Sport", "Braided Ethnic Flat", "Fisherman Leather", "Arch-Support Walk"], "uk_m", None),
    (2, 1199, "Slippers", "Comfort Slides", "foam slide slippers", 499, 1.6, ["EVA Cloud Slides", "Orthopedic Acupressure", "Faux Fur Home", "Rubber Flip-Flops", "Memory Foam Bedroom", "Waterproof Bathroom"], "uk_m", None),
    (2, 1199, "Sports Shoes", "Training Shoes", "gym training shoes", 1999, 1.7, ["CrossFit Stability", "Badminton Non-Marking", "Football Studs", "Basketball High-Top", "Cricket Rubber Spike", "Weightlifting Flat"], "uk_m", None),
    (2, 1199, "Kids Footwear", "Kids Velcro Sneakers", "kids children shoes", 799, 1.6, ["LED Light-Up", "Velcro School Black", "Breathable Play Mesh", "Cartoon Crocs Clog", "Festive Ethnic Jutti", "Rainproof Jelly"], "kids_uk", None),
    (2, 1199, "Trekking Shoes", "Hiking Trek Boots", "hiking trekking boots", 2799, 1.7, ["Waterproof Vibram Sole", "Ankle-Support Mountain", "Lightweight Trail", "Snow-Grip Insulated", "Breathable Jungle", "All-Terrain Suede"], "uk_m", None),

    # 3. Fashion Accessories (cat 1200)
    (2, 1200, "Watches", "Analog Watch", "wristwatch chronograph", 1999, 1.75, ["Stainless Chronograph", "Minimalist Leather Strap", "Automatic Skeleton", "Rose-Gold Mesh Women", "Digital Sports Shock", "Classic Roman Dial"], "free", "1 Year"),
    (2, 1200, "Sunglasses", "Polarized Sunglasses", "polarized sunglasses", 799, 1.7, ["Aviator Metal UV400", "Wayfarer Matte Black", "Cat-Eye Retro", "Square Oversized", "Round Vintage Wire", "Wraparound Sports"], "free", None),
    (2, 1200, "Wallets", "Leather Wallet", "leather bifold wallet", 699, 1.7, ["RFID Bifold Full-Grain", "Slim Cardholder", "Zip-Around Clutch", "Textured Tan Classic", "Vegan Cork Minimal", "Money Clip Metal"], "free", None),
    (2, 1200, "Belts", "Leather Belt", "leather dress belt", 599, 1.65, ["Reversible Black/Brown", "Auto-Lock Ratchet", "Braided Canvas Casual", "Full-Grain Formal", "Western Buckle", "Elastic Stretch"], "waist", None),
    (2, 1200, "Handbags", "Tote Handbag", "womens leather handbag", 1699, 1.75, ["Structured Work Tote", "Quilted Shoulder Bag", "Satchel Top-Handle", "Hobo Slouchy Vegan", "Canvas Everyday", "3-Piece Combo"], "free", None),
    (2, 1200, "Backpacks", "Everyday Backpack", "canvas laptop backpack", 1299, 1.7, ["Anti-Theft USB 15.6\"", "Vintage Canvas Rucksack", "Sleek College Daypack", "Waterproof Commuter", "Mini Fashion Pack", "Foldable Packable"], "free", "6 Months"),
    (2, 1200, "Sling Bags", "Crossbody Sling", "crossbody sling bag", 899, 1.7, ["Chest Utility Tech", "Quilted Chain Women", "Leather Messenger", "Nylon Travel Waist", "Canvas Satchel", "Compact Phone Pouch"], "free", None),
    (2, 1200, "Clutches", "Bridal Evening Clutch", "evening clutch purse", 999, 1.75, ["Zari Potli Bag", "Metallic Box Hardcase", "Sequined Envelope", "Velvet Pearl Frame", "Beaded Bridal", "Minimalist Wristlet"], "free", None),
    (2, 1200, "Jewellery", "Fashion Jewellery Set", "gold necklace earrings", 799, 1.8, ["Kundan Choker Set", "Oxidised Silver Jhumka", "Minimalist Layered Chain", "Pearl Drop Studs", "American Diamond Bracelet", "Temple Gold-Plated"], "free", None),
    (2, 1200, "Caps", "Baseball Cap", "cotton baseball cap", 399, 1.65, ["Washed Cotton Dad", "Structured Snapback", "Mesh Trucker", "Woolen Winter Beanie", "Reversible Bucket Hat", "Quick-Dry Running"], "free", None),
    (2, 1200, "Scarves", "Winter Scarf", "knitted wool scarf", 599, 1.65, ["Kashmiri Pashmina Wrap", "Merino Checkered", "Lightweight Linen", "Silk Printed Neck", "Fleece Infinity", "Boho Tassel Stole"], "free", None),
    (2, 1200, "Gloves", "Winter Gloves", "winter leather gloves", 499, 1.6, ["Touchscreen Wool Knit", "Fleece-Lined Leather", "Thermal Ski Waterproof", "Fingerless Gym Grip", "Cotton UV Driving", "Kids Cartoon Mitten"], "size_m", None),
    (2, 1200, "Travel Bags", "Weekender Duffle", "leather duffle travel bag", 1899, 1.7, ["Faux Leather Cabin", "Foldable Gym & Travel", "Shoe-Compartment Sport", "Canvas Overnighter", "Waterproof Expedition", "Garment Suit Carrier"], "free", "1 Year"),

    # 4. Electronics & Gaming (cat 1 & 52 -> Zam Zam Electronics 148)
    (148, 1, "Smartphones", "5G Smartphone", "smartphone android mobile", 18999, 1.25, ["AMOLED 120Hz 5G", "Pro Camera Flagship", "Long-Battery 6000mAh", "Compact Flagship", "Gaming Cooling Edition", "Clean Stock UI"], "storage", "1 Year"),
    (148, 1, "Laptops", "Performance Laptop", "modern ultrabook laptop", 48999, 1.25, ["Core i5 Thin & Light", "RTX Gaming 15.6\"", "Ryzen 7 Creator OLED", "Student Budget 14\"", "2-in-1 Touchscreen", "Workstation Pro"], "ram_ssd", "1 Year"),
    (148, 1, "Tablets", "Android Wi-Fi Tablet", "tablet computer stylus", 16999, 1.25, ["11\" 2K Stylus Ready", "Kids Learning Edition", "AMOLED Entertainment", "LTE Calling 10.4\"", "Pro Sketching 12.4\"", "Compact 8.7\" Reader"], "storage", "1 Year"),
    (148, 1, "Monitors", "IPS Monitor", "computer gaming monitor", 11999, 1.3, ["27\" 165Hz Gaming", "24\" Frameless Office", "32\" 4K UHD USB-C", "34\" Curved Ultrawide", "Portable 15.6\" USB-C", "Color-Accurate Designer"], "free", "3 Years"),
    (148, 1, "Gaming Chairs", "Ergonomic Gaming Chair", "ergonomic gaming chair", 11499, 1.5, ["Racing PU Leather", "Breathable Mesh Pro", "180° Recliner Footrest", "Lumbar Pillow Studio", "RGB Accent Streamer", "Compact Junior"], "color", "2 Years"),
    (148, 52, "Gaming Headphones", "7.1 Gaming Headset", "gaming headset headphones", 2199, 1.6, ["7.1 Surround RGB", "Wireless Low-Latency", "Lightweight Esports", "Noise-Cancelling Mic", "Studio Monitor Hybrid", "Dual-Driver Bass"], "color", "1 Year"),
    (148, 1, "Keyboards", "Mechanical Keyboard", "mechanical gaming keyboard", 2299, 1.55, ["Hot-Swappable TKL RGB", "60% Compact Wireless", "Full-Size Brown Switch", "Low-Profile Mac/Win", "Silent Membrane Office", "Gasket-Mount Custom"], "color", "1 Year"),
    (148, 1, "Gaming Mice", "Gaming Mouse", "wireless gaming mouse", 1299, 1.6, ["Ultralight 58g Honeycomb", "Wireless Tri-Mode 26K DPI", "MMO 12-Button Macro", "Ergonomic Vertical", "Silent Office Wireless", "RGB Wired Esports"], "color", "1 Year"),
    (148, 1, "Graphics Cards", "Desktop Graphics Card", "graphics card gpu", 28999, 1.2, ["RTX 4060 8GB OC", "RTX 4070 Super 12GB", "RX 7600 8GB Gaming", "RX 7800 XT 16GB", "Low-Profile Creator 6GB", "Dual-Fan Compact"], "free", "3 Years"),
    (148, 1, "Processors", "Desktop CPU Processor", "computer cpu processor", 14999, 1.2, ["Core i5 14th Gen", "Core i7 Unlocked", "Ryzen 5 7600X", "Ryzen 7 7800X3D", "APU Integrated Graphics", "Workstation 16-Core"], "free", "3 Years"),
    (148, 1, "RAM", "DDR5 Desktop RAM", "computer ram memory module", 3499, 1.35, ["16GB DDR5 6000MHz RGB", "32GB Kit (2x16) DDR5", "16GB DDR4 3200MHz", "8GB Laptop SO-DIMM", "32GB DDR4 Creator", "Low-Latency CL30"], "free", "Lifetime"),
    (148, 1, "SSDs", "NVMe M.2 SSD", "nvme ssd solid state drive", 4299, 1.4, ["1TB Gen4 7000MB/s", "500GB Gen3 Boot", "2TB Heatsink PS5", "1TB Portable USB-C", "512GB 2.5\" SATA", "4TB Studio Archive"], "free", "5 Years"),
    (148, 1, "Motherboards", "ATX Gaming Motherboard", "computer motherboard", 10999, 1.25, ["B760M Wi-Fi DDR5", "B650 AM5 Gaming", "Z790 Pro Creator", "H610M Budget Micro-ATX", "X670E Enthusiast", "Mini-ITX Compact"], "free", "3 Years"),
    (148, 52, "Speakers", "Bluetooth Speaker", "bluetooth portable speaker", 2499, 1.5, ["Waterproof IPX7 Outdoor", "2.1 Soundbar Subwoofer", "Studio Bookshelf Pair", "RGB Party 40W", "Smart Voice Assistant", "Mini Pocket Clip"], "color", "1 Year"),
    (148, 1, "Webcams", "Full HD Webcam", "usb webcam camera", 1799, 1.5, ["1080p 60fps Ring-Light", "4K Auto-Focus Creator", "Wide-Angle Conference", "Privacy-Shutter Office", "Dual-Mic Streaming", "Clip-On Compact"], "free", "1 Year"),
    (148, 52, "Microphones", "USB Condenser Mic", "studio condenser microphone", 2799, 1.5, ["Cardioid Podcast USB", "Boom-Arm Streamer Kit", "Wireless Lavalier Vlog", "XLR Studio Vocal", "RGB Gaming Desk", "Noise-Cancel Clip"], "free", "1 Year"),
    (148, 1, "Controllers", "Wireless Gamepad", "gaming controller gamepad", 1999, 1.45, ["Hall-Effect Wireless PC", "Dual-Vibration Bluetooth", "Mobile Telescopic Clamp", "Pro Back-Paddle", "Retro Arcade Fightstick", "Wired Budget"], "color", "1 Year"),
    (148, 1, "Consoles", "Gaming Console", "video game console", 39999, 1.15, ["1TB 4K Disc Edition", "Digital Slim 1TB", "Handheld Cloud/PC", "Retro 4K HDMI Stick", "VR Standalone 128GB", "Family Motion Bundle"], "free", "1 Year"),

    # 5. Home & Living (cat 3)
    (2, 3, "Sofas", "3-Seater Sofa", "modern living room sofa", 18999, 1.45, ["Velvet Tufted Chesterfield", "L-Shaped Corner Lounge", "Minimalist Linen", "Convertible Sofa-Cum-Bed", "Teak Wood Classic", "2-Seater Loveseat"], "color", "1 Year"),
    (2, 3, "Beds", "Queen Storage Bed", "wooden platform bed", 16999, 1.45, ["Sheesham Hydraulic Queen", "King Box Storage", "Upholstered Wingback", "Metal Loft Bunk", "Minimalist Japanese Low", "Single Guest Diwan"], "free", "2 Years"),
    (2, 3, "Mattresses", "Orthopedic Mattress", "memory foam mattress", 8999, 1.5, ["Orthopedic Memory Foam", "Dual-Comfort Reversible", "Pocket Spring Luxury", "Natural Latex Cooling", "Coir Firm Back-Care", "Foldable Guest Roll"], "size_bed", "5 Years"),
    (2, 3, "Coffee Tables", "Center Coffee Table", "wooden coffee table", 3999, 1.5, ["Solid Sheesham Wood", "Marble-Top Gold Frame", "Nesting Round Set of 2", "Glass-Top Modern", "Lift-Top Storage", "Industrial Metal & Oak"], "free", "1 Year"),
    (2, 3, "Chairs", "Accent Lounge Chair", "wooden dining accent chair", 3499, 1.5, ["Velvet Wingback Accent", "Ergonomic Mesh Office", "Rattan Boho Cane", "Set of 2 Dining", "Rocking Balcony", "Foldable Study"], "color", "1 Year"),
    (2, 3, "Desks", "Work From Home Desk", "wooden study desk", 4999, 1.5, ["Engineered Wood Bookshelf", "Electric Height-Standing", "L-Shaped Gaming Corner", "Foldable Wall-Mounted", "Solid Mango Executive", "Compact Laptop Table"], "free", "1 Year"),
    (2, 3, "Curtains", "Blackout Curtains", "window curtains drapes", 899, 1.6, ["Thermal Blackout Pair", "Sheer Embroidered White", "Cotton Handblock Print", "Velvet Luxury Door", "Linen Textured Eyelet", "Kids Starry Night"], "size_curtain", None),
    (2, 3, "Bedsheets", "Cotton Bedsheet Set", "cotton bedsheet pillows", 999, 1.65, ["300TC Percale King", "Jaipuri Block Print", "Glace Cotton Floral", "Egyptian Satin Stripe", "Bamboo Cooling Queen", "Microfiber Fitted"], "size_bed", None),
    (2, 3, "Cushions", "Cushion Covers Set", "throw pillow cushions", 499, 1.7, ["Boho Tufted Set of 5", "Velvet Gold Piping", "Handwoven Jute", "Memory Foam Lumbar", "Silk Festive Embroidered", "Linen Solid Pastel"], "free", None),
    (2, 3, "Carpets", "Living Room Carpet", "woven area rug carpet", 1999, 1.65, ["Persian Medallion 5x7", "Shaggy Plush Soft", "Geometric Modern", "Jaipur Cotton Dhurrie", "Anti-Skid Runner", "Kids Play Mat"], "free", None),
    (2, 3, "Rugs", "Handwoven Rug", "jute woven rug", 1299, 1.65, ["Braided Natural Jute", "Boho Tassel Cotton", "Round Mandala", "Faux Sheepskin Bedside", "Washable Kitchen", "Hand-Tufted Wool"], "free", None),
    (148, 3, "Lamps", "LED Desk & Floor Lamp", "modern table lamp", 999, 1.6, ["Rechargeable Touch Study", "Tripod Wooden Floor", "Ceramic Bedside", "Warm Himalayan Salt", "RGB Corner Ambient", "Brass Banker"], "free", "1 Year"),
    (2, 3, "Wall Art", "Framed Wall Art", "framed canvas wall art", 899, 1.7, ["3-Piece Botanical Canvas", "Abstract Gold Foil", "Minimalist Line Art", "Vintage Indian Arch", "Metal Mandala Wall", "Inspirational Typography"], "free", None),
    (2, 3, "Mirrors", "Decorative Wall Mirror", "round wall mirror", 1499, 1.6, ["Gold Round Brass Frame", "Full-Length Standing", "LED Backlit Vanity", "Rattan Sunburst", "Arched Minimalist Black", "Adhesive Hex Tiles"], "free", None),
    (2, 3, "Clocks", "Silent Wall Clock", "modern wall clock", 799, 1.65, ["Minimalist Silent Sweep", "Vintage Roman Metal", "Wooden Pendulum", "Digital LED Alarm", "Oversized 24\" Gear", "Marble & Gold"], "free", "1 Year"),
    (2, 3, "Decorative Items", "Home Decor Accent", "ceramic vase home decor", 699, 1.7, ["Matte Ceramic Donut Vase", "Brass Urli Bowl", "Crystal Tealight Holder", "Macrame Wall Hanging", "Terracotta Planter Trio", "Resin Abstract Thinker"], "free", None),
    (2, 3, "Storage Organizers", "Foldable Storage Box", "storage organizer basket", 599, 1.65, ["Fabric Wardrobe Cube Set", "Under-Bed Zippered", "Bamboo Laundry Hamper", "6-Tier Shoe Rack", "Modular Makeup Tray", "Over-Door Hook"], "free", None),
    (2, 3, "Shelves", "Floating Wall Shelves", "wooden wall shelf", 1199, 1.6, ["Set of 3 Floating Oak", "5-Tier Corner Ladder", "Metal & Wood Bookcase", "Hexagon Display", "Spice & Kitchen Rack", "Acrylic Invisible"], "free", None),
    (2, 3, "Wardrobes", "2-Door Wardrobe", "wooden wardrobe closet", 9999, 1.45, ["Engineered Wood Mirror", "3-Door Sliding Closet", "Collapsible Heavy Steel", "Kids Cartoon Almirah", "Open Garment Rail", "Sheesham Classic"], "free", "1 Year"),

    # 6. Kitchen & Dining (cat 1198)
    (2, 1198, "Cookware", "Non-Stick Cookware Set", "nonstick cookware pot pan", 1999, 1.65, ["Granite 5-Piece Set", "Tri-Ply Stainless Kadhai", "Cast Iron Pre-Seasoned", "Hard-Anodized Handi", "Ceramic Coated Casserole", "Copper-Bottom Traditional"], "free", "2 Years"),
    (2, 1198, "Frying Pans", "Skillet Frying Pan", "frying pan skillet", 799, 1.65, ["Cast Iron 10\" Skillet", "Granite Induction Frypan", "Stainless Steel Honeycomb", "Non-Stick Dosa Tawa", "Deep Grill Pan", "Mini Egg Omelette"], "free", "1 Year"),
    (2, 1198, "Pressure Cookers", "Pressure Cooker", "stainless steel pressure cooker", 1699, 1.5, ["3L Tri-Ply Outer Lid", "5L Hard-Anodized Inner", "2L Mini Induction", "Stainless Clip-On", "5L Heavy Base", "3L Ceramic Coated"], "free", "5 Years"),
    (2, 1198, "Chef Knives", "Stainless Chef Knife", "kitchen chef knife", 599, 1.7, ["8\" Japanese Damascus", "6-Piece Magnetic Block", "Heavy Cleaver Chopper", "Santoku Vegetable", "Serrated Bread", "Ceramic Paring Trio"], "free", None),
    (2, 1198, "Cutting Boards", "Wooden Chopping Board", "wooden cutting board", 499, 1.65, ["Teak End-Grain Heavy", "Organic Bamboo Groove", "Stainless Steel Hygienic", "3-Piece Color-Coded", "Acacia Serving Paddle", "Foldable Colander"], "free", None),
    (2, 1198, "Dinner Sets", "Ceramic Dinner Set", "ceramic dinnerware plates", 2299, 1.6, ["18-Piece Matte Stoneware", "24-Piece Opal Glass", "32-Piece Stainless Steel", "12-Piece Handpainted Blue", "Melamine Everyday", "Bone-China Floral"], "free", None),
    (148, 1198, "Coffee Makers", "Espresso & Drip Maker", "espresso coffee maker machine", 2999, 1.5, ["4-Cup Drip Brew", "15-Bar Espresso Frother", "French Press Borosilicate", "South Indian Brass Filter", "Moka Pot Stovetop", "Single-Serve Pod"], "free", "1 Year"),
    (148, 1198, "Mixers", "750W Mixer Grinder", "kitchen blender mixer", 2799, 1.5, ["750W 3-Jar Copper Motor", "1000W Heavy Duty", "400W Nutri Bullet Blender", "Hand Immersion Stick", "500W Compact 2-Jar", "Silent Juicer Mixer"], "free", "2 Years"),
    (148, 1198, "Air Fryers", "Digital Air Fryer", "air fryer kitchen appliance", 4299, 1.55, ["4.5L Digital Touch", "6.5L Family Window", "12L Rotisserie Oven", "3.5L Compact Analog", "Dual-Basket 8L", "Stainless Rapid-Air"], "free", "2 Years"),
    (148, 1198, "Kettles", "Electric Kettle", "electric water kettle", 799, 1.6, ["1.5L Stainless Auto-Off", "1.8L Glass LED", "Double-Wall Cool-Touch", "Gooseneck Pour-Over", "0.8L Foldable Travel", "Temperature-Control"], "free", "1 Year"),
    (2, 1198, "Water Bottles", "Insulated Steel Bottle", "stainless steel water bottle", 549, 1.65, ["1L Vacuum Hot & Cold", "Pure Copper Ayurvedic", "2L Motivational Gym", "750ml Flip-Straw Kids", "Borosilicate Glass Sleeve", "500ml Slim Office"], "color", None),
    (2, 1198, "Lunch Boxes", "Insulated Lunch Box", "stainless steel lunch box", 699, 1.6, ["3-Container Steel Tiffin", "4-Compartment Bento", "Electric Self-Heating", "Glass Microwave Safe", "Kids Leakproof Clip", "Thermal Bag Combo"], "free", None),
    (2, 1198, "Storage Containers", "Airtight Kitchen Jars", "glass storage jars kitchen", 799, 1.65, ["12-Piece Lock-Lid BPA", "Borosilicate Glass Set of 6", "10kg Rice Dispenser", "Rotating Spice Rack 16", "Stainless Masala Dabba", "Fridge Crisper Bins"], "free", None),

    # 7. Beauty & Personal Care (cat 1201)
    (2, 1201, "Face Wash", "Gentle Face Wash", "facial cleanser bottle", 299, 1.4, ["2% Salicylic Acne", "Vitamin C Brightening", "Niacinamide Oil-Control", "Hydrating Hyaluronic Gel", "Neem & Tulsi Herbal", "Charcoal Deep Detox"], "free", None),
    (2, 1201, "Moisturizers", "Hydrating Moisturizer", "skincare moisturizer cream", 399, 1.4, ["Ceramide Barrier Repair", "Oil-Free Gel Aqua", "24h Shea Butter", "Snail Mucin Cream", "Retinol Night Repair", "Aloe Soothing Light"], "free", None),
    (2, 1201, "Serums", "Active Face Serum", "skincare serum dropper", 499, 1.45, ["10% Vitamin C Glow", "10% Niacinamide + Zinc", "2% Hyaluronic Plump", "2% Alpha Arbutin", "AHA BHA Peeling", "0.3% Retinol Night"], "free", None),
    (2, 1201, "Sunscreen", "SPF 50+ Sunscreen", "sunscreen lotion bottle", 399, 1.4, ["Invisible Gel PA++++", "Matte Tinted Mineral", "Hyaluronic Dewy Fluid", "Water-Resistant Sport", "Zinc Kids Gentle", "Spray Mist Reapply"], "free", None),
    (2, 1201, "Makeup", "Makeup Brush & Palette", "makeup cosmetic palette", 699, 1.5, ["18-Shade Nude Eyeshadow", "12-Piece Pro Brush Set", "Waterproof Setting Spray", "3-in-1 Contour & Blush", "Dewy Primer Gel", "Compact Mirror Kit"], "free", None),
    (2, 1201, "Lipstick", "Matte Liquid Lipstick", "lipstick cosmetic", 349, 1.45, ["Transferproof Matte Berry", "Velvet Crayon Nude", "Tinted Peptide Balm", "Satin Crimson Red", "4-Shade Mini Combo", "Glossy Plump Oil"], "color", None),
    (2, 1201, "Foundation", "Liquid Foundation", "foundation makeup bottle", 549, 1.45, ["24h Matte Poreless", "Dewy Serum Tint SPF30", "Full-Coverage Stick", "Lightweight BB Cream", "Compact Powder Dual", "Weightless Cushion"], "free", None),
    (2, 1201, "Mascara", "Waterproof Mascara", "mascara eyelash cosmetic", 399, 1.45, ["Extreme Volume Curl", "Lengthening Tubing", "Waterproof Smudgeproof", "Clear Brow & Lash", "Castor-Oil Nourish", "Fiber Extension"], "free", None),
    (148, 1201, "Hair Dryers", "Ionic Hair Dryer", "hair dryer styling", 1199, 1.55, ["1800W Ionic Foldable", "2200W Salon Diffuser", "Hot-Air Brush Volumizer", "1200W Travel Compact", "Quiet Brushless Pro", "Cool-Shot Ceramic"], "free", "1 Year"),
    (148, 1201, "Trimmers", "Beard & Body Trimmer", "electric beard trimmer", 1099, 1.55, ["Titanium 40-Length", "Waterproof Body Groomer", "USB-C 90-Min Runtime", "Precision Zero-Gap", "Nose & Ear Dual", "All-in-One 11-Piece"], "free", "2 Years"),
    (2, 1201, "Grooming Kits", "Men's Grooming Gift Kit", "mens grooming shaving kit", 899, 1.6, ["Beard Oil, Wash & Balm", "Charcoal Facial Trio", "Luxury Wet Shave Razor", "Travel Toiletry Pouch", "Aftershave & Deo", "Hair Wax & Comb"], "free", None),
    (2, 1201, "Hair Care", "Argan Hair Serum & Oil", "hair oil shampoo bottle", 449, 1.45, ["Moroccan Argan Anti-Frizz", "Onion & Bhringraj Oil", "Keratin Repair Mask", "Rosemary Scalp Tonic", "Sulfate-Free Shampoo", "Heat Protectant Spray"], "free", None),
    (2, 1201, "Body Care", "Exfoliating Body Wash", "body lotion shower gel", 349, 1.45, ["Coffee Arabica Scrub", "Shea & Vanilla Lotion", "Salicylic Bump-Free Wash", "Ubtan Tan-Removal", "Cherry Blossom Mist", "Foot Heel Repair"], "free", None),
    (2, 1201, "Perfumes", "Eau De Parfum 100ml", "perfume glass bottle", 799, 1.6, ["Oud & Amber Intense", "Aqua Ocean Fresh", "Vanilla Musk Floral", "Citrus Bergamot Day", "4x20ml Discovery Set", "Sandalwood Classic"], "free", None),

    # 8. Sports & Fitness (cat 1202)
    (2, 1202, "Dumbbells", "Hex Dumbbell Pair", "cast iron dumbbells", 1299, 1.5, ["Rubber Hex 5kg Pair", "Adjustable 20kg Spinlock", "Neoprene 2kg Toning", "Cast Iron 10kg Pair", "Chrome Gym 7.5kg", "Kettlebell 8kg"], "free", None),
    (2, 1202, "Barbells", "Olympic Barbell Set", "weightlifting barbell", 3499, 1.5, ["5ft Straight Chrome Rod", "4ft EZ Curl Bar", "30kg Home Plate Kit", "50kg Pro Olympic", "7ft Powerlifting Bar", "Spring Collar Pair"], "free", "1 Year"),
    (2, 1202, "Yoga Mats", "Anti-Slip Yoga Mat", "rolled yoga mat", 799, 1.65, ["6mm Dual-Layer TPE", "8mm Extra-Thick NBR", "Natural Cork & Rubber", "Alignment-Line PU Pro", "Foldable Travel 2mm", "Acupressure Mat & Pillow"], "color", None),
    (2, 1202, "Resistance Bands", "Resistance Band Set", "fitness resistance bands", 499, 1.65, ["11-Piece Tube with Handles", "Fabric Booty Hip Loops", "Heavy Pull-Up Assist", "Latex 5-Level Pack", "Figure-8 Arm Toner", "Door-Anchor Rehab"], "free", None),
    (148, 1202, "Treadmills", "Motorized Treadmill", "running treadmill machine", 22999, 1.4, ["2.5HP Foldable Home", "Under-Desk Walking Pad", "4HP Auto-Incline Pro", "Manual Non-Electric", "Bluetooth App Smart", "Compact Apartment"], "free", "2 Years"),
    (148, 1202, "Exercise Bikes", "Spin Exercise Bike", "stationary exercise bike", 9999, 1.45, ["8-Level Magnetic Upright", "Heavy Flywheel Spin", "Foldable X-Bike Backrest", "Dual-Action Air Bike", "Under-Desk Pedal", "Recumbent Senior"], "free", "1 Year"),
    (2, 1202, "Gym Benches", "Adjustable Weight Bench", "weightlifting gym bench", 4499, 1.5, ["7-Position Incline/Decline", "Foldable Flat Utility", "Preacher Curl + Leg Ext", "Heavy 300kg Rated", "Roman Chair Hyper", "Sit-Up Ab Crunch"], "free", "1 Year"),
    (2, 1202, "Cricket Bats", "Kashmir Willow Bat", "cricket bat ball", 1499, 1.6, ["Grade-A Kashmir Willow", "English Willow Pro", "Heavy Tennis-Ball Scoop", "Complete Kit Bag Junior", "Leather Match Ball Set", "Practice Batting Tee"], "free", None),
    (2, 1202, "Footballs", "FIFA-Size 5 Football", "soccer football ball", 699, 1.6, ["Thermo-Bonded Match", "Hand-Stitched PU Training", "Hard-Ground Rubber", "Futsal Low-Bounce", "Size 4 Youth", "Pump & Cone Combo"], "free", None),
    (2, 1202, "Badminton Rackets", "Graphite Badminton Racket", "badminton racket shuttlecock", 1199, 1.6, ["Full Carbon Graphite", "2-Racket + Shuttle Kit", "Feather Shuttlecock Tube", "High-Tension Smash", "Ultralight 78g", "Junior Starter Pair"], "free", None),
    (2, 1202, "Sportswear", "Dry-Fit Gym Wear", "athletic sportswear outfit", 799, 1.65, ["Compression Tee & Tight", "Quick-Dry Running Singlet", "Zipper Pocket Gym Shorts", "Seamless Sports Bra", "Sweat-Wicking Polo", "Winter Running Thermal"], "size_m", None),
    (2, 1202, "Gym Bags", "Gym Duffle Bag", "sports gym bag", 899, 1.65, ["Wet-Dry Shoe Pocket", "Convertible Backpack", "Compact Yoga Carrier", "Heavy Canvas Barrel", "Waterproof Crossfit", "Drawstring Sack"], "color", None),
    (2, 1202, "Fitness Accessories", "Fitness Gear Kit", "jump rope skipping fitness", 449, 1.65, ["Ball-Bearing Speed Rope", "Ab Roller Wheel + Mat", "Adjustable Hand Gripper", "Padded Lifting Straps", "Foam Muscle Roller", "Push-Up Bar Stand"], "free", None),

    # 9. Books & Stationery (cat 4)
    (2, 4, "Fiction", "Bestselling Fiction Novel", "hardcover fiction book", 349, 1.4, ["Contemporary Indian Drama", "Mystery Thriller", "Sci-Fi Space Epic", "Historical Mythology", "Classic Penguin Paperback", "Short Story Anthology"], "free", None),
    (2, 4, "Non-Fiction", "Personal Growth Book", "stacked books library", 399, 1.4, ["Atomic Habits & Focus", "Indian Startup Biographies", "Personal Finance & SIP", "Behavioral Psychology", "Design Thinking Manual", "Mindfulness Journal Guide"], "free", None),
    (2, 4, "Educational Books", "Exam Prep Guide", "textbooks study desk", 499, 1.35, ["DSA & System Design", "UPSC Prelims Atlas", "JEE Physics Mastery", "Python & AI Handbook", "English Grammar & Vocab", "SSC Quantitative Aptitude"], "free", None),
    (2, 4, "Notebooks", "Hardcover Notebook", "spiral notebook journal", 299, 1.5, ["A5 Dotted 120GSM", "Spiral College Ruled 5-Pack", "Faux Leather Executive", "Grid Engineering Pad", "Kraft Recycled Sketch", "Pocket Field Notes 3-Pack"], "free", None),
    (2, 4, "Pens", "Fine Gel & Fountain Pens", "fountain pen stationery", 349, 1.6, ["Brass Fountain Fine Nib", "0.5mm Gel 10-Pack", "Metallic Rollerball Gift", "Calligraphy Brush Set", "Erasable Ink 6-Pack", "Executive Matte Black"], "free", None),
    (2, 4, "Planners", "Undated Daily Planner", "daily planner calendar", 449, 1.55, ["6-Month Productivity", "2026 Weekly Desk Pad", "Habit & Fitness Tracker", "Academic Student", "Budget & Expense", "A4 Tear-Off Schedule"], "free", None),
    (2, 4, "Diaries", "Lockable Leather Diary", "leather bound diary", 499, 1.6, ["Handmade Deckle-Edge", "Combination Lock", "Vintage Tree-Embossed", "Refillable Binder A5", "Gratitude 5-Minute", "Travelogue Pocket"], "free", None),
    (2, 4, "Art Supplies", "Acrylic & Brush Kit", "acrylic paint brushes art", 699, 1.6, ["24-Tube Acrylic + Canvas", "36 Dual-Tip Alcohol Markers", "12-Pan Watercolor Tin", "72 Colored Pencils", "Charcoal Sketching Kit", "Easel Table Stand"], "free", None),
    (148, 4, "Drawing Tablets", "Digital Pen Tablet", "graphics drawing tablet stylus", 3999, 1.4, ["10x6\" Battery-Free Stylus", "6x4\" Student Compact", "11.6\" Full-HD Display", "Bluetooth Wireless Sketch", "8.5\" LCD Writing Pad", "Tilt-Support Creator"], "free", "1 Year"),
    (2, 4, "Office Stationery", "Desk Organizer Set", "office desk stationery", 549, 1.6, ["Mesh Pen Holder & Tray", "Sticky Notes & Clips Kit", "Heavy-Duty Stapler Set", "A4 Document Folder 6-Pack", "Magnetic Whiteboard A3", "Metal Bookends Pair"], "free", None),

    # 10. Toys, Kids & Baby (cat 1203)
    (2, 1203, "Building Blocks", "STEM Building Blocks", "colorful building blocks toys", 799, 1.6, ["500-Piece Classic Bricks", "Magnetic Tiles 60-Piece", "Wooden Rainbow Stacker", "Robotics Gear Kit", "City Fire Station", "Jumbo Toddler Mega"], "free", None),
    (2, 1203, "Puzzles", "Jigsaw & Wooden Puzzle", "jigsaw puzzle pieces", 399, 1.6, ["1000-Piece World Map", "Wooden Alphabet Peg", "3x3 Magnetic Speed Cube", "3D Wooden Dinosaur", "Floor Solar System", "Tangram Brain Teaser"], "free", None),
    (2, 1203, "Board Games", "Family Board Game", "chess board game", 699, 1.6, ["Magnetic Folding Chess", "Business Property Classic", "Word Tile Strategy", "Ludo & Snakes Wooden", "Family Trivia Card", "Carrom 32\" Tournament"], "free", None),
    (2, 1203, "Remote-Control Cars", "RC Stunt Car", "remote control toy car", 1299, 1.6, ["4WD Off-Road Rock Crawler", "360° Flip Gesture Stunt", "High-Speed Drift Racer", "Rechargeable Construction", "Amphibious Water/Land", "Mini Formula Track"], "free", None),
    (2, 1203, "Dolls", "Plush & Fashion Doll", "teddy bear plush doll", 599, 1.6, ["Soft Giant Teddy 3ft", "Articulated Fashion Doll", "Wooden Dollhouse Mini", "Washable Rag Doll", "Unicorn Plush Pillow", "Doctor Pretend Set"], "free", None),
    (2, 1203, "Educational Toys", "Learning Activity Kit", "wooden montessori toy", 699, 1.6, ["Montessori Counting Abacus", "Solar Robot 6-in-1", "Talking Flash Cards", "Junior Science Microscope", "Electronic Math Slate", "Musical Xylophone"], "free", None),
    (2, 1203, "Strollers", "Foldable Baby Stroller", "baby stroller pram", 4499, 1.5, ["One-Hand Cabin Fold", "Reversible Handle Pram", "Lightweight Umbrella", "3-Wheel Jogger", "5-Point Harness Canopy", "Twin Tandem"], "color", "1 Year"),
    (2, 1203, "Baby Carriers", "Ergonomic Baby Carrier", "baby carrier sling", 1299, 1.6, ["4-in-1 Breathable Mesh", "Hip-Seat Waist Stool", "Organic Cotton Wrap", "Newborn Head-Support", "Padded Shoulder Sling", "All-Season Hooded"], "color", None),
    (2, 1203, "Feeding Accessories", "BPA-Free Feeding Set", "baby feeding bottle", 599, 1.6, ["Silicone Suction Plate", "Anti-Colic Bottle 3-Pack", "Electric Steam Sterilizer", "Soft Bibs & Spoon Set", "Insulated Milk Warmer", "Sippy Straw Cup"], "free", None),

    # 11. Automotive (cat 1204)
    (2, 1204, "Helmets", "ISI Full-Face Helmet", "motorcycle helmet", 1699, 1.5, ["Matte Black Dual-Visor", "Open-Face Cruiser", "Modular Flip-Up", "Carbon Graphic Racing", "Kids Half-Face", "Anti-Fog Pinlock Ready"], "size_m", "1 Year"),
    (2, 1204, "Riding Jackets", "Armored Riding Jacket", "motorcycle riding jacket", 4499, 1.5, ["CE Level-2 Mesh All-Weather", "Waterproof Touring Liner", "Reflective Night Commuter", "Cordura Abrasion Pro", "Lightweight Summer", "Faux-Leather Cruiser"], "size_m", "1 Year"),
    (2, 1204, "Automotive Gloves", "Knuckle Riding Gloves", "motorcycle gloves", 799, 1.6, ["Carbon Knuckle Touchscreen", "Waterproof Winter Biker", "Half-Finger Mesh", "Full-Gauntlet Leather", "Gel-Palm Anti-Vibration", "Reflective Rain"], "size_m", None),
    (2, 1204, "Car Covers", "Waterproof Car Cover", "parked car cover", 1199, 1.6, ["Triple-Layer UV Sedan", "SUV Mirror-Pocket", "Hatchback Microfiber", "Hail-Proof Padded", "Bike Waterproof Dust", "Scooter Silver Coat"], "free", None),
    (2, 1204, "Seat Covers", "Leatherette Car Seat Cover", "car interior leather seats", 3499, 1.5, ["Bucket-Fit Napa Beige", "Breathable 3D Mesh", "Wooden Bead Massager", "Two-Wheeler Gel Cushion", "Waterproof Rear Bench", "Sporty Red-Stitch"], "free", "1 Year"),
    (2, 1204, "Automotive Organizers", "Car Trunk & Seat Organizer", "car trunk storage", 699, 1.65, ["Collapsible 3-Bay Boot", "Backseat Tablet & Bottle", "Sun-Visor Card & Glass", "Gap-Filler Coin Pocket", "Insulated Cooler Trunk", "Magnetic Vent Mount"], "free", None),
    (148, 1204, "Dashcams", "Full HD Car Dashcam", "car dashboard camera", 3499, 1.45, ["1080p Wide-Angle Night", "Dual Front+Rear 2K", "4K GPS Wi-Fi App", "Supercapacitor Heat-Proof", "360° Cabin Taxi", "Mirror-Mount Touch"], "free", "1 Year"),
    (148, 1204, "Tyre Inflators", "Digital Tyre Inflator", "portable air compressor", 1799, 1.5, ["12V Auto-Shutoff LED", "Cordless Rechargeable", "Heavy-Duty Dual Cylinder", "Mini Pocket Bike Pump", "Digital Pressure Gauge", "2-in-1 Jump Starter"], "free", "1 Year"),
    (2, 1204, "Cleaning Kits", "Car Wash & Wax Kit", "car wash microfiber", 599, 1.65, ["Foam Shampoo + 3 Cloths", "High-Pressure Spray Gun", "12V Handheld Vacuum", "Ceramic Quick-Shine", "Microfiber Chenille Mitt", "Dashboard Polish Gel"], "free", None),
    (2, 1204, "Bike Accessories", "Motorcycle Mobile Mount", "motorcycle handlebar mount", 549, 1.65, ["Aluminum Anti-Shake Holder", "Chain Lube & Brush Kit", "Bungee Luggage Net", "LED Fog Auxiliary Pair", "Disc Brake Lock", "Tank Bag Magnetic"], "free", None),
    (2, 1204, "Car Accessories", "Car Comfort & Tech Kit", "car interior steering", 649, 1.65, ["Magnetic MagSafe Mount", "12V Dual-USB-C 45W", "Memory Foam Neck Pillow", "Solar Rotating Perfume", "Blind-Spot Convex Pair", "Sunshade Windshield"], "free", None),

    # 12. Travel & Outdoor (cat 1205)
    (2, 1205, "Suitcases", "Hard-Shell Cabin Suitcase", "hardshell suitcase luggage", 3499, 1.6, ["Polycarbonate 55cm 8-Wheel", "24\" Medium Check-In", "3-Piece Family Set", "Expandable TSA Lock", "Lightweight ABS Matte", "Front-Opening Laptop"], "color", "3 Years"),
    (2, 1205, "Trolley Bags", "Soft-Shell Trolley Bag", "rolling trolley luggage", 2999, 1.6, ["Ballistic Nylon Cabin", "28\" Large Expedition", "Underseat Business", "Convertible Backpack Wheel", "2-Wheel Duffel Trolley", "Kids Ride-On"], "color", "2 Years"),
    (2, 1205, "Travel Backpacks", "45L Trekking Rucksack", "hiking trekking backpack", 1799, 1.65, ["45L Rain-Cover Frame", "60L Himalayan Camp", "35L Carry-On Expandable", "Hydration-Bladder Trail", "25L Daypack Lightweight", "Padded Camera Travel"], "color", "1 Year"),
    (2, 1205, "Travel Organizers", "Packing Cubes 7-Piece Set", "travel packing cubes", 599, 1.65, ["7-Piece Compression Mesh", "Hanging Toiletry Waterproof", "Cable & Gadget Tech Pouch", "RFID Passport Wallet", "Clear Airline TSA", "Foldable Shoe Bag Trio"], "color", None),
    (2, 1205, "Neck Pillows", "Memory Foam Neck Pillow", "travel neck pillow", 499, 1.65, ["Ergonomic Chin-Support", "Inflatable Compact Air", "Hooded Flight Eye-Mask", "Cooling Gel-Infused", "Kids Animal Plush", "Washable Velvet"], "color", None),
    (2, 1205, "Tents", "Waterproof Camping Tent", "camping dome tent", 2999, 1.55, ["4-Person Pop-Up Dome", "2-Person Monsoon Double-Layer", "6-Person Family Porch", "Ultralight 1-Person Solo", "Beach Sun Shelter", "Mosquito-Net Instant"], "free", "1 Year"),
    (2, 1205, "Sleeping Bags", "Thermal Sleeping Bag", "camping sleeping bag", 1499, 1.6, ["0°C Mummy Hooded", "10°C Envelope Fleece", "Double-Person Couple", "Ultralight Summer Pack", "Water-Resistant Nylon", "Kids Camp Slumber"], "free", None),
    (2, 1205, "Camping Gear", "Solar Lantern & Stove", "camping lantern outdoor", 899, 1.6, ["Collapsible Solar LED", "Foldable Windproof Stove", "Aluminium Mess Cookset", "Paracord Multi-Tool", "Double Hammock Straps", "Folding Camp Stool"], "free", None),
    (2, 1205, "Hiking Accessories", "Trekking Poles & Flask", "hiking trekking poles", 799, 1.6, ["Anti-Shock Aluminum Poles", "Headlamp Rechargeable 500Lm", "Steel Carabiner 6-Pack", "Waterproof Dry Bag 20L", "Microfiber Quick-Dry Towel", "Emergency Survival Kit"], "free", None),

    # 13. Pet Supplies (cat 1206)
    (2, 1206, "Pet Beds", "Orthopedic Dog & Cat Bed", "dog sleeping on bed", 1199, 1.65, ["Washable Plush Donut", "Orthopedic Memory Foam", "Elevated Cooling Mesh", "Cave Igloo Cat House", "Waterproof Outdoor", "Travel Bolster Cushion"], "size_pet", None),
    (2, 1206, "Pet Collars", "Reflective Nylon Collar", "dog collar", 299, 1.6, ["Reflective AirTag Slot", "Padded Soft Neoprene", "Breakaway Bell Cat", "Genuine Leather Brass", "Personalized Nameplate", "LED Night Glow"], "size_pet", None),
    (2, 1206, "Pet Leashes", "Retractable Dog Leash", "dog walking leash", 449, 1.65, ["5m Retractable Brake", "Heavy Rope Shock-Absorb", "No-Pull Harness + Leash", "Hands-Free Waist Jog", "Dual-Dog Splitter", "Chew-Proof Steel Cable"], "free", None),
    (2, 1206, "Pet Toys", "Interactive Chew Toy Set", "dog chew toy ball", 349, 1.65, ["Natural Rubber Treat Ball", "Braided Cotton Rope 4-Pack", "Squeaky Plush Duck", "Catnip Feather Wand", "Interactive Puzzle Feeder", "Laser Automatic Chaser"], "free", None),
    (2, 1206, "Feeding Bowls", "Elevated Steel Pet Bowl", "dog food bowl", 499, 1.6, ["Anti-Skid Double Steel", "Slow-Feeder Maze", "Elevated Bamboo Stand", "Automatic 2L Water Fountain", "Collapsible Travel Silicone", "Ceramic Whisker-Friendly"], "free", None),
    (2, 1206, "Grooming Tools", "Deshedding Pet Brush", "dog grooming brush", 399, 1.65, ["Self-Cleaning Slicker", "Undercoat Deshedding Comb", "Safety-Stop Nail Clipper", "Steam Mist Massage", "Microfiber Bath Glove", "Quiet Paw Trimmer"], "free", None),
    (2, 1206, "Cat Trees", "Multi-Level Cat Tree", "cat scratching post tree", 2999, 1.55, ["4-Tier Sisal Condo", "Compact Scratching Post", "Wall-Mounted Jump Shelf", "Window Hammock Suction", "Cactus Plush Tower", "Cardboard Lounge Pad"], "free", None),
    (2, 1206, "Pet Carriers", "Airline Pet Travel Carrier", "cat pet carrier bag", 1699, 1.6, ["Clear Bubble Space Capsule", "Breathable Soft Airline", "Hard-Shell Crate Door", "Foldable Car Booster Seat", "Rolling Wheeled", "Front Chest Backpack"], "free", None),
]

VARIANT_TEMPLATES: Dict[str, List[Tuple[str, float, int, Dict[str, str]]]] = {
    "size_m": [("S", 1.0, 12, {"size": "S"}), ("M", 1.0, 18, {"size": "M"}), ("L", 1.0, 16, {"size": "L"}), ("XL", 1.05, 10, {"size": "XL"})],
    "size_w": [("XS", 1.0, 10, {"size": "XS"}), ("S", 1.0, 16, {"size": "S"}), ("M", 1.0, 18, {"size": "M"}), ("L", 1.0, 12, {"size": "L"})],
    "waist": [("30", 1.0, 12, {"size": "30"}), ("32", 1.0, 18, {"size": "32"}), ("34", 1.0, 15, {"size": "34"}), ("36", 1.05, 10, {"size": "36"})],
    "waist_w": [("26", 1.0, 10, {"size": "26"}), ("28", 1.0, 16, {"size": "28"}), ("30", 1.0, 15, {"size": "30"}), ("32", 1.0, 12, {"size": "32"})],
    "kids_age": [("2-4 Yrs", 1.0, 12, {"age": "2-4 Yrs"}), ("5-7 Yrs", 1.05, 14, {"age": "5-7 Yrs"}), ("8-10 Yrs", 1.1, 12, {"age": "8-10 Yrs"})],
    "uk_m": [("UK 7", 1.0, 10, {"size": "UK 7"}), ("UK 8", 1.0, 14, {"size": "UK 8"}), ("UK 9", 1.0, 14, {"size": "UK 9"}), ("UK 10", 1.0, 10, {"size": "UK 10"})],
    "uk_w": [("UK 4", 1.0, 10, {"size": "UK 4"}), ("UK 5", 1.0, 14, {"size": "UK 5"}), ("UK 6", 1.0, 14, {"size": "UK 6"}), ("UK 7", 1.0, 10, {"size": "UK 7"})],
    "kids_uk": [("UK 10C", 1.0, 10, {"size": "UK 10C"}), ("UK 12C", 1.0, 12, {"size": "UK 12C"}), ("UK 1", 1.05, 10, {"size": "UK 1"})],
    "color": [("Matte Black", 1.0, 15, {"color": "Black"}), ("Slate Grey", 1.0, 12, {"color": "Grey"}), ("Midnight Blue", 1.02, 10, {"color": "Blue"})],
    "storage": [("128GB", 1.0, 14, {"storage": "128GB"}), ("256GB", 1.15, 10, {"storage": "256GB"})],
    "ram_ssd": [("16GB / 512GB", 1.0, 10, {"spec": "16GB/512GB"}), ("16GB / 1TB", 1.12, 8, {"spec": "16GB/1TB"})],
    "size_bed": [("Queen", 1.0, 12, {"size": "Queen"}), ("King", 1.18, 10, {"size": "King"})],
    "size_curtain": [("Window (5 ft)", 1.0, 14, {"size": "5 ft"}), ("Door (7 ft)", 1.2, 12, {"size": "7 ft"})],
    "size_pet": [("Small", 1.0, 14, {"size": "S"}), ("Medium", 1.15, 14, {"size": "M"}), ("Large", 1.3, 10, {"size": "L"})],
    "free": [],
}


def fetch_wikimedia_images(query: str, limit: int = 6) -> List[str]:
    params = urllib.parse.urlencode({
        "action": "query",
        "generator": "search",
        "gsrnamespace": "6",
        "gsrsearch": f"{query} filetype:bitmap",
        "gsrlimit": str(limit),
        "prop": "imageinfo",
        "iiprop": "url|mime|size",
        "iiurlwidth": "960",
        "format": "json",
    })
    req = urllib.request.Request(
        f"https://commons.wikimedia.org/w/api.php?{params}",
        headers={"User-Agent": "MarketHubIndiaCatalogBuilder/1.0"},
    )
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            data = json.loads(resp.read().decode("utf-8"))
    except Exception:
        return []

    pages = (data.get("query") or {}).get("pages") or {}
    urls: List[str] = []
    for p in pages.values():
        title = (p.get("title") or "").lower()
        info = (p.get("imageinfo") or [{}])[0]
        url = info.get("thumburl") or info.get("url") or ""
        mime = (info.get("mime") or "").lower()
        if not url or mime not in ("image/jpeg", "image/png", "image/webp"):
            continue
        if int(info.get("width") or 0) < 350 or int(info.get("height") or 0) < 250:
            continue
        low = url.lower() + " " + title
        if any(bad in low for bad in BAD_IMAGE_SUBSTRINGS):
            continue
        urls.append(url)
    return urls


def main() -> None:
    os.makedirs(os.path.dirname(OUT_PATH), exist_ok=True)
    # Fallback image pool by category in case Wikimedia rate-limits a query
    cat_fallback_imgs: Dict[int, List[str]] = {}
    img_cache: Dict[str, List[str]] = {}

    # Pre-seed fallback images from existing DB if available
    if BACKEND_DIR not in sys.path:
        sys.path.insert(0, BACKEND_DIR)
    try:
        from app.db.session import SessionLocal
        from app.models import Product
        db = SessionLocal()
        for cid, img in db.query(Product.category_id, Product.image_url).filter(Product.is_active.is_(True), Product.image_url.isnot(None)).limit(400).all():
            if img and "wikimedia" in img or "unsplash" in img:
                cat_fallback_imgs.setdefault(cid, []).append(img)
        db.close()
    except Exception:
        pass

    products: List[Dict[str, Any]] = []
    sku_counter = 1

    for seller_id, cat_id, subcat, noun, wiki_q, base_inr, mrp_mult, styles, var_type, warranty in CATALOG_SPECS:
        if wiki_q not in img_cache:
            urls = fetch_wikimedia_images(wiki_q, limit=6)
            if not urls:
                # Retry once with shorter 2-word query
                short_q = " ".join(wiki_q.split()[:2])
                time.sleep(0.4)
                urls = fetch_wikimedia_images(short_q, limit=6)
            img_cache[wiki_q] = urls
            if urls:
                cat_fallback_imgs.setdefault(cat_id, []).extend(urls)
            time.sleep(0.35)

        imgs = img_cache.get(wiki_q) or cat_fallback_imgs.get(cat_id) or [
            "https://images.unsplash.com/photo-1523275335684-37898b6baf30?w=600&auto=format&fit=crop&q=80"
        ]
        brand = "Zam Zam Electronics" if seller_id == 148 else "Blue Lagoon"

        for s_idx, style in enumerate(styles):
            prod_name = f"{style} {noun}"
            sku = f"MH-IN-{cat_id:04d}-{sku_counter:04d}"
            sku_counter += 1

            # Realistic INR variation across the 6 styles
            price_val = round(base_inr * (0.9 + s_idx * 0.08), -1) - 1  # e.g. 1199, 1289, 1379...
            if price_val < 199:
                price_val = base_inr
            mrp_val = round(price_val * mrp_mult, -1) - 1
            img_url = imgs[s_idx % len(imgs)]

            variants: List[Dict[str, Any]] = []
            for v_idx, (v_title, mult, v_stock, v_attrs) in enumerate(VARIANT_TEMPLATES.get(var_type, [])):
                v_price = round(price_val * mult, -1) - 1 if mult != 1.0 else price_val
                variants.append({
                    "title": v_title,
                    "sku": f"{sku}-V{v_idx+1}",
                    "price": float(v_price),
                    "stock_quantity": v_stock,
                    "attributes": v_attrs,
                })

            desc = (
                f"Designed for Indian shoppers, the {prod_name} by {brand} delivers dependable everyday quality "
                f"in the {subcat} collection. Thoughtfully crafted for comfort, durability, and great value at ₹{int(price_val):,}."
            )

            products.append({
                "seller_id": seller_id,
                "category_id": cat_id,
                "name": prod_name,
                "sku": sku,
                "description": desc,
                "price": float(price_val),
                "mrp": float(mrp_val),
                "stock_quantity": sum(v["stock_quantity"] for v in variants) if variants else 25,
                "image_url": img_url,
                "images": [img_url],
                "is_cod_eligible": True,
                "is_returnable": True,
                "return_window_days": 7,
                "warranty_duration": warranty,
                "specifications": {
                    "brand": brand,
                    "subcategory": subcat,
                    "origin": "India",
                    "data_source": "curated_illustrative",
                },
                "variants": variants,
            })

    with open(OUT_PATH, "w", encoding="utf-8") as f:
        json.dump({"count": len(products), "products": products}, f, indent=2, ensure_ascii=False)

    print(f"Generated {len(products)} products -> {OUT_PATH}")


if __name__ == "__main__":
    main()
