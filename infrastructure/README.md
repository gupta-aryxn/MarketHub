# Infrastructure

Centralized deployment, reverse proxy, database, and monitoring configuration for MarketHub.

- `docker/`: Containerization notes and override templates
- `nginx/`: Production Nginx reverse proxy configuration reference (`frontend/nginx.conf` is used by the `frontend` Docker build context)
- `postgres/`: Database initialization and tuning configuration
- `monitoring/`: Healthcheck, logging, and observability configs
