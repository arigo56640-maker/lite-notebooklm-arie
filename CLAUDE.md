# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Project

Lite NotebookLM Arie — a self-hosted alternative to Google NotebookLM. Two services: a Flask REST backend that does the RAG, a Streamlit frontend that talks to it over HTTP. Designed for Railway monorepo deployment with a Volume mount for the data directory.

## Hard rule: no LangChain

This project deliberately avoids the LangChain ecosystem. Use **only** `crewai` and `crewai-tools`. Do not introduce `langchain`, `langchain_*`, or `llama-index` imports — even transitively if a comparable CrewAI primitive exists. After non-trivial changes, validate with:

```bash
grep -R "langchain" backend/ frontend/ --include="*.py"
```

## Architecture

```
[Streamlit UI] --HTTP--> [Flask API] --> [RagTool singleton] --> [Chroma (persistent)]
   frontend/app.py        backend/app.py    backend/rag_engine.py    ${DATA_DIR}/chroma
                                  |
                                  +--> [storage.py] --> ${DATA_DIR}/uploaded_docs/
                                                        ${DATA_DIR}/metadata.json
```

Three backend modules with clean separation:

- `backend/storage.py` — pure file/metadata I/O. **No AI imports.** Owns `uploaded_docs/`, `metadata.json` (atomic write-temp + rename), file validation, chunk-count estimation. The filesystem is authoritative; `metadata.json` is reconciled against `os.listdir` on every read.
- `backend/rag_engine.py` — owns the single `RagTool` instance and the agent/task wiring. Lazily-built, thread-locked, with an in-memory `_indexed: set[str]` tracking which paths have been added in this process.
- `backend/app.py` — Flask routing only. Should remain thin; business logic lives in the two modules above.

The frontend is intentionally dumb: it holds chat history in `st.session_state` and proxies everything else to the backend. There is no client-side parsing or RAG logic.

## Non-obvious decisions (don't relitigate)

- **`RagTool`, not `DirectorySearchTool`.** Per [CrewAI community thread #2673](https://community.crewai.com/t/directorysearchtool-clarification-needed/2673), `DirectorySearchTool` indexes filenames/metadata only — not contents. We use `crewai_tools.RagTool` (embedchain + Chroma).
- **`DataType` enum + positional path** when calling `rag_tool.add(path, data_type=DataType.X)`. The kwarg form documented elsewhere silently fails in some `crewai-tools` versions ([crewAI #3918](https://github.com/crewAIInc/crewAI/issues/3918)). The fallback path in `rag_engine._add_unsafe` handles older versions where the `DataType` import isn't available.
- **Delete = full rebuild.** Embedchain's per-source delete is unreliable, so `remove_file()` drops the Chroma directory and re-adds every remaining file. Acceptable because corpus is small (single-user notebook).
- **`gunicorn -w 1`** is intentional. Multiple workers would each maintain their own in-memory `RagTool` and diverge. Horizontal scale would require splitting Chroma into a separate service.
- **Legacy `.doc` is rejected** at upload time — no LibreOffice in the Railway image. DOCX, PDF, TXT, HTML are accepted.
- **HTML uses `WEB_PAGE` data type with `file://` URLs** (see `_data_type_for` in storage.py). If embedchain rejects local file URLs at runtime, fall back to BS4 → text → `TEXT_FILE`. Decide based on first-run behavior, don't pre-emptively change it.
- **`find_dotenv(usecwd=True)`** in `backend/app.py` walks up from CWD, so the `.env` lives at the project root and is picked up whether you run from the root or from `backend/`.

## Commands

Local dev (from project root):

```bash
# one-time
conda create -n lite-notebooklm python=3.11.14 -y
conda activate lite-notebooklm
pip install -r backend/requirements.txt -r frontend/requirements.txt
cp .env.example .env   # then edit .env to add OPENAI_API_KEY

# run (two terminals)
python backend/app.py                                        # http://localhost:5000
BACKEND_URL=http://localhost:5000 streamlit run frontend/app.py   # http://localhost:8501
```

PowerShell equivalent for the env var: `$env:BACKEND_URL = "http://localhost:5000"`.

There are currently **no automated tests**. Verification is manual via the steps in the plan file: upload → ask → delete → re-ask.

## Railway deployment

Two services in one project. Backend service root = `/backend`, frontend service root = `/frontend`. Both auto-detect Python via `requirements.txt` and start via `Procfile`. The backend service must have a Volume mounted at `/app/data` and `DATA_DIR=/app/data` set, otherwise uploaded files and the Chroma store are wiped on every redeploy. The frontend needs `BACKEND_URL` pointed at the backend's URL.

`.env` is local-only. Railway env vars are set in the dashboard.

## When adding a new file format

1. Add the extension to `ALLOWED_EXTENSIONS` and `_data_type_for` in `backend/storage.py`.
2. Confirm a matching `DataType.<X>` exists in `crewai_tools.rag.data_types`. If not, fall back to `_add_unsafe`'s `else` branch (let embedchain infer).
3. Add the extension to the Streamlit `st.file_uploader(type=[...])` list in `frontend/app.py`.
4. Re-run a manual upload-and-ask cycle for the new format.

## Reference

Detailed design rationale and verification plan: `C:\Users\Arie\.claude\plans\system-architecture-development-giggly-sloth.md`.
