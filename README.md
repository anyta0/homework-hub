# Homework Hub

Homework Hub is a lightweight prototype that pairs a React dashboard with a FastAPI backend. It helps military spouses work through assignments, request AI nudges that are grounded in their resume, and discover mentor matches with aligned backgrounds.

## Frontend

The frontend lives in `src/` and was bootstrapped with Vite.

### Run the UI

```bash
npm install
npm run dev
```

The app is served on <http://localhost:5173> by default. Update `API_BASE` in `src/App.jsx` if your backend runs on a different host/port.

## Backend

The FastAPI backend powers two endpoints:

- `POST /ai-hint` generates short guidance using Ollama models and a resume profile.
- `POST /mentor-matches` returns rule-based mentor matches based on shared goals, background, and support preferences.

The backend code and resume data live in the `backend/` directory.

### Setup

```bash
cd backend
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
uvicorn main:app --reload
```

The service defaults to <http://127.0.0.1:8000>. Make sure the React app’s `API_BASE` points to the same URL.

## Resumes and Personas

`backend/resumes.json` stores the resume profiles that power AI hints and mentor matching. The React app keeps these personas in sync via the `PERSONAS` array. Add or update resumes there and ensure the frontend persona names reference the same entries.
