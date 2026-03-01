FROM python:3.12-slim
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY mock_bubble ./mock_bubble
COPY seed ./seed
ENV DATA_FILE=/data/store.json SEED_DIR=/app/seed
EXPOSE 8000
# Render sets $PORT; locally it falls back to 8000
CMD ["sh", "-c", "uvicorn mock_bubble.app:create_app --factory --host 0.0.0.0 --port ${PORT:-8000}"]
