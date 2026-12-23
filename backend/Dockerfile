# ==============================================================================
# MarketHub Backend - Production-Ready Dockerfile
# Python 3.13 + FastAPI + Uvicorn + PostgreSQL Client
# ==============================================================================

FROM python:3.13-slim@sha256:608ead88b4be5e5f73e861b3fc7cc07076c9565a907051140a252e4d7be36534

# Prevent Python from writing .pyc files and buffering stdout/stderr
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONPATH=/app

WORKDIR /app

# Install system dependencies:
# - curl: for container healthchecks
# - libpq-dev, gcc: for psycopg / database C extensions if needed
RUN apt-get update && apt-get install -y --no-install-recommends \
    curl \
    libpq-dev \
    gcc \
    && rm -rf /var/lib/apt/lists/*

# Install Python dependencies (hashed lockfiles)
COPY requirements-torch.lock requirements.lock ./
RUN pip install --no-cache-dir --upgrade pip && \
    pip install --no-cache-dir --no-deps --require-hashes -r requirements-torch.lock && \
    pip install --no-cache-dir --no-deps --require-hashes -r requirements.lock && \
    pip check

# Copy application source code
COPY . .

# Ensure storage directories exist and run as non-root user
RUN groupadd --system markethub && \
    useradd --system --gid markethub --home-dir /app --shell /usr/sbin/nologin markethub && \
    mkdir -p /app/uploads/products /app/uploads/avatars /app/private_uploads/returns && \
    chmod +x /app/docker-entrypoint.sh && \
    chown -R markethub:markethub /app

USER markethub

# Expose FastAPI port
EXPOSE 8000

# Health check using the live root endpoint
HEALTHCHECK --interval=20s --timeout=5s --start-period=15s --retries=3 \
    CMD curl -f http://localhost:8000/ || exit 1

ENTRYPOINT ["/app/docker-entrypoint.sh"]

# Launch ASGI server
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
