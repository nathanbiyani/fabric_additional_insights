FROM python:3.12-slim

WORKDIR /app

# Install dependencies first (layer caching)
COPY container_app/requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Copy backend code and skills
COPY backend/ backend/
COPY skills/ skills/

# Copy the FastAPI app
COPY container_app/app.py .

EXPOSE 8080

CMD ["uvicorn", "app:app", "--host", "0.0.0.0", "--port", "8080"]
