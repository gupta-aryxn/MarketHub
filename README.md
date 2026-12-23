# MarketHub — AI-Powered Multi-Vendor E-Commerce Platform

[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)
[![Python](https://img.shields.io/badge/Python-3.13-3776AB.svg?logo=python&logoColor=white)](https://www.python.org/)
[![FastAPI](https://img.shields.io/badge/FastAPI-0.115%2B-009688.svg?logo=fastapi&logoColor=white)](https://fastapi.tiangolo.com/)
[![React](https://img.shields.io/badge/React-19-61DAFB.svg?logo=react&logoColor=black)](https://react.dev/)
[![TypeScript](https://img.shields.io/badge/TypeScript-6.0-3178C6.svg?logo=typescript&logoColor=white)](https://www.typescriptlang.org/)
[![PostgreSQL](https://img.shields.io/badge/PostgreSQL-17-4169E1.svg?logo=postgresql&logoColor=white)](https://www.postgresql.org/)
[![Meilisearch](https://img.shields.io/badge/Meilisearch-v1.12-FF5CAA.svg)](https://www.meilisearch.com/)
[![Docker](https://img.shields.io/badge/Docker-Compose-2496ED.svg?logo=docker&logoColor=white)](https://www.docker.com/)

MarketHub is a full-stack, multi-vendor e-commerce marketplace built with **React 19**, **TypeScript**, **Vite**, **FastAPI**, **PostgreSQL 17**, and **Meilisearch v1.12**, enhanced with **Groq** and **Ollama** AI workflows, semantic vector search (`nomic-embed-text:latest`), and a controlled catalog enrichment pipeline.

---

## Table of Contents

- [A. Project Introduction](#a-project-introduction)
- [B. Features](#b-features)
- [C. Technology Stack](#c-technology-stack)
- [D. System Architecture](#d-system-architecture)
- [E. Important Technical Workflows](#e-important-technical-workflows)
- [F. Database Architecture](#f-database-architecture)
- [G. Project Folder Structure](#g-project-folder-structure)
- [H. Installation and Local Setup](#h-installation-and-local-setup)
- [I. Environment Variables](#i-environment-variables)
- [J. Testing and Quality](#j-testing-and-quality)
- [K. Security](#k-security)
- [L. Current Limitations and Pending Features](#l-current-limitations-and-pending-features)
- [M. Deployment](#m-deployment)
- [N. Screenshots](#n-screenshots)
- [O. License and Contribution](#o-license-and-contribution)

---

## A. Project Introduction

### Overview
MarketHub is a production-oriented multi-vendor online marketplace where independent merchants apply to open storefronts, manage catalogs and inventory, and fulfill customer orders under platform-level administrative governance.

### Problem It Solves
Standard single-vendor store templates break down when multiple independent sellers share one storefront: concurrent checkouts can oversell shared inventory, sellers must be strictly isolated to their own products and order line items, and search indexes drift out of sync with relational database transactions. MarketHub addresses these problems with row-level database locking, per-seller order item isolation, a transactional search sync outbox, and an AI-assisted catalog enrichment pipeline with factual grounding checks.

### Project Objectives
- Deliver distinct, role-isolated portals for **Buyers**, **Sellers**, and **Admins** in a unified monorepo.
- Guarantee transactional integrity during multi-vendor checkout, stock deduction, cancellations, and returns.
- Provide resilient 3-tier product search (Meilisearch keyword + semantic vector similarity + PostgreSQL fallback).
- Integrate practical AI capabilities (PDP Q&A, product comparison, trend intelligence, and safe catalog enrichment) without risking unverified data on live listings.

### Multi-Vendor Marketplace Concept
- A single parent `Order` can contain items from multiple sellers; MarketHub splits fulfillment into per-seller `OrderItem` groups so each merchant only sees and fulfills their own items.
- Merchants cannot list products until an administrator reviews and approves their `SellerApplication`.

### Key Highlights
- **201** API route decorators across **19** FastAPI domain routers (`backend/app/api/router.py`).
- **36** SQLAlchemy 2.0 ORM table models backed by **30** Alembic migrations.
- **INR (`₹`)** currency formatting (`frontend/src/shared/utils/currency.ts`) and reload-free Light/Dark theme switching (`ThemeContext`).

---

## B. Features

### Buyer Portal (`frontend/src/portals/storefront/`)
- **Authentication & Account Management:** Email/password signup and login, Google OAuth 2.0 sign-in, password reset via verification codes, and saved shipping address book (`AuthModal`, `AddressManagementModal`).
- **Product Browsing & Search:** Dynamic homepage sections, category pages (`/category/:slug`), public merchant storefronts (`/store/:id`), and hybrid keyword + semantic search (`/search`).
- **Product Details & Variants:** Product Detail Pages (`/product/:id`) with variant selection, buyer reviews and helpfulness votes, *"Ask AI About This Product"*, and side-by-side product comparison (`ProductCompareModal`).
- **Cart & Wishlist:** Slide-over cart drawer (`CartDrawer`) with stock/quantity synchronization and a persistent wishlist (`/wishlist`).
- **Multi-Vendor Checkout:** Checkout summary grouped by seller (`POST /api/checkout/summary`), idempotency key protection, and atomic multi-seller order creation (`CheckoutModal`, `POST /api/orders`).
- **Orders & Tracking:** Order history and status tracking across `BuyerOrdersModal` (`GET /api/orders`, `GET /api/orders/{order_id}`).
- **Returns & Exchange Requests:** Order cancellation (`POST /api/orders/{order_id}/cancel`), item-level return/exchange requests with evidence image uploads (`POST /api/orders/items/{order_item_id}/return`), and return tracking.
- **Deals & Offers:** Active seller deals and discount discovery (`/deals`, `GET /api/deals`).

### Seller Portal (`frontend/src/portals/seller/`)
- **Seller Registration & Application Status:** Multi-step onboarding (`SellerRegistrationPage`, `POST /api/seller/apply`) and restricted status shell (`SellerApplicationStatusShell`, `/seller/application-status`) for `DRAFT`, `PENDING`, and `REJECTED` states.
- **Admin Approval Gate:** Access to merchant catalog and fulfillment endpoints is enforced server-side via `get_current_approved_seller`.
- **Product & Inventory Management:** Create/edit/deactivate products, upload multiple images, manage variants, adjust stock with `InventoryAdjustment` audit trails, and view inventory forecasting.
- **Bulk Price Updates:** Preview and apply bulk price changes across catalog items (`POST /api/seller/products/bulk-price-preview`, `POST /api/seller/products/bulk-price-update`).
- **Order Fulfillment:** View seller-scoped order items (`GET /api/seller/orders`) and update fulfillment status (`PATCH /api/seller/orders/{order_item_id}/fulfillment`).
- **Returns & Refund Management:** Review return requests, schedule pickups, record inspections, dispatch replacements, and process refunds (`SellerReturnsTab`, `SellerRefundsTab`).
- **Seller Analytics & Support:** Overview KPIs, sales/profitability/shipping/demand/customer insights, activity history, notifications, and buyer inquiry replies.

### Admin Portal (`frontend/src/portals/admin/`)
- **Seller Application Approval & Rejection:** Review pending merchant applications (`GET /api/admin/seller-applications`, `PATCH /api/admin/seller-applications/{application_id}`) with configurable reapplication cooldowns.
- **Product Moderation:** Inspect, approve, or suspend seller listings (`AdminSellerProductsTab`, `AdminProductInspectModal`).
- **Category & Offer Management:** Manage marketplace taxonomy (`AdminCategoriesTab`) and seller offers/deals (`AdminOffersTab`).
- **Order, Return & Review Management:** Platform-wide order oversight (`AdminOrdersTab`), return resolution (`AdminReturnsTab`), and review moderation (`AdminReviewsTab`).
- **Homepage, Trending & Ranking Management:** Configure homepage sections and trigger/monitor `homepage_rankings_cache` and `trending_now_cache` refreshes (`POST /api/admin/homepage/rankings/refresh`, `POST /api/admin/homepage/trending/refresh`).
- **Audit Logs, Support & Platform Settings:** Immutable `AdminAuditLog` viewer (`AdminAuditLogsTab`), support query resolution (`AdminQueriesTab`), notification monitoring, user management, and `PlatformSetting` controls.

---

## C. Technology Stack

| Layer | Technologies |
|---|---|
| **Frontend** | React 19 (`^19.3.1`), TypeScript (`~6.0.3`), Vite (`^8.3.4`), Vanilla CSS custom properties (`variables.css`), ESLint 10, Vitest (`^5.1.2`), Playwright (`^1.65.2`) |
| **Backend** | Python 3.13, FastAPI (`>=0.115.0`), SQLAlchemy 2.0 (`>=2.0.30`), Pydantic v2 (`>=2.8.0`), Alembic (`>=1.13.0`), Uvicorn (`>=0.30.0`), PyJWT (`>=2.10.0`), Argon2id (`pwdlib[argon2]`, `argon2-cffi`), SlowAPI, `google-auth`, `aiosmtplib` |
| **Database & Infrastructure** | PostgreSQL 17 (Alpine, `psycopg` v3), Meilisearch `v1.12`, Docker & Docker Compose, Nginx |
| **AI & Search** | Groq API (`openai/gpt-oss-120b` default), Ollama (`qwen3:4b` LLM fallback, `nomic-embed-text:latest` 768-d embeddings), Hybrid RRF keyword + semantic search, PDP AI Q&A/comparison, Trend Intelligence, 3-phase Product Enrichment |

---

## D. System Architecture

MarketHub is organized as a monorepo with a React SPA frontend, a modular FastAPI backend, embedded background worker threads, and containerized infrastructure.

```mermaid
flowchart TB
    Browser["User Browser (Buyer / Seller / Admin)"]
    Nginx["Nginx / Vite Dev Server (Port 80 / 5173)"]
    API["FastAPI Backend (Port 8000, 19 Domain Routers)"]
    PG[("PostgreSQL 17 (36 ORM Tables)")]
    Meili[("Meilisearch v1.12 (products index)")]
    SyncWorker["EmbeddedSearchSyncWorkerThread (SKIP LOCKED Outbox)"]
    RankWorker["EmbeddedHomepageRankingWorkerThread"]
    LLM["Groq API (Primary) / Ollama (qwen3:4b & nomic-embed-text)"]
    SMTP["Brevo SMTP (aiosmtplib)"]

    Browser --> Nginx
    Nginx -->|/api & /uploads| API
    API -->|SQLAlchemy 2.0| PG
    API -->|Keyword Search| Meili
    API -->|AI & Embeddings| LLM
    API -->|Transactional Email| SMTP
    SyncWorker -->|Polls search_sync_outbox| PG
    SyncWorker -->|Upsert / Delete Docs| Meili
    RankWorker -->|Refreshes homepage_rankings_cache| PG
```

### Monorepo Component Breakdown
- **Frontend Portals (`frontend/src/portals/`):** Role-specific views in `storefront/`, `seller/`, and `admin/`, sharing auth, user, support, and theme services from `frontend/src/shared/`.
- **Backend API (`backend/app/api/`):** [router.py](backend/app/api/router.py) mounts 19 domain routers: `system`, `auth`, `user`, `products`, `categories`, `search`, `cart`, `wishlist`, `addresses`, `orders`, `checkout`, `seller`, `admin`, `stores`, `homepage`, `deals`, `support`, `webhooks`, and `telemetry`.
- **Database & ORM (`backend/app/models/`, `backend/app/db/session.py`):** SQLAlchemy 2.0 declarative models with Alembic versioned migrations.
- **Background Workers (`backend/app/workers/`):** Started in [main.py](backend/app/main.py) on app startup (disabled automatically when `TESTING` is active).
- **AI & Search Services (`backend/app/services/`, `backend/app/search/`):** Decoupled search retrievers, query understanding, embedding generation, PDP AI, trend scoring, and staged catalog enrichment.

---

## E. Important Technical Workflows

### 1. Authentication & RBAC
- Passwords are hashed with Argon2id via `PasswordHash.recommended()` in [security.py](backend/app/core/security.py).
- `create_access_token` issues HS256 JWTs containing `sub`, `iat`, `exp`, and a unique `jti`.
- On logout, `revoke_token` persists the token hash and `jti` to `revoked_tokens` and purges expired records.
- `get_current_user` in [dependencies.py](backend/app/core/dependencies.py) rejects revoked tokens, suspended/deleted accounts, and tokens issued at or before `tokens_revoked_at` or `password_changed_at`.
- `get_current_admin` and `get_current_approved_seller` enforce `ADMIN` and `APPROVED` seller privileges.

### 2. Seller Application & Approval
- A registered user submits store/KYC details via `POST /api/seller/apply` (`DRAFT` or `PENDING`).
- Until approved, `/seller` routes render `SellerApplicationStatusShell` and merchant endpoints return `403 Forbidden`.
- Admins review applications via `PATCH /api/admin/seller-applications/{application_id}`. Rejected applications enforce a configurable cooldown (`SELLER_REAPPLICATION_COOLDOWN_DAYS`, default `30`).

### 3. Multi-Vendor Checkout & Inventory Management
```mermaid
sequenceDiagram
    participant Buyer
    participant OrdersAPI as POST /api/orders
    participant DB as PostgreSQL (Transaction)
    participant Outbox as search_sync_outbox

    Buyer->>OrdersAPI: Submit checkout + Idempotency-Key
    OrdersAPI->>DB: Check existing order by idempotency_key
    OrdersAPI->>DB: Lock Product & ProductVariant rows (FOR UPDATE)
    DB-->>OrdersAPI: Validate sellable status & available_stock >= qty
    OrdersAPI->>DB: Create 1 Order + per-seller OrderItem rows
    OrdersAPI->>DB: Deduct stock & insert InventoryAdjustment logs
    OrdersAPI->>Outbox: Enqueue SYNC_PRODUCT (same transaction)
    OrdersAPI->>DB: Commit transaction
    OrdersAPI-->>Buyer: 201 Created (OrderResponse)
```
- Cancellations and approved returns restore stock atomically via `_restore_order_item_inventory` in [order_service.py](backend/app/services/order_service.py) using `with_for_update()` and record positive `InventoryAdjustment` entries.

### 4. Search Synchronization & Outbox Processing
- Catalog mutations (`create`, `update`, `delete`, stock adjustments, offer changes, moderation) call `enqueue_product_sync` or `enqueue_product_removal` in [search_sync.py](backend/app/search/search_sync.py) **before** `db.commit()`.
- `EmbeddedSearchSyncWorkerThread` in [search_sync_worker.py](backend/app/workers/search_sync_worker.py) polls `search_sync_outbox` using `SELECT ... FOR UPDATE SKIP LOCKED`, batches updates to Meilisearch, and retries failures with exponential backoff (`min(300, 2 ** retry_count)` seconds) up to `max_retries` before marking dead-letter jobs.

### 5. Hybrid Search & PostgreSQL Fallback
- `HybridSearchRetriever.search` in [search_service.py](backend/app/search/search_service.py) combines:
  1. **Meilisearch Keyword Retrieval** (typo-tolerant, taxonomy synonyms, `is_in_stock = true` filter).
  2. **Dense Vector Semantic Retrieval** (768-d `ProductEmbedding` JSONB vectors via Ollama `nomic-embed-text:latest`).
  3. **Reciprocal Rank Fusion (RRF)** to merge keyword and semantic rankings.
- If Meilisearch is unreachable or raises an exception, `HybridSearchRetriever` transparently falls back to `PostgresqlRetriever.search` (`search_mode="postgresql_fallback"`).

### 6. AI Product Enrichment & Controlled Publishing
- **Phase 1 (Classification & Validation):** `product_classification_service.py` routes items to `CATALOG_BASED_AI`, `EXTERNAL_RESEARCH`, or `MANUAL_REVIEW`. `product_enrichment_validator.py` runs 9 factual grounding checks (`PASSED`, `WARNING`, `FAILED`).
- **Phase 2 (Staging):** `enrich_catalog_batch.py` stages proposals into `product_enrichment_drafts` without altering live `products`.
- **Phase 3 (Controlled Publishing):** `cli/publish_enrichment_drafts.py` publishes only `PENDING_REVIEW` + `PASSED` drafts, updates `description` and non-conflicting `specifications` (never `price`, `stock_quantity`, `is_active`, or `moderation_status`), enqueues `SYNC_PRODUCT`, and supports `--rollback`.

### 7. Trending & Homepage Ranking
- `EmbeddedHomepageRankingWorkerThread` ([ranking_worker.py](backend/app/workers/ranking_worker.py)) periodically refreshes `homepage_rankings_cache` (`RANKING_WORKER_INTERVAL_SECONDS`, default `900s`).
- `trending_engine_service.py` and `trend_ai_service.py` aggregate demand telemetry (`product_demand_events`, `search_demand_events`) into `trending_now_cache`.

---

## F. Database Architecture

- **Engine:** PostgreSQL 17 (`psycopg` v3 driver) managed via SQLAlchemy 2.0 (`backend/app/db/session.py`).
- **Schema Scale (Verified):** **36** ORM table models (`__tablename__`) across `backend/app/models/*.py` and **30** versioned Alembic migration scripts in `backend/alembic/versions/`.
- **Model Groups:**
  - **Users & Auth:** `User`, `SellerApplication`, `RevokedToken`, `PasswordResetToken`, `VerificationCode`, `UserAddress`.
  - **Catalog & Enrichment:** `Category`, `Product`, `ProductVariant`, `ProductReview`, `ProductReviewVote`, `InventoryAdjustment`, `SellerOffer`, `ProductEmbedding`, `ProductEnrichmentDraft`.
  - **Commerce & Returns:** `Cart`, `CartItem`, `Wishlist`, `WishlistItem`, `Order`, `OrderItem`, `ReturnRequest`, `ReturnPickup`, `ReturnTrackingEvent`, `RefundRequest`.
  - **Platform, Search & Telemetry:** `SupportQuery`, `SupportQueryReply`, `PlatformSetting`, `AdminAuditLog`, `SellerNotification`, `SellerAuditLog`, `HomepageRankingsCache`, `TrendingNowCache`, `SearchSyncOutbox`, `ProductDemandEvent`, `SearchDemandEvent`.
- **Transaction & Migration Management:**
  - Critical inventory and outbox operations run inside single SQLAlchemy transactions with `with_for_update()` / `with_for_update(skip_locked=True)`.
  - Schema changes are applied via `alembic upgrade head` (and automatically on container start when `RUN_MIGRATIONS_ON_START=true` in `backend/docker-entrypoint.sh`).

---

## G. Project Folder Structure

```text
MarketHub/
├── .github/
│   └── workflows/
│       ├── backend-ci.yml              # Ruff lint, pytest unit/integration, Postgres concurrency job
│       └── frontend-ci.yml             # ESLint, Vitest, tsc + Vite build, Playwright E2E
├── backend/
│   ├── alembic/
│   │   ├── env.py
│   │   └── versions/                   # 30 Alembic migration scripts
│   ├── app/
│   │   ├── api/
│   │   │   ├── router.py               # Central router mounting 19 domain routers
│   │   │   └── routes/                 # addresses, admin, auth, cart, categories, checkout, deals, etc.
│   │   ├── core/                       # config.py, dependencies.py, security.py
│   │   ├── db/session.py               # SQLAlchemy engine, SessionLocal, Base, get_db
│   │   ├── integrations/               # email_templates.py, notifications.py, shipping_providers.py
│   │   ├── models/                     # 36 SQLAlchemy ORM models
│   │   ├── schemas/                    # Pydantic v2 request/response schemas
│   │   ├── search/                     # hybrid search, Meilisearch client, embeddings, outbox sync
│   │   ├── services/                   # cart, order, offer, AI, enrichment, trending, ranking services
│   │   ├── workers/                    # search_sync_worker.py, ranking_worker.py
│   │   └── main.py                     # FastAPI app entrypoint & embedded worker lifecycle
│   ├── cli/                            # create_admin, publish_enrichment_drafts, reindex/reconcile, seed_*
│   ├── scripts/                        # Catalog audit & helper scripts
│   ├── tests/                          # 101 test_*.py files (795 collected tests)
│   ├── Dockerfile
│   ├── docker-entrypoint.sh
│   ├── pyproject.toml                  # Pytest, Ruff & Mypy configuration
│   └── requirements.txt
├── frontend/
│   ├── public/                         # Static assets
│   ├── src/
│   │   ├── app/                        # App.tsx root orchestrator
│   │   ├── portals/
│   │   │   ├── admin/                  # Admin portal routes, layout, pages, components
│   │   │   ├── seller/                 # Seller onboarding, dashboard, components
│   │   │   └── storefront/             # Buyer catalog, PDP, cart, checkout, orders, wishlist
│   │   ├── shared/                     # Auth, user/support services, ThemeContext, shared UI/utils
│   │   └── styles/                     # variables.css, global.css, component stylesheets
│   ├── tests/
│   │   ├── unit/                       # Vitest unit tests
│   │   ├── integration/                # Vitest integration tests
│   │   └── e2e/                        # Playwright E2E tests (markethub.spec.ts)
│   ├── Dockerfile
│   ├── nginx.conf
│   ├── package.json
│   └── vite.config.ts
├── infrastructure/
│   ├── docker/
│   │   ├── docker-compose.yml          # Development stack
│   │   └── docker-compose.prod.yml     # Production stack (Nginx + isolated data network)
│   └── scripts/                        # PostgreSQL backup scripts (schema managed via backend/alembic)
├── .env.example
├── backend/.env.example
├── LICENSE
└── README.md
```

---

## H. Installation and Local Setup

### Prerequisites
- **Docker & Docker Compose** (recommended), or local **Python 3.11+ (3.13 used in CI)**, **Node.js 22+**, **PostgreSQL 17**, and **Meilisearch v1.12**.
- Optional for AI features: **Groq API key** and/or local **Ollama** (`qwen3:4b`, `nomic-embed-text:latest`).

### 1. Clone the Repository
```bash
git clone https://github.com/Aryxn-Gupta/MarketHub.git
cd MarketHub
```

### 2. Configure Environment Files
```bash
# Root environment for Docker Compose
cp .env.example .env

# Backend environment
cp backend/.env.example backend/.env
```
Populate required values (especially `POSTGRES_PASSWORD`, `JWT_SECRET_KEY`, `SECRET_KEY`, and `MEILI_MASTER_KEY`).

### 3. Option A — Docker Development Setup (Recommended)
```bash
docker compose -f infrastructure/docker/docker-compose.yml --env-file .env build
docker compose -f infrastructure/docker/docker-compose.yml --env-file .env up -d
```
- **Frontend (Vite HMR):** `http://localhost:5173`
- **Backend API:** `http://localhost:8000`
- **Swagger UI / ReDoc:** `http://localhost:8000/docs` and `http://localhost:8000/redoc`
- **PostgreSQL:** `localhost:5433` (host) / `postgres:5432` (internal)
- **Meilisearch:** `http://localhost:7700`

### 4. Database Migrations & Admin Bootstrap
```bash
# Inside Docker
docker compose -f infrastructure/docker/docker-compose.yml exec backend alembic upgrade head
docker compose -f infrastructure/docker/docker-compose.yml exec backend python -m cli.create_admin
```

### 5. Option B — Local Startup (Without Docker)

**Backend:**
```bash
cd backend
python -m venv .venv
# Windows PowerShell: .\.venv\Scripts\Activate.ps1
# macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt
alembic upgrade head
python -m cli.create_admin
uvicorn app.main:app --host 127.0.0.1 --port 8000 --reload
```

**Frontend:**
```bash
cd frontend
npm ci
npm run dev
```

---

## I. Environment Variables

All templates are defined in [.env.example](.env.example) and [backend/.env.example](backend/.env.example). Never commit `.env` or `backend/.env`.

### Database
| Variable | Purpose |
|---|---|
| `POSTGRES_DB`, `POSTGRES_USER`, `POSTGRES_PASSWORD`, `POSTGRES_HOST_PORT` | Docker PostgreSQL container settings and host port mapping (`5433` default in dev) |
| `DATABASE_URL` | SQLAlchemy PostgreSQL connection string (`postgresql+psycopg://...`) |
| `POSTGRES_PASSWORD_URL_ENCODED` | URL-encoded password used by `docker-compose.prod.yml` |

### Authentication & Security
| Variable | Purpose |
|---|---|
| `JWT_SECRET_KEY`, `SECRET_KEY` | Signing secret for JWT tokens (min 32 characters required) |
| `ALGORITHM`, `ACCESS_TOKEN_EXPIRE_MINUTES` | JWT algorithm (`HS256`) and token TTL (`30`–`60` minutes) |
| `RATE_LIMIT_LOGIN`, `RATE_LIMIT_SIGNUP`, `RATE_LIMIT_DEFAULT` | SlowAPI rate limits (`10/minute`, `5/minute`, `100/minute`) |
| `TRUSTED_PROXY_CIDRS` | Comma-separated trusted proxy CIDRs for `X-Forwarded-For` parsing |
| `CORS_ORIGINS` | Allowed frontend origins |
| `ADMIN_NAME`, `ADMIN_EMAIL`, `ADMIN_PASSWORD` | Initial admin bootstrap credentials for `cli/create_admin.py` |
| `SELLER_REAPPLICATION_COOLDOWN_DAYS` | Cooldown days after seller rejection (default `30`) |

### Google OAuth & Webhooks
| Variable | Purpose |
|---|---|
| `GOOGLE_CLIENT_ID` | Backend Google OAuth 2.0 token verification client ID |
| `VITE_GOOGLE_CLIENT_ID` | Frontend Google OAuth 2.0 client ID |
| `SHIPROCKET_WEBHOOK_SECRET` | `X-API-Key` shared secret for `POST /api/webhooks/returns/tracking` |

### Email (Brevo & Generic SMTP)
| Variable | Purpose |
|---|---|
| `BREVO_SMTP_HOST`, `BREVO_SMTP_PORT`, `BREVO_SMTP_LOGIN`, `BREVO_SMTP_KEY` | Primary Brevo SMTP relay credentials |
| `BREVO_SENDER_EMAIL`, `BREVO_SENDER_NAME` | Sender identity for transactional emails |
| `SMTP_HOST`, `SMTP_PORT`, `SMTP_USER`, `SMTP_PASSWORD`, `SMTP_FROM_EMAIL`, `SMTP_TLS` | Optional generic SMTP fallback |

### AI Providers
| Variable | Purpose |
|---|---|
| `LLM_MAIN_PROVIDER`, `LLM_FALLBACK_PROVIDER` | Primary (`groq`) and fallback (`ollama`) LLM providers |
| `GROQ_API_KEY`, `GROQ_MODEL`, `GROQ_BASE_URL`, `GROQ_TIMEOUT_SECONDS` | Groq API credentials and model (`openai/gpt-oss-120b`) |
| `OLLAMA_BASE_URL`, `OLLAMA_MODEL`, `OLLAMA_GEN_MODEL` | Local Ollama endpoint and model (`qwen3:4b`) |
| `NVIDIA_API_KEY`, `NVIDIA_BASE_URL` | Optional NVIDIA API provider |
| `GEMINI_API_KEY`, `OPENAI_API_KEY` | Optional alternative embedding/AI keys |

### Search & Embeddings
| Variable | Purpose |
|---|---|
| `MEILI_HOST`, `MEILI_MASTER_KEY`, `MEILI_INDEX`, `MEILI_HOST_PORT` | Meilisearch connection and index configuration |
| `ENABLE_MEILISEARCH_AUTO_INIT` | Auto-initialize `products` index on startup |
| `ENABLE_SEMANTIC_SEARCH`, `EMBEDDING_PROVIDER`, `EMBEDDING_MODEL`, `EMBEDDING_DIMENSIONS`, `OLLAMA_EMBED_MODEL` | Vector search settings (`ollama`, `nomic-embed-text:latest`, `768`) |
| `SEMANTIC_MIN_SIMILARITY`, `HYBRID_SEARCH_STRATEGY`, `HYBRID_RRF_K`, `HYBRID_WEIGHT_KEYWORD`, `HYBRID_WEIGHT_SEMANTIC` | Hybrid RRF search tuning parameters |

### Background Workers & Frontend
| Variable | Purpose |
|---|---|
| `ENABLE_EMBEDDED_SEARCH_WORKER`, `SEARCH_SYNC_WORKER_INTERVAL_SECONDS`, `SEARCH_SYNC_WORKER_BATCH_SIZE` | Embedded `SearchSyncOutbox` worker controls |
| `ENABLE_EMBEDDED_RANKING_WORKER`, `RANKING_WORKER_INTERVAL_SECONDS` | Embedded `HomepageRankingWorker` schedule (`900s`) |
| `RUN_MIGRATIONS_ON_START` | Run `alembic upgrade head` automatically in `docker-entrypoint.sh` |
| `VITE_API_BASE_URL`, `VITE_API_URL` | Frontend API base URL (`http://localhost:8000`) |

---

## J. Testing and Quality

### Commands

**Backend (`backend/`):**
```bash
# Lint
ruff check .

# Format check
ruff format --check app tests

# CI unit & integration suite (excludes live Postgres/Meilisearch/Groq/SMTP tests)
pytest tests/ \
  --ignore=tests/test_postgres_concurrency.py \
  --ignore=tests/test_groq.py \
  --ignore=tests/test_groq_llm_integration.py \
  --ignore=tests/test_email_integration.py \
  --ignore=tests/test_meilisearch_client.py \
  --ignore=tests/test_meilisearch_outbox_resilience.py \
  --ignore=tests/test_reconciliation.py \
  --ignore=tests/test_reindex.py \
  --ignore=tests/test_search_service.py \
  --ignore=tests/test_search_sync.py \
  --ignore=tests/test_search_accuracy.py \
  --ignore=tests/test_search_relevance.py \
  --ignore=tests/test_search_optimization_phase_1.py \
  --ignore=tests/search/test_search_compatibility.py \
  --ignore=tests/search/test_index_sync.py \
  --ignore=tests/search/test_meilisearch_200.py \
  --ignore=tests/search/test_search_relevance_fixes.py \
  --ignore=tests/test_intelligent_discovery.py \
  --ignore=tests/test_persistent_outbox.py \
  --ignore=tests/test_stage_7_e2e_audit.py \
  --ignore=tests/test_phase_1_verification.py \
  -q --tb=short
```

**Frontend (`frontend/`):**
```bash
npm run lint
npm test
npm run build
npm run test:e2e
```

### Latest Audited Verification Results

| Check | Result | Notes |
|---|---|---|
| **Backend Ruff Lint** (`ruff check .`) | **Passed** | All checks passed |
| **Backend Ruff Format Check** (`ruff format --check app tests`) | **Failed** | 172 files require formatting (35 already formatted); not gated in CI |
| **Backend Pytest** (CI-filtered suite) | **615 passed, 0 failed** | 795 tests collected across 101 files; 180 external-service/Postgres-concurrency tests excluded |
| **Frontend ESLint** (`npm run lint`) | **Passed** | Exit code 0 |
| **Frontend Vitest** (`npm test`) | **12 passed, 0 failed** | 5 unit/integration test files |
| **Frontend Production Build** (`npm run build`) | **Passed** | `tsc -b && vite build` transformed 144 modules |
| **Playwright E2E** (`npm run test:e2e`) | **Not Run** | 3 tests exist in `frontend/tests/e2e/markethub.spec.ts` |

---

## K. Security

- **Password Hashing:** Argon2id (`pwdlib` / `argon2-cffi`).
- **JWT Sessions & Revocation:** HS256 JWTs with unique `jti` claims, persistent `RevokedToken` blocklist on logout, and automatic rejection of tokens issued prior to `tokens_revoked_at` or `password_changed_at`.
- **Role-Based Access Control:** Strict separation of `BUYER`, `SELLER` (must hold an `APPROVED` `SellerApplication`), and `ADMIN` routes.
- **Rate Limiting & Proxy Validation:** SlowAPI rate limiting on auth/public endpoints (`RATE_LIMIT_LOGIN`, `RATE_LIMIT_SIGNUP`, `RATE_LIMIT_DEFAULT`) with `TRUSTED_PROXY_CIDRS` validation before trusting `X-Forwarded-For`.
- **Webhook Verification:** Constant-time HMAC comparison (`hmac.compare_digest`) against `SHIPROCKET_WEBHOOK_SECRET`.
- **Environment-Based Secrets:** `.env` and `backend/.env` are gitignored; `JWT_SECRET_KEY` is mandatory at backend startup.
- **Production Network Isolation:** `docker-compose.prod.yml` enforces required secrets (`:?`) and isolates PostgreSQL and Meilisearch on an internal Docker network without host port bindings.

**Deployment Consideration:** Nginx in `docker-compose.prod.yml` listens on HTTP port `80` only. Place an external TLS-terminating reverse proxy or load balancer in front of port `80` in production.

---

## L. Current Limitations and Pending Features

1. **Online Prepaid Payment Gateway Pending:** `POST /api/orders` and `CheckoutModal.tsx` support `COD` and `PREPAID_PENDING`, but no live payment gateway (such as Razorpay or Stripe) is integrated to process online payments or transition `PREPAID_PENDING` to `PAID`.
2. **Newsletter Subscription Not Implemented:** `NewsletterSection.tsx` is mounted in `StorefrontRoutes.tsx` but returns `null` until a backend newsletter endpoint and database model are implemented.
3. **Playwright E2E Tests Not Run in Audit:** The 3 Playwright tests in `frontend/tests/e2e/markethub.spec.ts` were not executed during the latest audit.
4. **Live External Services Not Verified in Audit:** Live Meilisearch indexing/search, PostgreSQL `FOR UPDATE` concurrency tests, Groq/Ollama LLM calls, and Brevo SMTP email delivery were excluded in the sandboxed audit run.
5. **Backend Formatting Drift:** `ruff format --check app tests` currently reports 172 files needing formatting.

---

## M. Deployment

- **Development (`infrastructure/docker/docker-compose.yml`):** Runs PostgreSQL 17, Meilisearch v1.12, FastAPI (with dev fallback defaults for local convenience), and Vite HMR.
- **Production (`infrastructure/docker/docker-compose.prod.yml`):**
  - Builds and serves the React SPA via **Nginx** (`frontend/nginx.conf`), reverse-proxying `/api/` and `/uploads/` to `backend:8000`.
  - Runs PostgreSQL and Meilisearch on an isolated `markethub-network-prod` bridge network with no exposed host ports.
  - Requires `POSTGRES_PASSWORD`, `POSTGRES_PASSWORD_URL_ENCODED`, `MEILI_MASTER_KEY`, `JWT_SECRET_KEY`, and `SECRET_KEY` to be explicitly provided.
  - Terminates HTTP on port `80`; configure external HTTPS/TLS termination before public traffic.

```bash
docker compose -f infrastructure/docker/docker-compose.prod.yml --env-file .env build
docker compose -f infrastructure/docker/docker-compose.prod.yml --env-file .env up -d
docker compose -f infrastructure/docker/docker-compose.prod.yml --env-file .env ps
```

---

## N. Screenshots

> **Note:** No UI screenshots are currently tracked in the repository. Add captured screenshots under `docs/screenshots/` and update the placeholders below when ready.

| View | Preview |
|---|---|
| **Buyer Storefront & Search** | *Placeholder: `docs/screenshots/storefront.png`* |
| **Product Detail Page & Ask AI** | *Placeholder: `docs/screenshots/pdp-ai.png`* |
| **Seller Console & Analytics** | *Placeholder: `docs/screenshots/seller-console.png`* |
| **Admin Moderation & Rankings** | *Placeholder: `docs/screenshots/admin-portal.png`* |

---

## O. License and Contribution

- **License:** Distributed under the **MIT License**. See [LICENSE](LICENSE) for full text.
- **Issues & Bug Reports:** Report issues via [GitHub Issues](https://github.com/Aryxn-Gupta/MarketHub/issues).
- **Contributing:**
  1. Fork the repository and create a feature branch from `main`.
  2. Follow the setup instructions in [Section H](#h-installation-and-local-setup).
  3. Run `ruff check .` and `pytest` (backend) and `npm run lint`, `npm test`, and `npm run build` (frontend) before opening a pull request.
