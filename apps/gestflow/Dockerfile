# Caminho: apps/gestflow/Dockerfile
# Último recode: 2026-12-07 19:44:00 (America/Bahia)
# Motivo: Preservar Chromium e declarar porta HTTP 8080 para novo deploy de produção.
FROM python:3.12-slim-bookworm
WORKDIR /app
ENV PYTHONUNBUFFERED=1 PLAYWRIGHT_BROWSERS_PATH=/opt/playwright
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt \
    && python -m playwright install --with-deps chromium \
    && apt-get update \
    && apt-get install -y --no-install-recommends libcairo2 libpango-1.0-0 libpangocairo-1.0-0 libgdk-pixbuf-2.0-0 shared-mime-info fonts-liberation \
    && rm -rf /var/lib/apt/lists/*
COPY . .
RUN python -m py_compile app.py \
    && python -c "from playwright.sync_api import sync_playwright; p=sync_playwright().start(); b=p.chromium.launch(headless=True); page=b.new_page(); page.set_content('<h1>GestFlow</h1>'); assert page.pdf(format='A4').startswith(b'%PDF'); b.close(); p.stop()"
EXPOSE 8080
CMD ["sh", "-c", "waitress-serve --host=0.0.0.0 --port=${PORT:-8080} wsgi:app"]
