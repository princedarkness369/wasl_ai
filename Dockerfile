# ==============================================================================
# Stage 1: Build React + Vite Frontend (Same-Origin Production Bundle)
# ==============================================================================
FROM node:20-alpine AS frontend-builder

WORKDIR /frontend
COPY frontend/project/package.json frontend/project/package-lock.json ./
RUN npm ci

COPY frontend/project/ ./
ENV VITE_API_BASE_URL=""
RUN npm run build

# ==============================================================================
# Stage 2: FastAPI Backend + Static Frontend on Port 8080
# ==============================================================================
FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PORT=8080

RUN apt-get update && apt-get install -y --no-install-recommends \
    libpq5 \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app/backend
COPY backend/requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt

COPY backend/ ./
COPY --from=frontend-builder /frontend/dist ./static

RUN mkdir -p /app/backend/keys

EXPOSE 8080

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8080"]
