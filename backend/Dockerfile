FROM python:3.11-slim

WORKDIR /app

# Install system dependencies for build and Chromium headless
RUN apt-get update && apt-get install -y --no-install-recommends \
    build-essential \
    libpq-dev \
    curl \
    wget \
    gnupg \
    && rm -rf /var/lib/apt/lists/*

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# O Chromium só é instalado quando o extrator local está habilitado.
# Na nuvem (EasyPanel) o build usa INSTALL_EXTRACTOR=false e a extração não roda.
ARG INSTALL_EXTRACTOR=false
RUN if [ "$INSTALL_EXTRACTOR" = "true" ]; then playwright install chromium --with-deps; fi

COPY . .

EXPOSE 8000

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
