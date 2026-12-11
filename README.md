# DriveFace — Automated Face-Based Google Drive Photo Extractor

Full-stack web application for extracting photos of a specific person from **public or private Google Drive folders**, engineered to deploy cleanly on **Render Free Tier (512 MB RAM, 0.1 CPU)** for the backend and **Vercel** for the frontend.

## Key Capabilities

- **Dual-Mode Google Drive Access:**
  - **Guest / Public Mode:** Paste any *"Anyone with the link"* Google Drive folder URL without signing in (powered by `GOOGLE_DRIVE_API_KEY`).
  - **Signed-In / Private Mode:** Sign in via Google Identity Services (`@react-oauth/google`, `drive.readonly` scope) to scan private folders and Shared Drives. OAuth `access_token`s stay strictly in memory during active jobs and never touch disk or SQLite.
- **Reference Input & Multi-Angle Video Capture:**
  - Upload **1–5 solo reference photos** (`.jpg`, `.jpeg`, `.png`, `.webp`, `.heic`), or record a **5-second live multi-angle face video** in-browser using camera access.
  - Multi-face reference photos are rejected (`MULTIPLE_FACES_IN_REFERENCE`) with a one-click switch to the guided Live Face Video recorder.
- **512 MB RAM Streaming Pipeline (Render Free Tier Ready):**
  - Sequential job execution (`uvicorn main:app --host 0.0.0.0 --port ${PORT:-10000} --workers 1` + `asyncio.Semaphore(1)`).
  - Bounded disk-backed `asyncio.Queue(maxsize=3)` producer-consumer streaming one Drive file at a time to `/tmp/<job_id>/current/` (pausing if `/tmp` exceeds 80%).
  - InsightFace `buffalo_sc` (`det_size=(640, 640)`, `allowed_modules=['detection', 'recognition']`) pre-cached in `/root/.insightface` and lazy-loaded via `get_face_app()` on first scan with `onnxruntime.SessionOptions` (`enable_cpu_mem_arena=False`, `enable_mem_pattern=False`, `intra_op_num_threads=1`, `inter_op_num_threads=1`) plus `MALLOC_ARENA_MAX=2` and single-thread BLAS/OMP caps.
  - Pillow `Image.draft()` + EXIF-safe `1024px` inference downscaling, `quality=92` RGB `.jpg` conversion (stripped EXIF thumbnails) for matches, and `gc.collect()` every 25 images.
- **Cold-Start UX, Zero-RAM Downloads & Cleanup:**
  - Frontend automatically pings `GET /health` with 90-second timeouts and displays *"Waking up server (takes ~45s on first request)..."* if Render cold-starts past 4 seconds.
  - Real-time SSE progress stream with polling fallback, responsive gallery with selection checkboxes, lightbox preview, individual `.jpg` downloads, and `zipstream-ng` (`ZIP_STORED`) combined ZIP streaming.
  - Individual downloads preserve session files for up to 1 hour; downloading the full combined ZIP immediately purges `/tmp/<job_id>/` upon stream completion.

---

## Monorepo Structure

```text
Face-Recognition-App/
├── client/                  # React (Vite) + Tailwind CSS + Lucide + @react-oauth/google
├── server/                  # Python 3.11 + FastAPI + InsightFace (buffalo_sc) + zipstream-ng
├── render.yaml              # Render Free Tier Docker Blueprint (512 MB RAM, /health check)
├── docker-compose.yml       # Local full-stack test orchestration (512 MB server limit)
└── .env.example             # Root environment variables template
```

---

## Google Cloud Setup

1. Open [Google Cloud Console](https://console.cloud.google.com/) and enable the **Google Drive API**.
2. **For Guest / Public Mode (`GOOGLE_DRIVE_API_KEY`):**
   - Go to **APIs & Services → Credentials → Create Credentials → API key** and restrict it to **Google Drive API**.
3. **For Signed-In / Private Mode (`VITE_GOOGLE_CLIENT_ID`):**
   - Configure the **OAuth consent screen** with scope `https://www.googleapis.com/auth/drive.readonly`.
   - Create an **OAuth 2.0 Client ID** (**Web application**) and add `http://localhost:5173` plus your Vercel URL under **Authorized JavaScript origins**.

---

## Deployment

### 1. Backend on Render Free Tier (`render.yaml`)
1. Push this repository to GitHub/GitLab and create a **New Blueprint** (or **New Web Service → Docker**) in Render.
2. Render uses [render.yaml](render.yaml) (`plan: free`, `dockerfilePath: ./server/Dockerfile`, `healthCheckPath: /health`) and binds `$PORT` dynamically.
3. Set environment variables in Render:
   - `GOOGLE_DRIVE_API_KEY`: your Google Drive API key
   - `CORS_ORIGINS`: your Vercel frontend URL (e.g. `https://your-app.vercel.app`) — trailing slashes are automatically stripped.

### 2. Frontend on Vercel (`/client`)
1. Import the repository into Vercel and set **Root Directory** to `client`.
2. Add environment variables:
   - `VITE_API_URL`: your Render web service `https://...onrender.com` URL (no trailing slash)
   - `VITE_GOOGLE_CLIENT_ID`: your Google OAuth 2.0 Web Client ID
3. `client/vercel.json` configures SPA rewrites (`/(.*) -> /index.html`) automatically. Remember to add your Vercel domain to Google Cloud Console's **Authorized JavaScript origins**.
