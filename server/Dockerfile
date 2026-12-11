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

# Stage 2: Render Free Tier (512 MB RAM / < 320 MB peak) optimized runtime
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
    MALLOC_ARENA_MAX=2 \
    OMP_NUM_THREADS=1 \
    OPENBLAS_NUM_THREADS=1 \
    MKL_NUM_THREADS=1 \
    NUMEXPR_NUM_THREADS=1 \
    INSIGHTFACE_HOME=/root/.insightface

# Pre-download ONLY buffalo_sc (detection + recognition) during build
RUN mkdir -p /root/.insightface /tmp/face_extractor \
    && python -c "from insightface.app import FaceAnalysis; FaceAnalysis(name='buffalo_sc', root='/root/.insightface', allowed_modules=['detection', 'recognition'])" \
    && rm -f /root/.insightface/models/buffalo_sc.zip

COPY main.py .
COPY app ./app

EXPOSE 10000

CMD ["sh", "-c", "uvicorn main:app --host 0.0.0.0 --port ${PORT:-10000} --workers 1"]
