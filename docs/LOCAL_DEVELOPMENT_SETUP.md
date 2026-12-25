# WH Local Development Setup

This guide documents the existing Windows local application setup. WH V1
targets Python 3.12. The project requirements include the API server and the
video-pipeline packages used by the registered video routes.

## Install Python dependencies

From the repository root, use the project environment:

```powershell
.\.venv-video\Scripts\python.exe -m pip install -r requirements.txt
```

The requirements file groups the Uvicorn ASGI server with the backend runtime
packages and marks Manim and pyttsx3 as video-pipeline dependencies. The current
application imports its video router and worker while constructing the FastAPI
app, and that import chain imports Manim. Consequently Manim must be installed
for `backend.main:app` to import in the current architecture. Uvicorn startup
does not render a video or initialize a TTS engine.

FFmpeg and FFprobe are external executables used by media stages; they are not
Python packages installed by `requirements.txt`. Windows SAPI is provided by
Windows and is accessed through pyttsx3 only when narration audio is generated.

## Start the backend

From the repository root:

```powershell
.\.venv-video\Scripts\python.exe -m uvicorn backend.main:app --host 127.0.0.1 --port 8000
```

There is no dedicated health route. Verify that the OpenAPI document responds:

```powershell
Invoke-WebRequest http://127.0.0.1:8000/openapi.json
```

The ASGI lifespan initializes the configured database schema and idempotently
seeds missing global curriculum rows. It does not call Gemini or render media.
For a disposable startup check, set `WH_DATABASE_PATH` and `WH_GENERATED_ROOT` to
temporary locations before launching the backend so the normal local database
and generated assets are not used.

The application reads its existing server-side environment/project-root `.env`
configuration through `backend/config/settings.py`; never print or expose its
contents. The database and generated-output paths can be overridden with the
environment variables above.

Lesson generation uses the optional Groq key slots `GROQ_API_KEY` through
`GROQ_API_KEY_5` in order. The existing Gemini key slots remain configured for
eligible lesson fallback and Gemini-backed features such as video planning.
Credential placeholders are listed in `.env.example`; configure real values
only in the local `.env` or process environment, never in source or frontend
files. Blank and duplicate Groq keys are skipped.

Stop the foreground server with `Ctrl+C`.

## Start the frontend

In another PowerShell window:

```powershell
Set-Location frontend
npm install
npm run dev
```

The Vite development server uses the existing frontend configuration and API
client. Authentication continues to use the backend's `wh_session` cookie.
