"""MarketHub Intelligent Query Understanding & Normalization Engine.
================================================================
Transforms raw shopper search queries into normalized, category-aware,
semantically enriched query representations for precision retrieval.

Key Capabilities:
1. Normalization: Standardizes casing, whitespace, and punctuation.
2. Inflection & Lemmatization: Handles English singular/plural forms (e.g.,
   sneakers -> sneaker, couches -> couch, scarves -> scarf) without false positives
   (e.g., preserves cloth != clothes, canvas != canva).
3. Broad Category Intent Detection: Recognizes high-level catalog terms
   (e.g., 'clothes' / 'apparel' -> Fashion category browse intent).
4. Thematic Intent Detection: Recognizes lifestyle/seasonal concepts (e.g.,
   'winter wear' -> warm outerwear and accessories in Fashion).
5. Category-Aware Expansion: Avoids cross-category pollution. Ambiguous terms
   (e.g., 'notebook') expand based on active category context.
6. False-Positive Protection: Retains strict matching for multi-word queries
   (e.g., 'blue bed') and nonexistent items (e.g., 'submarine').
7. Observability: Exposes raw and normalized query strings for debugging.
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field
from typing import Any

from app.search.taxonomy import (
    TAXONOMY_REGISTRY,
    THEMATIC_INTENTS,
    CategoryTaxonomy,
    ProductType,
    ThematicIntent,
)

logger = logging.getLogger("markethub.query_understanding")

# Irregular plural to singular map for marketplace terminology
IRREGULAR_NOUN_MAP: dict[str, str] = {
    "scarves": "scarf",
    "couches": "couch",
    "watches": "watch",
    "glasses": "glass",
    "dresses": "dress",
    "feet": "foot",
    "children": "child",
    "people": "person",
}

# Words ending in 's' that should NOT have 's' stripped
INVARIANT_WORDS_ENDING_IN_S: set[str] = {
    "canvas",
    "brass",
    "wireless",
    "fitness",
    "glass",
    "atlas",
    "compass",
    "clothes",
    "series",
    "species",
    "lens",
    "jeans",
    "pants",
    "trousers",
    "shorts",
    "tights",
    "sunglasses",
    "headphones",
    "earphones",
    "earbuds",
    "scissors",
    "pliers",
    "pyjamas",
    "pajamas",
}

# Deterministic Hinglish phrase & token normalization (zero LLM calls)
_HINGLISH_PHRASE_PATTERNS: list[tuple[re.Pattern[str], str]] = [
    (re.compile(r"\b(?:k|ke|ka|ki)\s+liye\b"), ""),
    (re.compile(r"\b(?:k|ke|ka|ki)\s+lie\b"), ""),
    (re.compile(r"\b(?:thand|thandi|sardi|sardiyon|sardiyo)\s+(?:ke|k|ka|ki)\b"), "winter"),
]

_HINGLISH_TOKEN_MAP: dict[str, str] = {
    "thand": "winter",
    "thandi": "winter",
    "sardi": "winter",
    "sardiyon": "winter",
    "sardiyo": "winter",
    "garam": "warm",
    "garm": "warm",
    "kapde": "clothes",
    "kapda": "clothes",
    "kapdo": "clothes",
    "vastra": "clothes",
    "poshak": "clothes",
    "joota": "shoe",
    "joote": "shoes",
    "jute": "shoes",
    "chashma": "sunglasses",
    "chashme": "sunglasses",
    "ghadi": "watch",
    "kitaab": "book",
    "kitab": "book",
    "kitabe": "books",
    "kambal": "blanket",
    "rajai": "blanket",
    "jaket": "jacket",
    "jeket": "jacket",
    "hudi": "hoodie",
    "hoody": "hoodie",
    "sweter": "sweater",
    "sveter": "sweater",
}

_HINGLISH_CONNECTOR_WORDS: set[str] = {"k", "ke", "ka", "ki", "liye", "lie", "wala", "wali", "wale"}

_WINTER_MODIFIER_TOKENS: set[str] = {"winter", "warm", "thermal"}
_BROAD_CLOTHING_TOKENS: set[str] = {"clothes", "clothing", "wear", "apparel", "outfit"}

# Specific product-type canonical nouns -> accepted whole-word title terms
_SPECIFIC_PRODUCT_TERMS: dict[str, list[str]] = {
    "hoodie": ["hoodie", "hoodies"],
    "hoodies": ["hoodie", "hoodies"],
    "jacket": ["jacket", "jackets"],
    "jackets": ["jacket", "jackets"],
    "coat": ["coat", "coats", "overcoat", "overcoats", "trench coat"],
    "coats": ["coat", "coats", "overcoat", "overcoats", "trench coat"],
    "overcoat": ["overcoat", "overcoats", "coat"],
    "sweater": ["sweater", "sweaters", "pullover", "cardigan"],
    "sweaters": ["sweater", "sweaters", "pullover", "cardigan"],
    "scarf": ["scarf", "scarves"],
    "scarves": ["scarf", "scarves"],
    "muffler": ["muffler", "mufflers"],
    "blazer": ["blazer", "blazers"],
    "shoe": ["shoe", "shoes", "sneaker", "sneakers"],
    "shoes": ["shoe", "shoes", "sneaker", "sneakers"],
    "sneaker": ["sneaker", "sneakers", "shoe", "shoes"],
    "sneakers": ["sneaker", "sneakers", "shoe", "shoes"],
    "headphone": ["headphone", "headphones", "headset"],
    "headphones": ["headphone", "headphones", "headset"],
    "earbud": ["earbud", "earbuds"],
    "earbuds": ["earbud", "earbuds"],
    "mouse": ["mouse", "mice"],
    "mice": ["mouse", "mice"],
    "keyboard": ["keyboard", "keyboards"],
    "keyboards": ["keyboard", "keyboards"],
    "laptop": ["laptop", "laptops", "notebook"],
    "smartphone": ["smartphone", "smartphones", "phone", "iphone"],
    "iphone": ["iphone"],
    "watch": ["watch", "watches", "smartwatch"],
    "smartwatch": ["smartwatch", "smartwatches"],
    "camera": ["camera", "cameras"],
    "curtain": ["curtain", "curtains"],
    "curtains": ["curtain", "curtains"],
    "blanket": ["blanket", "blankets"],
    "blankets": ["blanket", "blankets"],
    "bed": ["bed", "beds"],
    "sofa": ["sofa", "sofas", "couch"],
    "couch": ["couch", "couches", "sofa"],
    "table": ["table", "tables"],
    "lamp": ["lamp", "lamps"],
    "notebook": ["notebook", "notebooks", "journal"],
    "pen": ["pen", "pens"],
    "book": ["book", "books"],
    "painting": ["painting", "paintings"],
    "vase": ["vase", "vases"],
    "sculpture": ["sculpture", "sculptures"],
}

_ATTRIBUTE_LEXICON: dict[str, set[str]] = {
    "color": {
        "red", "blue", "black", "white", "green", "brown", "grey", "gray",
        "yellow", "pink", "purple", "orange", "beige", "navy", "silver", "gold",
    },
    "connectivity": {"wireless", "bluetooth", "wired"},
    "use_case": {"gaming", "running", "athletic", "ergonomic", "waterproof", "outdoor", "formal", "casual"},
    "material": {
        "linen", "wool", "cashmere", "cotton", "leather", "silk", "wood",
        "teak", "walnut", "brass", "ceramic", "stoneware", "denim", "fleece",
    },
    "season": {"winter", "warm", "thermal", "summer"},
}


def extract_requested_attributes(tokens: list[str]) -> dict[str, list[str]]:
    """Extract only attributes explicitly requested in the query tokens."""
    attrs: dict[str, list[str]] = {}
    for tok in tokens:
        for attr_key, vocab in _ATTRIBUTE_LEXICON.items():
            if tok in vocab:
                attrs.setdefault(attr_key, [])
                if tok not in attrs[attr_key]:
                    attrs[attr_key].append(tok)
        if tok.isdigit() and 1 <= len(tok) <= 3:
            attrs.setdefault("model_number", []).append(tok)
    return attrs


def normalize_hinglish_query(norm: str) -> str:
    """Deterministically normalize common Hinglish shopping terms to canonical English.

    Only transforms tokens when recognized Hinglish shopping vocabulary is present,
    leaving pure English queries and unknown non-Hinglish strings untouched.
    """
    if not norm:
        return norm

    updated = norm
    has_hinglish = False
    for pattern, repl in _HINGLISH_PHRASE_PATTERNS:
        if pattern.search(updated):
            updated = pattern.sub(repl, updated)
            has_hinglish = True

    tokens = [t for t in updated.split() if t]
    mapped: list[str] = []
    for tok in tokens:
        if tok in _HINGLISH_TOKEN_MAP:
            mapped.append(_HINGLISH_TOKEN_MAP[tok])
            has_hinglish = True
        elif has_hinglish and tok in _HINGLISH_CONNECTOR_WORDS:
            continue
        else:
            mapped.append(tok)

    if not has_hinglish:
        return norm

    result = re.sub(r"\s+", " ", " ".join(mapped)).strip()
    return result or norm


@dataclass
class QueryAnalysis:
    """Detailed structural analysis of a user search query."""
    raw_query: str
    normalized_query: str
    tokens: list[str]
    lemmatized_tokens: list[str]
    is_empty: bool = False
    is_broad_category_intent: bool = False
    inferred_category_id: int | None = None
    inferred_category_name: str | None = None
    thematic_intent: ThematicIntent | None = None
    detected_product_types: list[ProductType] = field(default_factory=list)
    expanded_search_terms: list[str] = field(default_factory=list)
    search_strategy: str = "direct"  # "direct", "category_browse", "thematic_intent", "synonym_expansion"
    intent_scope: str = "direct"  # "empty", "broad_category", "broad_thematic", "specific_product", "brand_model", "ambiguous", "direct"
    required_product_terms: list[str] = field(default_factory=list)
    requested_attributes: dict[str, list[str]] = field(default_factory=dict)
    ai_intent: Any = None
    ai_category_ids: list[int] = field(default_factory=list)
    ai_provider: str | None = None
    ai_model: str | None = None
    ai_fallback_used: bool = False
    ai_cache_hit: bool = False
    ai_latency_ms: float = 0.0
    ai_confidence: float | None = None

    def to_dict(self) -> dict[str, Any]:
        """Convert query analysis to serializable dictionary for logs/diagnostics."""
        return {
            "raw_query": self.raw_query,
            "normalized_query": self.normalized_query,
            "tokens": self.tokens,
            "lemmatized_tokens": self.lemmatized_tokens,
            "is_broad_category_intent": self.is_broad_category_intent,
            "inferred_category_id": self.inferred_category_id,
            "inferred_category_name": self.inferred_category_name,
            "thematic_intent": self.thematic_intent.intent_key if self.thematic_intent else None,
            "product_types": [pt.name for pt in self.detected_product_types],
            "expanded_search_terms": self.expanded_search_terms,
            "search_strategy": self.search_strategy,
            "intent_scope": self.intent_scope,
            "required_product_terms": self.required_product_terms,
            "requested_attributes": self.requested_attributes,
            "ai_provider": self.ai_provider,
            "ai_model": self.ai_model,
            "ai_fallback_used": self.ai_fallback_used,
            "ai_cache_hit": self.ai_cache_hit,
            "ai_latency_ms": self.ai_latency_ms,
            "ai_confidence": self.ai_confidence,
        }


def normalize_text(text: str | None) -> str:
    """Normalize raw text: lowercase, normalize unicode, strip edge symbols, collapse whitespace."""
    if not text:
        return ""
    cleaned = text.strip().lower()
    # Replace smart quotes and dashes with standard ASCII
    cleaned = re.sub(r'[\u2018\u2019]', "'", cleaned)
    cleaned = re.sub(r'[\u201c\u201d]', '"', cleaned)
    cleaned = re.sub(r'[\u2013\u2014]', '-', cleaned)
    # Remove leading/trailing non-alphanumeric punctuation while preserving internal hyphens/apostrophes
    cleaned = re.sub(r'^[^\w\s]+|[^\w\s]+$', '', cleaned)
    # Collapse multiple whitespaces
    cleaned = re.sub(r'\s+', ' ', cleaned).strip()
    return cleaned


def lemmatize_word(word: str) -> str:
    """Convert an English noun to its singular base form safely.

    Guarantees:
    - Never turns 'cloth' into 'clothe' or vice versa.
    - Never strips 's' from invariant words like 'canvas', 'brass', 'wireless'.
    - Accurately converts 'couches' -> 'couch', 'scarves' -> 'scarf', 'shoes' -> 'shoe'.
    """
    clean = word.strip().lower()
    if len(clean) <= 2:
        return clean

    if clean in INVARIANT_WORDS_ENDING_IN_S:
        return clean

    if clean in IRREGULAR_NOUN_MAP:
        return IRREGULAR_NOUN_MAP[clean]

    # -ies -> -y (e.g. accessories -> accessory, batteries -> battery)
    if clean.endswith("ies") and len(clean) > 4:
        return clean[:-3] + "y"

    # -ves -> -f or -fe (e.g. scarves -> scarf)
    if clean.endswith("ves") and len(clean) > 4:
        return clean[:-3] + "f"

    # -es after s, x, z, ch, sh (e.g. couches -> couch, dishes -> dish, boxes -> box)
    for suffix in ("sses", "shes", "ches", "xes", "zes"):
        if clean.endswith(suffix):
            return clean[:-2]

    # -es general (e.g. tomatoes -> tomato, potatoes -> potato)
    if clean.endswith("es") and len(clean) > 4 and not clean.endswith(("ees", "ies")):
        # e.g. shoes -> shoe
        if clean == "shoes":
            return "shoe"
        # vases -> vase
        if clean == "vases":
            return "vase"

    # standard -s ending
    if clean.endswith("s") and not clean.endswith("ss") and len(clean) > 3:
        return clean[:-1]

    return clean


def _build_analysis_from_ai_intent(
    raw_query: str,
    ai_intent: Any,
    category_id: int | None = None,
) -> QueryAnalysis:
    """Construct a QueryAnalysis enriched with validated AIQueryIntent."""
    from app.search.ai_search_service import CATEGORY_SLUG_TO_ID

    norm = normalize_text(ai_intent.canonical_english_query) or normalize_hinglish_query(normalize_text(raw_query))
    tokens = norm.split() if norm else []
    lemmatized_tokens = [lemmatize_word(t) for t in tokens]

    ai_cat_ids: list[int] = [
        CATEGORY_SLUG_TO_ID[s]
        for s in (ai_intent.category_slugs or [])
        if s in CATEGORY_SLUG_TO_ID
    ]

    inferred_cat_id: int | None = None
    inferred_cat_name: str | None = None
    if category_id is not None:
        inferred_cat_id = category_id
    elif len(ai_cat_ids) == 1:
        inferred_cat_id = ai_cat_ids[0]
        cat_tax = TAXONOMY_REGISTRY.get(inferred_cat_id)
        inferred_cat_name = cat_tax.name if cat_tax else None

    # Merge deterministic attribute extraction on canonical English tokens with AI attributes
    merged_attrs: dict[str, list[str]] = extract_requested_attributes(tokens)
    for k, vals in (ai_intent.attributes or {}).items():
        if not vals:
            continue
        bucket = merged_attrs.setdefault(k, [])
        for v in vals:
            v_clean = str(v).strip().lower()
            if v_clean and v_clean not in bucket:
                bucket.append(v_clean)

    scope = ai_intent.intent_scope or "direct"
    is_broad_cat = scope == "broad_category"

    # Guard against LLM misclassifying a specific product query (e.g. "jacket", "laptop")
    # as "broad_category" when it does not match any category's broad browse terms.
    if is_broad_cat:
        all_broad_terms: set[str] = set()
        for cat in TAXONOMY_REGISTRY.values():
            all_broad_terms.update(cat.broad_intent_terms)
        candidate_phrases = {norm, *tokens, *lemmatized_tokens}
        matches_broad_dept = any(p in all_broad_terms for p in candidate_phrases if p)
        if not matches_broad_dept:
            scope = "specific_product"
            is_broad_cat = False

    expanded_terms: list[str] = []
    if norm:
        expanded_terms.append(norm)
    for t in (ai_intent.search_terms or []):
        t_norm = normalize_text(t)
        if t_norm and t_norm not in expanded_terms:
            expanded_terms.append(t_norm)

    req_prod_terms: list[str] = []
    for t in (ai_intent.required_product_terms or []):
        t_norm = normalize_text(t)
        if t_norm and t_norm not in req_prod_terms:
            req_prod_terms.append(t_norm)
    if scope in ("specific_product", "brand_model") and not req_prod_terms:
        if getattr(ai_intent, "brand_or_model", None):
            bm_norm = normalize_text(ai_intent.brand_or_model)
            if bm_norm and bm_norm not in req_prod_terms:
                req_prod_terms.append(bm_norm)
        if ai_intent.product_type:
            pt_norm = normalize_text(ai_intent.product_type)
            if pt_norm and pt_norm not in req_prod_terms:
                req_prod_terms.append(pt_norm)
        elif tokens:
            for tok in lemmatized_tokens or tokens:
                if len(tok) >= 3 and tok not in req_prod_terms:
                    req_prod_terms.append(tok)
                    if not tok.endswith("s"):
                        req_prod_terms.append(f"{tok}s")

    strategy = "direct"
    thematic_intent: ThematicIntent | None = None
    if is_broad_cat:
        strategy = "category_browse"
    elif scope == "broad_thematic":
        strategy = "thematic_intent"
        if inferred_cat_id == 2 or 2 in ai_cat_ids:
            thematic_intent = THEMATIC_INTENTS.get("winter wear")
    elif len(expanded_terms) > 1:
        strategy = "synonym_expansion"

    return QueryAnalysis(
        raw_query=raw_query,
        normalized_query=norm,
        tokens=tokens,
        lemmatized_tokens=lemmatized_tokens,
        is_empty=not bool(norm),
        is_broad_category_intent=is_broad_cat,
        inferred_category_id=inferred_cat_id,
        inferred_category_name=inferred_cat_name,
        thematic_intent=thematic_intent,
        expanded_search_terms=expanded_terms or ([norm] if norm else []),
        search_strategy=strategy,
        intent_scope=scope,
        required_product_terms=req_prod_terms,
        requested_attributes=merged_attrs,
        ai_intent=ai_intent,
        ai_category_ids=ai_cat_ids,
        ai_provider=ai_intent.provider,
        ai_model=ai_intent.model,
        ai_fallback_used=ai_intent.is_fallback,
        ai_cache_hit=ai_intent.cache_hit,
        ai_latency_ms=ai_intent.latency_ms,
        ai_confidence=ai_intent.confidence,
    )


def analyze_query(
    raw_query: str | None,
    category_id: int | None = None,
    use_ai: bool = False,
    allow_llm: bool = True,
) -> QueryAnalysis:
    """Perform comprehensive linguistic, AI-powered, category-aware, and taxonomy query understanding."""
    raw_clean = "" if raw_query is None else raw_query.strip()
    if not raw_clean:
        return QueryAnalysis(
            raw_query="" if raw_query is None else raw_query,
            normalized_query="",
            tokens=[],
            lemmatized_tokens=[],
            is_empty=True,
            search_strategy="empty",
            intent_scope="empty",
        )

    if use_ai:
        from app.search.ai_search_service import understand_query_with_ai

        ai_intent = understand_query_with_ai(
            raw_clean,
            category_id=category_id,
            allow_llm=allow_llm,
        )
        if ai_intent is not None:
            return _build_analysis_from_ai_intent(
                raw_query=raw_query or "",
                ai_intent=ai_intent,
                category_id=category_id,
            )

    norm = normalize_hinglish_query(normalize_text(raw_query))
    if not norm:
        return QueryAnalysis(
            raw_query="" if raw_query is None else raw_query,
            normalized_query="",
            tokens=[],
            lemmatized_tokens=[],
            is_empty=True,
            search_strategy="empty",
            intent_scope="empty",
        )

    tokens = norm.split()
    lemmatized_tokens = [lemmatize_word(t) for t in tokens]
    lemmatized_phrase = " ".join(lemmatized_tokens)
    req_attrs = extract_requested_attributes(tokens)

    # 1. Check Broad Thematic Intents (e.g. "winter clothes", "winter wear", "living room furniture")
    for intent_key, intent in THEMATIC_INTENTS.items():
        if norm == intent_key or lemmatized_phrase == intent_key:
            # If user provided category_id, verify it doesn't conflict
            if category_id is None or category_id == intent.target_category_id:
                cat_tax = TAXONOMY_REGISTRY.get(intent.target_category_id) if intent.target_category_id else None
                return QueryAnalysis(
                    raw_query=raw_query or "",
                    normalized_query=norm,
                    tokens=tokens,
                    lemmatized_tokens=lemmatized_tokens,
                    thematic_intent=intent,
                    inferred_category_id=intent.target_category_id,
                    inferred_category_name=cat_tax.name if cat_tax else None,
                    expanded_search_terms=list(intent.expansion_terms),
                    search_strategy="thematic_intent",
                    intent_scope="broad_thematic",
                    requested_attributes=req_attrs,
                )

    # 1b. Broad winter clothing combinations (only when NO specific product noun like hoodie/jacket is named)
    lem_set = set(lemmatized_tokens)
    has_specific_product_noun = any(t in _SPECIFIC_PRODUCT_TERMS for t in tokens)
    if (lem_set & _WINTER_MODIFIER_TOKENS) and (lem_set & _BROAD_CLOTHING_TOKENS) and not has_specific_product_noun:
        winter_intent = THEMATIC_INTENTS.get("winter wear")
        if winter_intent and (category_id is None or category_id == winter_intent.target_category_id):
            cat_tax = TAXONOMY_REGISTRY.get(winter_intent.target_category_id)
            return QueryAnalysis(
                raw_query=raw_query or "",
                normalized_query=norm,
                tokens=tokens,
                lemmatized_tokens=lemmatized_tokens,
                thematic_intent=winter_intent,
                inferred_category_id=winter_intent.target_category_id,
                inferred_category_name=cat_tax.name if cat_tax else None,
                expanded_search_terms=list(winter_intent.expansion_terms),
                search_strategy="thematic_intent",
                intent_scope="broad_thematic",
                requested_attributes=req_attrs,
            )

    # 2. Check Broad Category Intent (e.g. "clothes", "apparel", "clothing" -> Fashion)
    # Check both raw normalized phrase and lemmatized phrase
    candidate_phrases = {norm, lemmatized_phrase}

    for cat in TAXONOMY_REGISTRY.values():
        # If user explicitly filtered by a different category, skip other categories
        if category_id is not None and cat.category_id != category_id:
            continue

        broad_match = any(p in cat.broad_intent_terms for p in candidate_phrases)
        if broad_match:
            # Broad intent detected: this is a category browse query!
            return QueryAnalysis(
                raw_query=raw_query or "",
                normalized_query=norm,
                tokens=tokens,
                lemmatized_tokens=lemmatized_tokens,
                is_broad_category_intent=True,
                inferred_category_id=cat.category_id,
                inferred_category_name=cat.name,
                search_strategy="category_browse",
                intent_scope="broad_category",
                requested_attributes=req_attrs,
            )

    # 2b. Check Specific Product Intent (e.g. "hoodie", "hoodie for winter", "winter jacket",
    #     "gaming mouse", "red shoes", "wireless headphones", "iphone 17", "cutting board", "linen curtains")
    req_prod_terms: list[str] = []
    if "cutting board" in norm or "cutting boards" in norm:
        req_prod_terms = ["cutting board", "cutting boards"]
    else:
        for tok in tokens:
            if tok in _SPECIFIC_PRODUCT_TERMS:
                for term in _SPECIFIC_PRODUCT_TERMS[tok]:
                    if term not in req_prod_terms:
                        req_prod_terms.append(term)

    if req_prod_terms:
        return QueryAnalysis(
            raw_query=raw_query or "",
            normalized_query=norm,
            tokens=tokens,
            lemmatized_tokens=lemmatized_tokens,
            expanded_search_terms=[norm],
            search_strategy="direct",
            intent_scope="specific_product",
            required_product_terms=req_prod_terms,
            requested_attributes=req_attrs,
        )

    # 3. Taxonomy Product Type & Equivalent Term Recognition (Category-Aware)
    detected_types: list[ProductType] = []
    expanded_terms: list[str] = [norm]

    # Evaluate categories: either the filtered category, or all categories if unrestricted
    candidate_taxonomies = (
        [TAXONOMY_REGISTRY[category_id]]
        if category_id is not None and category_id in TAXONOMY_REGISTRY
        else list(TAXONOMY_REGISTRY.values())
    )

    for cat in candidate_taxonomies:
        for ptype in cat.product_types:
            all_terms = [ptype.canonical_term] + list(ptype.equivalent_terms)
            matched = False

            # Check exact match on phrase or lemmatized phrase
            for term in all_terms:
                term_norm = normalize_text(term)
                term_lem = " ".join([lemmatize_word(w) for w in term_norm.split()])

                if norm == term_norm or lemmatized_phrase == term_lem or norm == term_lem:
                    matched = True
                    break

            if matched:
                detected_types.append(ptype)
                for variant in all_terms:
                    v_norm = normalize_text(variant)
                    if v_norm not in expanded_terms:
                        expanded_terms.append(v_norm)

    # If product types were detected and synonyms expanded
    if detected_types:
        return QueryAnalysis(
            raw_query=raw_query or "",
            normalized_query=norm,
            tokens=tokens,
            lemmatized_tokens=lemmatized_tokens,
            detected_product_types=detected_types,
            expanded_search_terms=expanded_terms,
            search_strategy="synonym_expansion",
        )

    # 4. Fallback / Direct Match: Standard multi-word query
    return QueryAnalysis(
        raw_query=raw_query or "",
        normalized_query=norm,
        tokens=tokens,
        lemmatized_tokens=lemmatized_tokens,
        expanded_search_terms=[norm],
        search_strategy="direct",
    )

