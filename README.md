# MarketHub — Multi-Vendor E-Commerce Platform

MarketHub is a full-stack, multi-vendor e-commerce marketplace built with **React 19**, **TypeScript**, **Vite**, **FastAPI**, **PostgreSQL 17**, and **Meilisearch v1.12**, enhanced with **Groq** + **Ollama** AI workflows, semantic vector search (`nomic-embed-text:latest`), and a controlled catalog enrichment pipeline.

---

## Table of Contents

1. [Project Overview & Key Capabilities](#1-project-overview--key-capabilities)
2. [User Roles & Access Control (RBAC)](#2-user-roles--access-control-rbac)
3. [Technology Stack](#3-technology-stack)
4. [System Architecture & Data Flow](#4-system-architecture--data-flow)
5. [Repository & Folder Structure](#5-repository--folder-structure)
6. [API & Database Architecture](#6-api--database-architecture)
7. [Environment Configuration](#7-environment-configuration)
8. [Docker Setup & Deployment (Recommended)](#8-docker-setup--deployment-recommended)
9. [Local Development Setup (Without Docker)](#9-local-development-setup-without-docker)
10. [Database Migrations, Backups & Admin Bootstrap](#10-database-migrations-backups--admin-bootstrap)
11. [Authentication & Security](#11-authentication--security)
12. [Search, Meilisearch, Embeddings & AI Architecture](#12-search-meilisearch-embeddings--ai-architecture)
13. [Product Enrichment Engine (Phases 1–3)](#13-product-enrichment-engine-phases-13)
14. [Background Workers & Integrations](#14-background-workers--integrations)
15. [Testing & Quality Assurance](#15-testing--quality-assurance)
16. [Seller Console Design System](#16-seller-console-design-system)

---

## 1. Project Overview & Key Capabilities

- **Multi-Vendor Storefront:** Editorial storefront with dynamic homepage curation, trending/personalized discovery, deals, category browsing, public merchant storefronts (`/store`), product detail pages (PDPs) with variants, and buyer reviews.
- **End-to-End Commerce:** Slide-over cart with quantity/stock synchronization, wishlist, address book, multi-vendor checkout with atomic `with_for_update()` inventory deduction, order tracking, cancellations, and return/pickup/refund workflows.
- **Hybrid Search & AI:** Sub-50ms Meilisearch keyword/faceted search combined with dense vector semantic search (768-d embeddings), automatic PostgreSQL fallback, AI-assisted product Q&A and product comparison on PDPs, and an AI catalog enrichment pipeline.
- **INR Localization (`₹`):** Consistent Indian Rupee (`₹`) formatting across storefronts, carts, orders, seller analytics, and admin KPIs via `frontend/src/shared/utils/currency.ts` (`formatPrice`).
- **Light & Dark Mode:** Instant, reload-free theme switching via `ThemeContext` (`localStorage['markethub_theme']`, `data-theme` attribute on `<html>`, and semantic CSS variables in `frontend/src/styles/variables.css`).

---

## 2. User Roles & Access Control (RBAC)

MarketHub enforces three isolated user roles:

1. **BUYER:** Browse and search catalog, ask PDP AI / compare similar products, manage cart, wishlist, and shipping addresses, place multi-vendor orders, submit reviews, and request cancellations or returns.
2. **SELLER:** Dedicated boutique storefront and Seller Console (`/seller`). Access is governed by the seller application lifecycle:
   - `DRAFT`: Saved partial onboarding application.
   - `PENDING`: Submitted application awaiting admin review inside a restricted status shell (`/seller/application-status`).
   - `APPROVED`: Full Seller Console access (products, variants, seller offers/deals, inventory adjustments, order fulfillment, returns/refunds, buyer inquiries, review replies, and analytics).
   - `REJECTED`: Declined application subject to configurable reapplication cooldown (`SELLER_REAPPLICATION_COOLDOWN_DAYS`, default `30`).
3. **ADMIN:** Platform administration (`/admin`) covering seller application review & moderation, user account controls, product moderation, category management, deal management, autonomous homepage ranking & trend cache controls, platform settings, support query resolution, and audit logs.

---

## 3. Technology Stack

| Layer | Technologies |
|---|---|
| **Frontend** | React 19, TypeScript, Vite 8, ESLint 10, Vanilla CSS custom properties |
| **Backend** | Python 3.13, FastAPI, Uvicorn, Pydantic v2, SlowAPI |
| **Database & ORM** | PostgreSQL 17 (`psycopg` v3), SQLAlchemy 2.0, Alembic |
| **Search** | Meilisearch v1.12, PostgreSQL fallback search, transactional `SearchSyncOutbox` |
| **AI & Embeddings** | Groq API (`openai/gpt-oss-120b` default), Local Ollama (`qwen3:4b` LLM fallback, `nomic-embed-text:latest` 768-d embeddings) |
| **Auth & Email** | Argon2id (`pwdlib` / `argon2-cffi`), PyJWT (`HS256`), Google OAuth 2.0 (`google-auth`), Brevo SMTP (`aiosmtplib`) |
| **Testing & CI** | Pytest, `pytest-asyncio`, Ruff, TypeScript compiler (`tsc -b`), Vite build, ESLint, GitHub Actions |

---

## 4. System Architecture & Data Flow

```text
                        +---------------------------------------------+
                        |                 User Browser                |
                        +---------------------------------------------+
                                       |              |
                      Frontend (5173)  |              |  Backend API (8000)
                                       v              v
+-----------------------------------------------------------------------------------------+
| Docker Network (`markethub-network`)                                                    |
|                                                                                         |
|   +--------------------------+                      +-------------------------------+   |
|   |    markethub-frontend    |                      |       markethub-backend       |   |
|   |    Node 22 / Vite HMR    |                      |    FastAPI (Python 3.13)      |   |
|   |    Port: 5173 (Prod: 80) |                      |    Port: 8000                 |   |
|   +--------------------------+                      +-------------------------------+   |
|                                                              |             |            |
|                                         postgres:5432        |             |            |
|                                         +--------------------+             |            |
|                                         |                                  |            |
|                                         v                                  v            |
|                         +------------------------------+     +------------------------+ |
|                         |      markethub-postgres      |     |  markethub-meilisearch | |
|                         |      PostgreSQL 17 Alpine    |     |  Meilisearch v1.12     | |
|                         |      Host: 5433 / Cont: 5432 |     |  Host: 7700 / Cont: 7700 |
|                         +------------------------------+     +------------------------+ |
|                                         |                                  |            |
|                                         v                                  v            |
|                                 Named Volume                       Named Volume         |
|                          (markethub_postgres_data)          (markethub_meilisearch_data)|
+-----------------------------------------------------------------------------------------+
                                          |
                                          | (host.docker.internal:host-gateway)
                                          v
                         +-----------------------------------+
                         | Host: Ollama LLM & Embeddings     |
                         | Port: 11434 (qwen3:4b / nomic)    |
                         +-----------------------------------+
```

### Core Architectural Guarantees
- **Multi-Vendor Order Isolation:** Checkout creates one parent `Order` and per-seller `OrderItem` rows; sellers only view/fulfill their own items. Stock is deducted atomically with `with_for_update()`.
- **Transactional Outbox Search Sync:** Catalog mutations enqueue `SearchSyncOutbox` jobs inside the same PostgreSQL transaction. The embedded `SearchSyncWorker` drains jobs asynchronously to Meilisearch with exponential backoff and dead-letter tracking.
- **3-Tier Search Resilience:** Tier 1 Meilisearch → Tier 2 semantic vector similarity → Tier 3 PostgreSQL fallback when Meilisearch is unreachable.

---

## 5. Repository & Folder Structure

```text
MarketHub/
├── .github/
│   └── workflows/
│       ├── backend-ci.yml              # Ruff lint, app import, pytest collection & unit tests
│       └── frontend-ci.yml             # ESLint, TypeScript check & Vite production build
├── frontend/
│   ├── src/
│   │   ├── app/
│   │   │   └── App.tsx                 # Main SPA orchestrator, auth/role guards, modal state
│   │   ├── portals/                    # Role-based portal surfaces
│   │   │   ├── storefront/             # Buyer catalog, PDP, cart, checkout, orders, wishlist
│   │   │   ├── seller/                 # Seller onboarding, dashboard, inventory, offers, analytics
│   │   │   └── admin/                  # Admin portal, moderation, categories, settings, logs
│   │   ├── shared/                     # Auth, user/support services, ThemeContext, shared UI/utils
│   │   ├── styles/                     # variables.css, global.css, component stylesheets
│   │   └── main.tsx                    # React DOM root entrypoint
│   ├── tests/                          # Frontend unit & integration tests
│   ├── public/                         # Static assets (favicon.svg)
│   ├── index.html                      # SPA HTML entry point
│   ├── package.json / package-lock.json
│   ├── vite.config.ts / tsconfig*.json / eslint.config.js
│   ├── Dockerfile                      # Multi-stage frontend image (dev + nginx prod)
│   └── nginx.conf                      # Production SPA & API reverse-proxy config
├── backend/
│   ├── app/
│   │   ├── main.py                     # Canonical ASGI entrypoint (uvicorn app.main:app)
│   │   ├── api/
│   │   │   ├── router.py               # Central router mounting 19 domain routers
│   │   │   └── routes/                 # Domain endpoints (auth, products, orders, seller, admin, search, etc.)
│   │   ├── core/                       # config.py, dependencies.py, search.py, security.py, auth.py
│   │   ├── db/session.py               # SQLAlchemy engine, SessionLocal, Base, get_db
│   │   ├── models/                     # SQLAlchemy ORM models
│   │   ├── schemas/                    # Pydantic v2 schemas
│   │   ├── services/                   # Domain services (cart, order, enrichment, embeddings, trending, AI)
│   │   ├── workers/                    # search_sync_worker.py, ranking_worker.py
│   │   ├── integrations/               # notifications.py, email_templates.py (Brevo SMTP), shipping_providers.py
│   │   └── search/                     # meilisearch_client, product_document, visibility, embeddings, taxonomy, search services
│   ├── cli/                            # publish_enrichment_drafts, reindex/reconcile_meilisearch, generate_embeddings, create_admin, seed_*
│   ├── scripts/                        # Catalog enhancement, audit & verification scripts
│   ├── alembic/                        # Alembic config & versions/ (0001–0028 + return pickup tracking)
│   ├── tests/                          # Unified backend unit, integration & regression test suite
│   ├── Dockerfile
│   ├── pyproject.toml                  # Pytest, Ruff & Mypy configuration
│   └── requirements.txt
├── infrastructure/
│   ├── docker/
│   │   ├── docker-compose.yml          # Development stack (Postgres, Meilisearch, Backend, Frontend)
│   │   └── docker-compose.prod.yml     # Production stack (Nginx SPA + isolated private data tier)
│   └── postgres/
│       └── 01_init.sql                 # Initial PostgreSQL bootstrap dump
├── .env.example
└── README.md
```

---

## 6. API & Database Architecture

### API Routers (`backend/app/api/router.py`)
19 domain routers are mounted on `api_router`:
- `system`, `auth`, `user`, `products`, `categories`, `search`, `cart`, `wishlist`, `addresses`, `orders`, `checkout`, `seller`, `admin`, `stores`, `homepage`, `deals`, `support`, `webhooks`, `telemetry`.

### Key Database Tables (`backend/app/models/`)
- **Users & Auth:** `users`, `seller_applications`, `revoked_tokens`, `password_reset_tokens`, `verification_codes`, `user_addresses`.
- **Catalog & Enrichment:** `categories`, `products`, `product_variants`, `product_reviews`, `product_review_votes`, `inventory_adjustments`, `seller_offers`, `product_embeddings`, `product_enrichment_drafts`.
- **Commerce & Support:** `carts`, `cart_items`, `wishlists`, `wishlist_items`, `orders`, `order_items`, `return_requests`, `return_pickups`, `return_tracking_events`, `refund_requests`, `support_queries`, `support_query_replies`.
- **Platform, Search & Telemetry:** `platform_settings`, `admin_audit_logs`, `seller_notifications`, `seller_audit_logs`, `homepage_rankings_cache`, `trending_now_cache`, `search_sync_outbox`, `product_demand_events`, `search_demand_events`.

---

## 7. Environment Configuration

Copy the environment templates before starting:

```bash
# Root Docker Compose environment
cp .env.example .env

# Backend environment (for local or container overrides)
cp backend/.env.example backend/.env
```

Key variables (never commit real `.env` files):

| Variable | Purpose | Default / Example |
|---|---|---|
| `DATABASE_URL` | PostgreSQL SQLAlchemy URL | `postgresql+psycopg://postgres:<pw>@localhost:5432/markethub` |
| `POSTGRES_HOST_PORT` | Host port mapped to Docker Postgres | `5433` |
| `JWT_SECRET_KEY` | JWT signing key (min 32 chars) | *(required secret)* |
| `CORS_ORIGINS` | Allowed frontend origins | `http://localhost:5173,http://127.0.0.1:5173` |
| `GOOGLE_CLIENT_ID` | Google OAuth 2.0 client ID | *(optional)* |
| `MEILI_HOST` / `MEILI_MASTER_KEY` / `MEILI_INDEX` | Meilisearch connection | `http://meilisearch:7700` / `<key>` / `products` |
| `LLM_MAIN_PROVIDER` / `GROQ_API_KEY` / `GROQ_MODEL` | Primary LLM provider | `groq` / `<key>` / `openai/gpt-oss-120b` |
| `OLLAMA_BASE_URL` / `OLLAMA_MODEL` | Local Ollama LLM fallback | `http://host.docker.internal:11434` / `qwen3:4b` |
| `ENABLE_SEMANTIC_SEARCH` / `EMBEDDING_PROVIDER` / `EMBEDDING_MODEL` | Vector embeddings | `true` / `ollama` / `nomic-embed-text:latest` |
| `BREVO_SMTP_HOST` / `BREVO_SMTP_PORT` / `BREVO_SMTP_LOGIN` / `BREVO_SMTP_KEY` | Transactional email | `smtp-relay.brevo.com` / `587` |
| `ADMIN_NAME` / `ADMIN_EMAIL` / `ADMIN_PASSWORD` | Initial admin seed | `create_admin.py` |

---

## 8. Docker Setup & Deployment (Recommended)

### Development Stack (`infrastructure/docker/docker-compose.yml`)

Add `COMPOSE_FILE=infrastructure/docker/docker-compose.yml` to `.env` (or pass `-f infrastructure/docker/docker-compose.yml --env-file .env`):

```bash
# Build and start all services (Postgres, Meilisearch, Backend, Frontend)
docker compose build
docker compose up -d

# Check container health and logs
docker compose ps
docker compose logs -f backend
```

**Exposed Development Ports:**
- Frontend (Vite HMR): `http://localhost:5173`
- Backend API: `http://localhost:8000` (Swagger: `/docs`, ReDoc: `/redoc`)
- PostgreSQL 17: `localhost:5433` (internal `postgres:5432`)
- Meilisearch: `http://localhost:7700`

> **Volume Safety:** `docker compose down` stops containers while preserving named volumes (`markethub_postgres_data`, `markethub_meilisearch_data`, `markethub_uploads_data`). Only use `docker compose down -v` if you intend to wipe all database and search index volumes.

### Production Stack (`infrastructure/docker/docker-compose.prod.yml`)
- Serves the built React SPA via Nginx (`frontend/nginx.conf`), reverse-proxying `/api/` and `/uploads/` to the backend.
- Keeps PostgreSQL and Meilisearch on an isolated internal network (`markethub-network-prod`) with no public host ports.
- Runs the backend container as a non-root user (`markethub`) with automatic Alembic migrations (`RUN_MIGRATIONS_ON_START=true`).
- **TLS Termination:** Nginx inside `docker-compose.prod.yml` listens on HTTP port `80` only; terminate HTTPS/TLS at an external reverse proxy or load balancer in front of port `80` before exposing to public traffic.

```bash
docker compose -f infrastructure/docker/docker-compose.prod.yml --env-file .env build
docker compose -f infrastructure/docker/docker-compose.prod.yml --env-file .env up -d
docker compose -f infrastructure/docker/docker-compose.prod.yml --env-file .env ps
```

---

## 9. Local Development Setup (Without Docker)

### Backend
```bash
cd backend
python -m venv .venv
# Windows PowerShell: .\.venv\Scripts\Activate.ps1
# macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt
uvicorn app.main:app --host 127.0.0.1 --port 8000 --reload
```

### Frontend
```bash
cd frontend
npm ci
npm run dev
```

---

## 10. Database Migrations, Backups & Admin Bootstrap

### Alembic Migrations
```bash
# Inside Docker
docker compose exec backend alembic current
docker compose exec backend alembic upgrade head

# Create a new migration
docker compose exec backend alembic revision --autogenerate -m "describe_changes"
```

### Initial Admin Bootstrap
```bash
docker compose exec backend python -m cli.create_admin
```

### PostgreSQL Backup & Restore (Docker)
```bash
# Create backup
docker compose exec postgres pg_dump -U postgres -d markethub -F c -b -v -f /tmp/backup.dump
docker compose cp postgres:/tmp/backup.dump ./infrastructure/postgres/postgres_docker_backup.dump

# Restore plain SQL dump
docker compose exec -T postgres psql -U postgres -d markethub < ./infrastructure/postgres/01_init.sql
```

---

## 11. Authentication & Security

- **Password Hashing:** Argon2id (`pwdlib` / `argon2-cffi`).
- **JWT Sessions:** PyJWT (`HS256`) with JTI-based token revocation persisted in `revoked_tokens`.
- **Google OAuth 2.0:** Verified server-side via `google-auth` (`app/services/google_auth_service.py`).
- **Rate Limiting & Proxy Awareness:** SlowAPI (`RATE_LIMIT_LOGIN`, `RATE_LIMIT_SIGNUP`, `RATE_LIMIT_DEFAULT`) with configurable `TRUSTED_PROXY_CIDRS`.
- **Seller Onboarding Isolation:** Unapproved sellers (`DRAFT`, `PENDING`, `REJECTED`) cannot access merchant catalog/fulfillment endpoints.

---

## 12. Search, Meilisearch, Embeddings & AI Architecture

- **Meilisearch Sync & Maintenance:**
  - `backend/app/search/search_sync.py` enqueues `SYNC_PRODUCT`, `REMOVE_PRODUCT`, `SYNC_SELLER`, and `RECONCILE_PRODUCTS` into `search_sync_outbox`.
  - On startup, `backend/app/main.py` initializes the `products` index and auto-reindexes if empty.
  - Manual reindex / reconciliation CLIs:
    ```bash
    docker compose exec backend python -m cli.reindex_meilisearch
    docker compose exec backend python -m cli.reconcile_meilisearch
    ```
- **Semantic Embeddings (`product_embeddings`):**
  - `backend/app/services/embedding_service.py` builds canonical product text (`prepare_product_text`), hashes it with SHA-256 (`compute_content_hash`), and generates 768-d vectors via Ollama `nomic-embed-text:latest` (`http://host.docker.internal:11434` inside Docker).
- **PDP & Trend AI Services:**
  - `app/services/pdp_ai_service.py`: Grounded product Q&A (*"Ask AI About This Product"*) and side-by-side AI product comparison (*"Compare with Similar"*) using Groq with Ollama fallback.
  - `app/services/trend_ai_service.py` & `app/services/trending_engine_service.py`: Market-level trend intelligence and `trending_now_cache` generation.

---

## 13. Product Enrichment Engine (Phases 1–3)

MarketHub includes a three-phase AI catalog enrichment pipeline backed by `product_enrichment_drafts` (Alembic `0028_product_enrichment_drafts`):

1. **Phase 1 — Triage, Research, Generation & Validation:**
   - `product_classification_service.py` classifies products into `CATALOG_BASED_AI`, `EXTERNAL_RESEARCH`, or `MANUAL_REVIEW` (quarantined inactive/suspended items).
   - `product_enrichment_validator.py` runs 9 factual grounding checks (`PASSED`, `WARNING`, `FAILED`) to block hallucinations and unsupported claims.
2. **Phase 2 — Batch Staging (`app/services/enrich_catalog_batch.py`):**
   - Stages drafts into `product_enrichment_drafts` without modifying live `products`.
   - Supports `--batch-size`, `--limit`, `--category-id`, `--dry-run`, `--throttle`, and `--no-resume`.
3. **Phase 3 — Controlled Publishing & Rollback (`backend/cli/publish_enrichment_drafts.py`):**
   - Auto-publishes **only** `PENDING_REVIEW` + `PASSED` drafts (`CATALOG_BASED_AI` and `EXTERNAL_RESEARCH`).
   - Hard-blocks `FAILED` and `MANUAL_REVIEW` drafts and skips `WARNING` drafts.
   - Updates `products.description` and merges non-conflicting technical `specifications` (filtering out commerce/metadata keys) per product; never modifies `price`, `stock_quantity`, `is_active`, or `moderation_status`.
   - Marks published drafts `APPROVED`, enqueues `SYNC_PRODUCT` in `search_sync_outbox`, and refreshes `product_embeddings` when `content_hash` changes.
   ```bash
   docker compose exec backend python -m cli.publish_enrichment_drafts --dry-run
   docker compose exec backend python -m cli.publish_enrichment_drafts --batch-size 100
   docker compose exec backend python -m cli.publish_enrichment_drafts --rollback --limit 50
   ```

---

## 14. Background Workers & Integrations

- **Embedded Workers (started in `backend/app/main.py` unless `TESTING` / `pytest` is active):**
  - `EmbeddedSearchSyncWorkerThread` (`ENABLE_EMBEDDED_SEARCH_WORKER=true`): Polls `search_sync_outbox` every `1.0s` (`batch_size=20`) using `FOR UPDATE SKIP LOCKED`.
  - `EmbeddedHomepageRankingWorkerThread` (`ENABLE_EMBEDDED_RANKING_WORKER=true`): Refreshes `homepage_rankings_cache` periodically (`app/workers/ranking_worker.py`).
- **Email Delivery:** Brevo SMTP (`aiosmtplib`) via `backend/app/integrations/notifications.py` and `backend/app/integrations/email_templates.py` with graceful fallback and retry tracking.

---

## 15. Testing & Quality Assurance

### Frontend Checks
```bash
cd frontend
npm run lint
npm run build
```

### Backend Lint & Automated Test Suite (`backend/pyproject.toml`)
```bash
# Run Ruff lint & tests locally from backend/
cd backend
ruff check app tests
ruff check .
ruff format --check app tests
pytest -v

# Run inside Docker
docker compose exec backend pytest -v

# Targeted Phase 2 & Phase 3 enrichment + publishing suite
docker compose exec backend pytest tests/test_phase3_enrichment_publisher.py tests/test_phase2_enrichment_suite.py tests/test_product_enrichment.py -q
```

### Continuous Integration (GitHub Actions)
- **[.github/workflows/backend-ci.yml](.github/workflows/backend-ci.yml):** Runs Ruff lint (`ruff check app tests`), FastAPI app import & pytest collection, and core unit tests on push/PR to `main` and `develop`.
- **[.github/workflows/frontend-ci.yml](.github/workflows/frontend-ci.yml):** Runs ESLint (`npm run lint`), TypeScript check (`tsc -b`), and Vite production build (`npm run build`).

---

## 16. Seller Console Design System

Design tokens for the Seller Console UI:
- **Colors:** Primary Slate Navy `#0F172A`, Secondary Royal Blue `#3B82F6`, Success Emerald `#10B981`, Warning Amber `#F59E0B`, Danger Crimson `#EF4444`, Canvas `#F8FAFC`, Card Surface `#FFFFFF` with `1px solid #E2E8F0`.
- **Typography:** `Inter` (`-apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif`), tabular numerals (`font-feature-settings: 'tnum' 1, 'cv05' 1`) for financial/inventory tables, INR `₹` formatting, and uppercase `0.04em`-tracked table captions.
- **Radii & Elevation:** Cards/modals `12px` (`0.75rem`), inputs/buttons `8px` (`0.5rem`), status pills `9999px`, with 3-tier slate elevation shadows.
