# Use a small base image
FROM python:3.11-slim

# System deps (optional but nice to have)
RUN apt-get update && apt-get install -y --no-install-recommends \
    curl ca-certificates && rm -rf /var/lib/apt/lists/*

# App dir
WORKDIR /app

# Python deps
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Copy your app (assumes your index.py is in /app and your data file is in /app/data)
COPY . /app

# Streamlit environment
ENV STREAMLIT_BROWSER_GATHER_USAGE_STATS=false
ENV PYTHONUNBUFFERED=1

# Make sure logs dir exists
RUN mkdir -p /app/logs

# App Platform will set $PORT. Default to 8080 for local runs.
EXPOSE 8080

# Run streamlit binding to 0.0.0.0 and the PORT provided by the platform
CMD ["bash", "-lc", "streamlit run /app/index.py --server.port ${PORT:-8080} --server.address 0.0.0.0 --server.headless true"]

