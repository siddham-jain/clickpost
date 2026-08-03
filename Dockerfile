FROM python:3.12-slim

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DEFAULT_TIMEOUT=120 \
    PIP_RETRIES=5 \
    PYTHONPATH=/app/src

WORKDIR /app

# Dependencies first so the layer caches across code edits.
COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt

COPY src/ ./src/
COPY config/ ./config/

# Run the package straight from the source tree. Nothing to build, so there is no
# build backend to download and one less thing to fail on a slow network.
RUN mkdir -p /app/data /app/output

ENTRYPOINT ["python", "-m", "intent"]
CMD ["run"]
