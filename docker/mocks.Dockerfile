# Заглушки заказчика (Mock ML и Mock ТОиР) из архива neurodvs_hackathon_mock, распакованного в mocks/.
# Код заглушек не меняем: собираем как есть по их requirements.txt.
FROM python:3.13-slim

WORKDIR /app
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY mock_ml mock_ml
COPY mock_toir mock_toir
COPY data data
