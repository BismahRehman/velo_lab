## 1. Use the same base image
#FROM python:3.9-slim
#
## 2. Install uv binary from the official image
#COPY --from=ghcr.io/astral-sh/uv:latest /uv /uvx /bin/
#
#WORKDIR /app
#
## 3. Install system dependencies (same as before, but removed curl as uv is already here)
#RUN apt-get update && apt-get install -y \
#    gcc \
#    g++ \
#    make \
#    libpq-dev \
#    && rm -rf /var/lib/apt/lists/*
#
## 4. uv specific environment variables
#ENV UV_COMPILE_BYTECODE=1 \
#    UV_LINK_MODE=copy \
#    PYTHONUNBUFFERED=1 \
#    PYTHONDONTWRITEBYTECODE=1
#
## 5. Copy only dependency files first to leverage Docker layer caching
#COPY pyproject.toml uv.lock ./
#
## 6. Install dependencies
## --frozen ensures uv.lock is strictly followed
## --no-dev skips development dependencies
## --no-install-project prevents installing the app itself until code is copied
#RUN uv sync --frozen --no-install-project --no-dev
#
## 7. Copy the rest of the application
#COPY . .
#
## 8. Sync the project (now including the project itself)
#RUN uv sync --frozen --no-dev
#
## 9. Create and switch to non-root user
#RUN useradd -m -u 1000 appuser && \
#    chown -R appuser:appuser /app
#USER appuser
#
## 10. Add the virtual environment to the PATH
## This allows you to run "python" or other scripts directly
#ENV PATH="/app/.venv/bin:$PATH"
## expose FastAPI port
#EXPOSE 8000
#
## 11. Run your script
#CMD ["uv", "run", "uvicorn", "Velo.app.main:app", "--host", "0.0.0.0", "--port", "8000"]

# Base image
FROM python:3.9-slim

# Install system dependencies
RUN apt-get update && apt-get install -y \
    gcc \
    g++ \
    make \
    libpq-dev \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

# Install uv
COPY --from=ghcr.io/astral-sh/uv:latest /uv /uvx /bin/

# Environment variables
ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy

# Copy dependency files first (cache optimization)
COPY pyproject.toml uv.lock ./

# Install dependencies (clean single step)
RUN uv sync --frozen --no-dev

# Copy full project
COPY . .

# Create non-root user
RUN useradd -m appuser && chown -R appuser:appuser /app
USER appuser

# Ensure venv is used
ENV PATH="/app/.venv/bin:$PATH"

EXPOSE 8000

# IMPORTANT: use correct module path here
CMD ["uvicorn", "Velo.app.main:app", "--host", "0.0.0.0", "--port", "8000"]