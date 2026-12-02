# FIXORA – AI-Powered Web Debugging Platform

> **MCA Minor Project**  
> An intelligent web debugging and automated code remediation platform.

---

## 1. Project Overview

**FIXORA** is an automated web debugging and intelligent code repair platform designed to assist developers throughout the software troubleshooting lifecycle. Modern developers spend a substantial portion of their time identifying runtime errors, tracing logical bugs, and writing regression tests. FIXORA streamlines this workflow by providing an automated pipeline: developers upload their source code archive, FIXORA analyzes the project, diagnoses root causes, generates verified code patches, allows human-in-the-loop review (approve/reject), executes automated test suites, and outputs comprehensive verification reports.

---

## 2. Project Objectives

- **Source Code Ingestion:** Provide secure and structured uploading of project archives (ZIP packages).
- **Automated Bug Detection:** Scan and parse project files to identify syntax anomalies, runtime crashes, logical bugs, and failing test cases.
- **Root Cause Analysis (RCA):** Explain *why* an error occurred using context-aware AI diagnostics and call-stack tracing.
- **AI-Powered Code Remediation:** Generate high-confidence, syntactically sound code fixes.
- **Human-in-the-Loop Review:** Enable developers to inspect diffs, evaluate proposed changes, and explicitly approve or reject fixes.
- **Sandboxed Automated Testing:** Safely execute test suites against patched code to prevent regressions.
- **Verification Reports:** Produce detailed audit and verification reports detailing errors found, fixes applied, test results, and confidence metrics.

---

## 3. Technology Stack

### Backend
- **Language:** Python 3.14+ (compatible with Python 3.10+)
- **Web Framework:** [FastAPI](https://fastapi.tiangolo.com/) (high performance, asynchronous, automatic OpenAPI generation)
- **ASGI Server:** [Uvicorn](https://www.uvicorn.org/) (lightning-fast ASGI web server)
- **Database & ORM:** [SQLite](https://www.sqlite.org/) via [SQLAlchemy](https://www.sqlalchemy.org/) (2.0+ declarative style)
- **Data Validation & Settings:** [Pydantic v2](https://docs.pydantic.dev/) and `pydantic-settings`
- **Environment Management:** `python-dotenv`
- **Testing Framework:** `pytest` and `httpx` (TestClient)

### Frontend (Upcoming Phase)
- React / Vite SPA with Tailwind CSS

### Infrastructure & Docs (Upcoming Phase)
- Docker / Docker Compose
- Technical Architecture & API Documentation in `/docs`

---

## 4. Folder Structure

```
FIXORA/
├── backend/
│   ├── app/
│   │   ├── __init__.py           # Package marker
│   │   ├── main.py               # FastAPI application setup, middleware, lifecycle & core endpoints
│   │   ├── config.py             # Pydantic BaseSettings and environment variable management
│   │   ├── database/
│   │   │   ├── __init__.py       # Database exports (Base, engine, SessionLocal, get_db)
│   │   │   └── connection.py     # SQLAlchemy engine, session factory, and DB dependency
│   │   ├── routes/
│   │   │   └── __init__.py       # Modular API route controllers (future routers)
│   │   ├── schemas/
│   │   │   └── __init__.py       # Pydantic request and response schemas
│   │   ├── services/
│   │   │   └── __init__.py       # Core business logic, analyzers, and AI service clients
│   │   └── utils/
│   │       └── __init__.py       # Helper functions, file handlers, and security utilities
│   ├── tests/
│   │   ├── __init__.py           # Tests package
│   │   └── test_main.py          # Automated verification tests for foundation endpoints
│   ├── requirements.txt          # Python dependencies specification
│   ├── .env.example              # Sample environment configuration template
│   ├── .env                      # Active local environment configuration (git-ignored)
│   └── .gitignore                # Backend-specific ignore rules
├── frontend/                     # React application directory (future phase)
├── docker/                       # Dockerfiles and container orchestration configs (future phase)
├── docs/                         # Architecture diagrams, specifications, and project reports
├── .gitignore                    # Global repository ignore rules
└── README.md                     # Project documentation and guide
```

---

## 5. Prerequisites

- **Python 3.10+** (Python 3.14 recommended)
- **Git**

---

## 6. Installation Instructions

### 1. Clone or Navigate to the Project Root
```bash
cd FIXORA/backend
```

### 2. Create and Activate a Virtual Environment

**On Windows (PowerShell):**
```powershell
python -m venv venv
.\venv\Scripts\Activate.ps1
```

**On Windows (Command Prompt):**
```cmd
python -m venv venv
.\venv\Scripts\activate.bat
```

**On macOS / Linux:**
```bash
python3 -m venv venv
source venv/bin/activate
```

### 3. Install Dependencies
```bash
pip install -r requirements.txt
```

### 4. Configure Environment Variables
Copy the `.env.example` file to `.env`:

**Windows (PowerShell):**
```powershell
Copy-Item .env.example .env
```

**macOS / Linux:**
```bash
cp .env.example .env
```

Review and adjust variables in `.env` if necessary:
```env
PROJECT_NAME="FIXORA API"
VERSION="0.1.0"
ENVIRONMENT="development"
DEBUG=True
HOST="127.0.0.1"
PORT=8000
DATABASE_URL="sqlite:///./fixora.db"
BACKEND_CORS_ORIGINS=["http://localhost:3000","http://127.0.0.1:3000","http://localhost:5173","http://127.0.0.1:5173"]
```

---

## 7. How to Start the Backend

From the `backend/` directory:

```bash
uvicorn app.main:app --reload --host 127.0.0.1 --port 8000
```

Alternative start command:
```bash
python -m uvicorn app.main:app --reload --port 8000
```

Once running, access the following in your web browser:
- **Welcome Endpoint:** [http://127.0.0.1:8000/](http://127.0.0.1:8000/)
- **Health Check:** [http://127.0.0.1:8000/health](http://127.0.0.1:8000/health)
- **Interactive Swagger Documentation:** [http://127.0.0.1:8000/docs](http://127.0.0.1:8000/docs)
- **Alternative ReDoc Documentation:** [http://127.0.0.1:8000/redoc](http://127.0.0.1:8000/redoc)

---

## 8. Verifying Endpoints

### 1. Root Welcome (`GET /`)
```bash
curl http://127.0.0.1:8000/
```
**Response:**
```json
{
  "project": "FIXORA API",
  "message": "Welcome to FIXORA API - AI-Powered Web Debugging Platform",
  "version": "0.1.0",
  "docs_url": "/docs",
  "health_url": "/health"
}
```

### 2. Health & Database Probe (`GET /health`)
```bash
curl http://127.0.0.1:8000/health
```
**Response:**
```json
{
  "status": "healthy",
  "app": "FIXORA API",
  "version": "0.1.0",
  "environment": "development",
  "database": "connected"
}
```

---

## 9. Running Automated Tests

Run the test suite using `pytest` from the `backend/` directory:

```bash
pytest tests/ -v
```

---

## 10. Roadmap & Upcoming Milestones

- [x] **Task 1 & Foundation:** Project structure, configuration, SQLite connection, base endpoints, CORS, and documentation.
- [ ] **Task 2 (Upcoming):** ZIP File Ingestion, archive sanitization, and project file extractor.
- [ ] **Task 3 (Upcoming):** Static analysis engine and test execution runner.
- [ ] **Task 4 (Upcoming):** AI Diagnostics, Root Cause Analysis, and Patch Generator.
- [ ] **Task 5 (Upcoming):** Interactive React Frontend with code diff viewer and approval workflow.
