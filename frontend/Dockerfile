# ==============================================================================
# MarketHub Frontend - Dockerfile (Vite + React 19 + TypeScript)
# Multi-target supporting both development (target: dev) and production (target: prod)
# ==============================================================================

# Stage 1: Base with dependencies
FROM node:22-alpine AS base
WORKDIR /app
COPY package*.json ./
RUN npm ci

# Stage 2: Development server with Vite HMR
FROM base AS dev
WORKDIR /app
COPY . .
EXPOSE 5173
CMD ["npm", "run", "dev", "--", "--host", "0.0.0.0"]

# Stage 3: Build production assets
FROM base AS builder
WORKDIR /app
ARG VITE_GOOGLE_CLIENT_ID
ENV VITE_GOOGLE_CLIENT_ID=$VITE_GOOGLE_CLIENT_ID
COPY . .
RUN npm run build

# Stage 4: Production runner with Nginx
FROM nginx:1.27-alpine AS prod
RUN apk add --no-cache curl
COPY --from=builder /app/dist /usr/share/nginx/html
COPY nginx.conf /etc/nginx/conf.d/default.conf
EXPOSE 80
HEALTHCHECK --interval=20s --timeout=5s --start-period=5s --retries=3 \
    CMD curl -f http://localhost:80/ || exit 1
CMD ["nginx", "-g", "daemon off;"]
