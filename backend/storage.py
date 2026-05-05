"""File + metadata persistence helpers. No AI/CrewAI imports here."""
from __future__ import annotations

import hashlib
import json
import os
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

ALLOWED_EXTENSIONS = {".pdf", ".docx", ".txt", ".html", ".htm"}
REJECTED_LEGACY = {".doc"}


def _data_dir() -> Path:
    return Path(os.getenv("DATA_DIR", "./data")).resolve()


def _docs_dir() -> Path:
    p = _data_dir() / "uploaded_docs"
    p.mkdir(parents=True, exist_ok=True)
    return p


def _metadata_path() -> Path:
    p = _data_dir() / "metadata.json"
    p.parent.mkdir(parents=True, exist_ok=True)
    if not p.exists():
        p.write_text("{}", encoding="utf-8")
    return p


def _max_upload_bytes() -> int:
    return int(os.getenv("MAX_UPLOAD_MB", "25")) * 1024 * 1024


def _read_metadata() -> dict[str, dict[str, Any]]:
    try:
        return json.loads(_metadata_path().read_text(encoding="utf-8"))
    except (json.JSONDecodeError, FileNotFoundError):
        return {}


def _write_metadata(data: dict[str, dict[str, Any]]) -> None:
    target = _metadata_path()
    fd, tmp_path = tempfile.mkstemp(prefix=".metadata-", suffix=".json", dir=str(target.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2, sort_keys=True)
        os.replace(tmp_path, target)
    except Exception:
        if os.path.exists(tmp_path):
            os.unlink(tmp_path)
        raise


def _estimate_chunks(path: Path, ext: str) -> int:
    size = path.stat().st_size
    if ext in {".txt", ".html", ".htm"}:
        try:
            text = path.read_text(encoding="utf-8", errors="ignore")
            return max(1, len(text) // 1000)
        except OSError:
            pass
    return max(1, size // 4000)


def _data_type_for(ext: str) -> str:
    return {
        ".pdf": "PDF_FILE",
        ".docx": "DOCX",
        ".txt": "TEXT_FILE",
        ".html": "WEB_PAGE",
        ".htm": "WEB_PAGE",
    }[ext]


class UploadRejected(Exception):
    """Raised when an upload is rejected for non-IO reasons (extension, size)."""


def save_upload(file_storage) -> dict[str, Any]:
    """Persist an uploaded file. Returns {filename, chunk_count, data_type}.

    Raises UploadRejected with a message if the file is invalid.
    """
    raw_name = file_storage.filename or ""
    safe_name = os.path.basename(raw_name).strip()
    if not safe_name:
        raise UploadRejected("Empty filename")

    ext = Path(safe_name).suffix.lower()
    if ext in REJECTED_LEGACY:
        raise UploadRejected("Legacy .doc files are not supported. Save as .docx and retry.")
    if ext not in ALLOWED_EXTENSIONS:
        raise UploadRejected(f"Unsupported extension '{ext}'. Allowed: {sorted(ALLOWED_EXTENSIONS)}")

    target = _docs_dir() / safe_name
    file_storage.save(str(target))

    size = target.stat().st_size
    if size == 0:
        target.unlink(missing_ok=True)
        raise UploadRejected("Empty file")
    if size > _max_upload_bytes():
        target.unlink(missing_ok=True)
        raise UploadRejected(f"File exceeds MAX_UPLOAD_MB={os.getenv('MAX_UPLOAD_MB', '25')} MB")

    sha = hashlib.sha256(target.read_bytes()).hexdigest()
    chunks = _estimate_chunks(target, ext)
    data_type = _data_type_for(ext)

    metadata = _read_metadata()
    metadata[safe_name] = {
        "chunk_count": chunks,
        "sha256": sha,
        "added_at": datetime.now(timezone.utc).isoformat(),
        "data_type": data_type,
    }
    _write_metadata(metadata)

    return {
        "filename": safe_name,
        "chunk_count": chunks,
        "data_type": data_type,
        "path": str(target),
    }


def list_files() -> list[dict[str, Any]]:
    """Reconcile metadata.json against the filesystem; filesystem is authoritative."""
    metadata = _read_metadata()
    docs_dir = _docs_dir()
    on_disk = {p.name for p in docs_dir.iterdir() if p.is_file()}

    pruned = False
    for name in list(metadata.keys()):
        if name not in on_disk:
            del metadata[name]
            pruned = True
    if pruned:
        _write_metadata(metadata)

    return [
        {"filename": name, "chunk_count": meta.get("chunk_count", 0)}
        for name, meta in sorted(metadata.items())
    ]


def list_indexed_paths() -> list[tuple[str, str]]:
    """Return [(filename, data_type)] for every file currently on disk + in metadata.

    Used by the RAG engine on boot and after deletions to rebuild the index.
    """
    metadata = _read_metadata()
    docs_dir = _docs_dir()
    out: list[tuple[str, str]] = []
    for name, meta in metadata.items():
        path = docs_dir / name
        if path.is_file():
            out.append((str(path), meta.get("data_type", "TEXT_FILE")))
    return out


def delete_file(filename: str) -> bool:
    """Delete a file + its metadata entry. Returns True if removed, False if not found."""
    safe_name = os.path.basename(filename).strip()
    if not safe_name:
        return False

    target = _docs_dir() / safe_name
    metadata = _read_metadata()

    existed = False
    if target.exists():
        target.unlink()
        existed = True
    if safe_name in metadata:
        del metadata[safe_name]
        _write_metadata(metadata)
        existed = True

    return existed


def absolute_path(filename: str) -> Path:
    return _docs_dir() / os.path.basename(filename)
