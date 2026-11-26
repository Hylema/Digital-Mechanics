FROM python:3.13-slim

WORKDIR /app
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=/app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Tesseract с русским языком: распознавание страниц-картинок в руководствах.
# Шрифт DejaVu нужен тесту распознавания: он рисует страницу с русским текстом.
RUN apt-get update \
    && apt-get install -y --no-install-recommends tesseract-ocr tesseract-ocr-rus fonts-dejavu-core \
    && rm -rf /var/lib/apt/lists/*

COPY alembic.ini ./
COPY migrations migrations
COPY harness harness
COPY mechanic mechanic
# Тесты и evals запускаются в этом же контейнере: docker compose exec backend ...
COPY tests tests
COPY evals evals
COPY dev dev

EXPOSE 8200
CMD ["python", "-m", "mechanic"]
