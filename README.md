# Lite NotebookLM Arie

A lightweight, local-first alternative to NotebookLM. Upload PDF / DOCX / TXT / HTML documents and chat with them.

**Stack:** Flask (backend) + Streamlit (frontend) + CrewAI (`RagTool`) for RAG. **No LangChain.**

## Quickstart (local, Anaconda)

```bash
conda create -n lite-notebooklm python=3.11.14 -y
conda activate lite-notebooklm

pip install -r backend/requirements.txt
pip install -r frontend/requirements.txt
```

Set your OpenAI key:

```bash
cp .env.example .env
# edit .env at the project root and fill in OPENAI_API_KEY
```

The backend resolves `.env` via `find_dotenv()`, so it picks up the root file regardless of where you launch from.

Run the two services in separate terminals:

```bash
# terminal 1 - backend (http://localhost:5000)
cd backend
python app.py

# terminal 2 - frontend (http://localhost:8501)
cd frontend
set BACKEND_URL=http://localhost:5000   # PowerShell: $env:BACKEND_URL = "http://localhost:5000"
streamlit run app.py
```

## Deployment (Railway)

Two services in one Railway project, both pointing at this repo:

| Service | Root dir | Env vars | Volume |
| --- | --- | --- | --- |
| backend | `/backend` | `OPENAI_API_KEY`, `DATA_DIR=/app/data`, `ALLOWED_FRONTEND_ORIGIN=<frontend-url>` | mount at `/app/data` |
| frontend | `/frontend` | `BACKEND_URL=<backend-url>` | none |

Both auto-detect Python via `requirements.txt` and start via `Procfile`.

## Supported file types

PDF, DOCX, TXT, HTML. Legacy `.doc` is rejected on upload (save as `.docx` instead).

## Endpoints (backend)

| Method | Path | Purpose |
| --- | --- | --- |
| POST | `/upload` | Multipart `file=@…` (one or many). Saves + indexes. |
| GET | `/files` | Active files with chunk counts. |
| DELETE | `/files/<filename>` | Delete + rebuild index. |
| POST | `/ask` | Body `{"query": "..."}`. Returns `{"answer": "..."}`. |
| GET | `/healthz` | Liveness probe. |
