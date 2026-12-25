# Toonery

**An AI-powered educational platform for learning concepts through lessons, animated videos, assessments, and adaptive learning recommendations.**

## Technology Stack

- Frontend: React 18, Vite, React Router
- Backend: Python 3.12, FastAPI
- Database: SQLite, SQLAlchemy
- AI providers: Groq and Google Gemini
- Educational video generation: Manim, FFmpeg
- Authentication: Signed session cookies

## Project Structure

```text
Toonery/
├── backend/          # FastAPI application and services
├── frontend/         # React application
├── data/             # Global curriculum and lesson content
├── docs/             # Architecture and API documentation
├── media/            # Media resources
├── generated/        # Runtime-generated content
├── tests/            # Backend tests
├── .env.example      # Environment configuration template
├── requirements.txt  # Python dependencies
├── README.md
└── reset_wh_password.py
```

## Requirements

- Python 3.12
- Node.js and npm
- Git
- FFmpeg and FFprobe
- Additional video-rendering dependencies documented in the project setup guide

## Environment Configuration

Create your local environment file from the example.

**Windows (PowerShell)**

```powershell
Copy-Item .env.example .env
```

**Linux/macOS**

```bash
cp .env.example .env
```

Generate a unique session secret.

**Windows**

```powershell
py -3.12 -c "import secrets; print(secrets.token_urlsafe(32))"
```

**Linux/macOS**

```bash
python3.12 -c "import secrets; print(secrets.token_urlsafe(32))"
```

Copy the generated value into `WH_SESSION_SECRET` inside `.env`.

Add your own provider API keys to `.env` if you intend to use external AI services.

**Never commit `.env` or expose API keys, passwords, or session secrets.** Only `.env.example`, containing blank placeholders, belongs in the repository.

## Backend Installation

Create and activate a Python virtual environment.

**Windows (PowerShell)**

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
pip install -r requirements.txt
```

**Linux/macOS**

```bash
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip
pip install -r requirements.txt
```

## Frontend Installation

Install the frontend dependencies using the existing lockfile.

**Windows**

```powershell
cd frontend
npm ci
```

**Linux/macOS**

```bash
cd frontend
npm ci
```

## Documentation

The `docs/` directory contains the project's architecture, database schema, API contracts, frontend architecture, module descriptions, knowledge graph, and local development setup.

Start with:

- `docs/ARCHITECTURE.md`
- `docs/DATABASE_SCHEMA.md`
- `docs/API_CONTRACTS.md`
- `docs/LOCAL_DEVELOPMENT_SETUP.md`
- `docs/V1_FEATURE_AUDIT.md`

## Security Notes

- Keep `.env` private.
- Use a unique session secret for each local deployment.
- Never publish provider API keys or database files.
- Do not commit generated runtime content or local virtual environments.
- Treat `reset_wh_password.py` as an administrative utility. Do not run it unless you understand its effect on the configured database.

## Important

This repository contains the Toonery V1 source code and project documentation. Installation and configuration are required before running the application.
