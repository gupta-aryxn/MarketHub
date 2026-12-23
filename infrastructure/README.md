# Infrastructure

Centralized Docker Compose deployment and PostgreSQL operational scripts for MarketHub.

- `docker/`: Development (`docker-compose.yml`) and hardened production (`docker-compose.prod.yml`) Compose stacks (Nginx reverse proxy config lives in `frontend/nginx.conf`, and database schema is managed via `backend/alembic`).
- `scripts/`:
  - `backup_postgres.sh`: Encrypted PostgreSQL backup script (`age`/`gpg`) with optional restore verification.
  - `backup_postgres.ps1`: PowerShell backup script for local Windows environments.
  - `create_app_db_role.sql`: Manual SQL template for provisioning a least-privilege application PostgreSQL role (`markethub_app`).
