# Stage 1: Compile Python wheels (including insightface Cython extensions)
FROM python:3.11-slim AS builder

WORKDIR /build

RUN apt-get update && apt-get install -y --no-install-recommends \
    build-essential \
    python3-dev \
    && rm -rf /var/lib/apt/lists/*

RUN python -m venv /opt/venv
ENV PATH="/opt/venv/bin:$PATH"

COPY requirements.txt .
RUN pip install --no-cache-dir --upgrade pip setuptools wheel \
    && pip install --no-cache-dir numpy==1.26.4 cython \
    && pip install --no-cache-dir -r requirements.txt

# Stage 2: 2 vCPU / 4 GiB Azure Container Apps runtime
FROM python:3.11-slim AS runtime

WORKDIR /app

RUN apt-get update && apt-get install -y --no-install-recommends \
    libgl1 \
    libglib2.0-0 \
    libgomp1 \
    && rm -rf /var/lib/apt/lists/*

COPY --from=builder /opt/venv /opt/venv

ENV PATH="/opt/venv/bin:$PATH" \
    PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    OMP_NUM_THREADS=2 \
    OPENBLAS_NUM_THREADS=2 \
    MKL_NUM_THREADS=2 \
    INSIGHTFACE_HOME=/app/models

# Pre-download and prepare buffalo_l weights during build for fast cold starts
RUN mkdir -p /app/models /tmp/face_extractor \
    && python -c "import os; from insightface.app import FaceAnalysis; app = FaceAnalysis(name='buffalo_l', root=os.environ['INSIGHTFACE_HOME'], providers=['CPUExecutionProvider'], allowed_modules=['detection', 'recognition']); app.prepare(ctx_id=0, det_size=(1024, 1024))" \
    && rm -f /app/models/models/buffalo_l.zip

COPY main.py .
COPY app ./app

EXPOSE 8000

CMD ["uvicorn", "main:app", "--host", "0.0.0.0", "--port", "8000", "--workers", "1"]
