# ==============================================================================
# MarketHub Backend - Production-Ready Dockerfile
# Python 3.13 + FastAPI + Uvicorn + PostgreSQL Client
# ==============================================================================

# TODO: pin @sha256:... digest after resolving from Docker Hub
FROM python:3.13-slim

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

# Install Python dependencies
COPY requirements.txt .
RUN pip install --no-cache-dir --upgrade pip && \
    pip install --no-cache-dir torch --index-url https://download.pytorch.org/whl/cpu && \
    pip install --no-cache-dir -r requirements.txt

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
