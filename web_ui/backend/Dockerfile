FROM python:3.11-slim

WORKDIR /app

# Install system dependencies
RUN apt-get update && apt-get install -y \
    ffmpeg \
    redis-tools \
    && rm -rf /var/lib/apt/lists/*

# Copy requirements and install Python dependencies
COPY web-ui/backend/requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Copy source code
COPY src/ ./src/
COPY style_bibles/ ./style_bibles/

# Expose port
EXPOSE 8000

# Run
CMD ["python", "-m", "uvicorn", "web-ui.backend.app.main:app", "--host", "0.0.0.0", "--port", "8000"]