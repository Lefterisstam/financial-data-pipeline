FROM python:3.11-slim

WORKDIR /app

# System deps for pyodbc (MSSQL) and pyarrow
RUN apt-get update && apt-get install -y --no-install-recommends \
    gcc \
    g++ \
    unixodbc-dev \
    curl \
    && rm -rf /var/lib/apt/lists/*

# Install Python dependencies
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Copy project source
COPY config/       config/
COPY ingestion/    ingestion/
COPY pipeline/     pipeline/
COPY quality/      quality/
COPY dashboard/    dashboard/
COPY run_pipeline.py .

# Data and logs directories (populated at runtime via volume mounts)
RUN mkdir -p data logs

ENV PYTHONPATH=/app
ENV DATA_PATH=data/

CMD ["python", "run_pipeline.py"]
