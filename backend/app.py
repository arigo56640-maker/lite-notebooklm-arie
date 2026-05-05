"""Flask REST API for Lite NotebookLM Arie. NO langchain imports."""
from __future__ import annotations

import logging
import os
from urllib.parse import unquote

from dotenv import find_dotenv, load_dotenv
from flask import Flask, jsonify, request
from flask_cors import CORS

import storage
from rag_engine import get_engine

load_dotenv(find_dotenv(usecwd=True))

logging.basicConfig(
    level=os.getenv("LOG_LEVEL", "INFO"),
    format="%(asctime)s %(levelname)s %(name)s %(message)s",
)
logger = logging.getLogger(__name__)

app = Flask(__name__)
CORS(app, origins=os.getenv("ALLOWED_FRONTEND_ORIGIN", "*"))

app.config["MAX_CONTENT_LENGTH"] = (int(os.getenv("MAX_UPLOAD_MB", "25")) + 1) * 1024 * 1024


@app.get("/healthz")
def healthz():
    return {"status": "ok"}


@app.post("/upload")
def upload():
    if "file" not in request.files:
        return jsonify({"error": "No 'file' field in multipart form"}), 400

    files = request.files.getlist("file")
    uploaded: list[dict] = []
    rejected: list[dict] = []

    for fs in files:
        try:
            saved = storage.save_upload(fs)
        except storage.UploadRejected as e:
            rejected.append({"filename": fs.filename or "", "reason": str(e)})
            continue
        except Exception as e:
            logger.exception("Save failed for %s", fs.filename)
            rejected.append({"filename": fs.filename or "", "reason": f"Save failed: {e}"})
            continue

        try:
            get_engine().add_file(saved["path"], saved["data_type"])
        except Exception as e:
            logger.exception("Indexing failed for %s; rolling back upload", saved["filename"])
            storage.delete_file(saved["filename"])
            rejected.append({"filename": saved["filename"], "reason": f"Indexing failed: {e}"})
            continue

        uploaded.append({"filename": saved["filename"], "chunk_count": saved["chunk_count"]})

    return jsonify({"uploaded": uploaded, "rejected": rejected})


@app.get("/files")
def files():
    return jsonify(storage.list_files())


@app.delete("/files/<path:filename>")
def delete(filename: str):
    decoded = unquote(filename)
    existed = storage.delete_file(decoded)
    if not existed:
        return jsonify({"error": "Not found", "filename": decoded}), 404

    try:
        get_engine().remove_file(decoded)
    except Exception:
        logger.exception("Index rebuild failed after deleting %s; will retry on next /ask", decoded)

    return jsonify({"deleted": decoded})


@app.post("/ask")
def ask():
    body = request.get_json(silent=True) or {}
    query = (body.get("query") or "").strip()
    if not query:
        return jsonify({"error": "query is required"}), 400

    if not storage.list_files():
        return jsonify({"answer": "No documents have been uploaded yet. Add a file in the sidebar to get started."})

    try:
        answer = get_engine().ask(query)
    except Exception as e:
        logger.exception("ask() failed")
        return jsonify({"error": f"Agent error: {e}"}), 500

    return jsonify({"answer": answer})


@app.errorhandler(413)
def too_large(_e):
    return jsonify({"error": "Upload exceeds size limit"}), 413


if __name__ == "__main__":
    port = int(os.getenv("PORT", "5000"))
    app.run(host="0.0.0.0", port=port, debug=False)
