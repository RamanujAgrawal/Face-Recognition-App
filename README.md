# DriveFace — Automated Face-Based Google Drive Photo Extractor

Full-stack web application for extracting photos of a specific person from **public or private Google Drive folders**, tuned for high-accuracy face recognition (`buffalo_l`, `det_size=1024x1024`) on a **2 vCPU / 4 GiB RAM Azure Container Apps** instance while safely scaling to **2,000+ high-resolution photos**.

## Key Capabilities

- **Dual-Mode Google Drive Access:**
  - **Guest / Public Mode:** Paste any *"Anyone with the link"* Google Drive folder URL without signing in (powered by `GOOGLE_DRIVE_API_KEY`).
  - **Signed-In / Private Mode:** Sign in via Google Identity Services (`@react-oauth/google`, `drive.readonly` scope) to scan private folders and Shared Drives. OAuth `access_token`s are kept strictly in memory during active jobs and never written to disk or SQLite.
- **Reference Input & Multi-Angle Video Capture:**
  - Upload **1–5 solo reference photos** (`.jpg`, `.jpeg`, `.png`, `.webp`, `.heic`), or record a **5-second live multi-angle face video** in-browser using camera access.
  - Multi-face reference photos are rejected (`MULTIPLE_FACES_IN_REFERENCE`) with a one-click switch to the guided Live Face Video recorder.
- **High-Accuracy Disk-Backed Streaming Pipeline (2 vCPU / 4 GiB Target):**
  - Sequential job execution (`uvicorn main:app --workers 1` + `asyncio.Semaphore(1)`).
  - Bounded disk-backed `asyncio.Queue(maxsize=4)` producer-consumer streaming one Drive file at a time to `/tmp/<job_id>/current/` (pausing if `/tmp` exceeds 80%).
  - InsightFace `buffalo_l` (`det_size=(1024, 1024)`) with `onnxruntime.SessionOptions` (`enable_cpu_mem_arena=False`, `intra_op_num_threads=2`, `inter_op_num_threads=1`) and `OMP_NUM_THREADS=2`.
  - Pillow `Image.draft()` + EXIF-safe `1600px` inference downscaling for sharp distant-face detection, `quality=95` RGB `.jpg` conversion (stripped EXIF thumbnails) for matches, and `gc.collect()` every 50 images.
- **Zero-RAM Downloads & Lifecycle Cleanup:**
  - Real-time Server-Sent Events (SSE) progress stream with 15-second keepalives and polling fallback.
  - Responsive dark/light gallery with similarity badges, selection checkboxes, lightbox preview, individual `.jpg` downloads, and `zipstream-ng` (`ZIP_STORED`) combined ZIP streaming.
  - Individual downloads preserve session files for up to 1 hour; downloading the full combined ZIP immediately purges `/tmp/<job_id>/` upon stream completion.

---

## Monorepo Structure

```text
Face-Recognition-App/
├── client/                    # React (Vite) + Tailwind CSS + Lucide + @react-oauth/google
├── server/                    # Python 3.11 + FastAPI + InsightFace (buffalo_l) + zipstream-ng
├── azure-container-app.yaml   # Azure Container Apps manifest (2.0 vCPU / 4 GiB RAM, port 8000)
├── docker-compose.yml         # Local full-stack test orchestration (2 vCPU / 4 GiB server limit)
└── .env.example               # Root environment variables template
```

---

## Google Cloud Setup

1. Create a project in [Google Cloud Console](https://console.cloud.google.com/) and enable the **Google Drive API**.
2. **For Guest / Public Mode (`GOOGLE_DRIVE_API_KEY`):**
   - Go to **APIs & Services → Credentials → Create Credentials → API key**.
   - Restrict the key to **Google Drive API**.
3. **For Signed-In / Private Mode (`VITE_GOOGLE_CLIENT_ID`):**
   - Configure the **OAuth consent screen** and add the `https://www.googleapis.com/auth/drive.readonly` scope.
   - Create an **OAuth 2.0 Client ID** (Application type: **Web application**).
   - Add your frontend URLs to **Authorized JavaScript origins** (e.g. `http://localhost:5173` and your Vercel URL).

---

## Local Development

### 1. Backend (`/server`)

> **Recommended:** Python 3.11 (or Docker, which compiles `insightface` + pre-caches `buffalo_l`).

```bash
cd server
cp .env.example .env
# Edit .env and set GOOGLE_DRIVE_API_KEY and CORS_ORIGINS

python -m venv .venv
# Linux/macOS: source .venv/bin/activate
# Windows PowerShell: .venv\Scripts\Activate.ps1

pip install -r requirements.txt
uvicorn main:app --host 0.0.0.0 --port 8000 --workers 1
```

### 2. Frontend (`/client`)

```bash
cd client
cp .env.example .env
# Edit .env and set VITE_API_URL=http://localhost:8000 and VITE_GOOGLE_CLIENT_ID=...

npm install
npm run dev
```

### 3. Docker Compose (Full Stack)

```bash
cp .env.example .env
# Fill in GOOGLE_DRIVE_API_KEY and VITE_GOOGLE_CLIENT_ID
docker compose up --build
```

---

## Deployment

### Backend on Azure Container Apps (`azure-container-app.yaml`)
1. Build and push `/server` to Azure Container Registry (`az acr build --registry <REGISTRY> --image face-extractor-api:latest ./server`).
2. Update image, `GOOGLE_DRIVE_API_KEY`, and `CORS_ORIGINS` (your Vercel URL) in `azure-container-app.yaml`.
3. Provision/update the Container App with `2.0` vCPU, `4Gi` RAM, and external ingress on port `8000`:
   ```bash
   az containerapp create \
     --name face-extractor-api \
     --resource-group <RESOURCE_GROUP> \
     --environment <CONTAINERAPPS_ENV> \
     --yaml azure-container-app.yaml
   ```
   *(Keep `minReplicas: 1` / `maxReplicas: 1` so SSE streams and local `/tmp` session directories stay pinned to a single container instance.)*

### Frontend on Vercel (`/client`)
1. Import the repository into Vercel and set **Root Directory** to `client`.
2. Add environment variables:
   - `VITE_API_URL` = your Azure Container App HTTPS URL (no trailing slash)
   - `VITE_GOOGLE_CLIENT_ID` = your Google OAuth 2.0 Web Client ID
3. `client/vercel.json` configures SPA rewrites automatically. Add your Vercel domain to Google Cloud Console's **Authorized JavaScript origins**.
