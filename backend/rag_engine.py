"""CrewAI RagTool singleton + agent orchestration. NO langchain imports."""
from __future__ import annotations

import logging
import os
import shutil
import threading
from pathlib import Path
from typing import Any

from crewai import Agent, Crew, Task
from crewai_tools import RagTool

import storage

logger = logging.getLogger(__name__)

try:
    from crewai_tools.rag.data_types import DataType  # type: ignore
    _HAS_DATATYPE = True
except Exception:  # pragma: no cover - older/newer versions may relocate this
    DataType = None  # type: ignore[assignment]
    _HAS_DATATYPE = False


def _data_dir() -> Path:
    return Path(os.getenv("DATA_DIR", "./data")).resolve()


def _chroma_dir() -> Path:
    p = _data_dir() / "chroma"
    p.mkdir(parents=True, exist_ok=True)
    return p


def _build_config() -> dict[str, Any]:
    return {
        "embedding_model": {
            "provider": "openai",
            "config": {"model": os.getenv("OPENAI_EMBED_MODEL", "text-embedding-3-small")},
        },
        "vectordb": {
            "provider": "chroma",
            "config": {
                "collection_name": "lite_notebooklm",
                "dir": str(_chroma_dir()),
            },
        },
    }


def _resolve_data_type(name: str):
    """Map our string data_type ('PDF_FILE', 'DOCX', ...) to crewai DataType enum or None."""
    if not _HAS_DATATYPE or DataType is None:
        return None
    return getattr(DataType, name, None)


class RagEngine:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._tool: RagTool | None = None
        self._indexed: set[str] = set()

    def _get_tool(self) -> RagTool:
        if self._tool is None:
            logger.info("Initialising RagTool with persistent Chroma at %s", _chroma_dir())
            self._tool = RagTool(config=_build_config(), summarize=False)
            for path, data_type in storage.list_indexed_paths():
                self._add_unsafe(path, data_type)
        return self._tool

    def _add_unsafe(self, path: str, data_type: str) -> None:
        """Add a single file to the RagTool. Caller must hold self._lock."""
        if path in self._indexed:
            return
        if self._tool is None:
            raise RuntimeError("RagTool not initialised")

        dt = _resolve_data_type(data_type)
        try:
            if dt is not None:
                self._tool.add(path, data_type=dt)
            else:
                # Fallback for versions without the DataType enum: let embedchain infer.
                self._tool.add(path)
            self._indexed.add(path)
            logger.info("Indexed %s (%s)", path, data_type)
        except Exception:
            logger.exception("Failed to index %s", path)
            raise

    def add_file(self, path: str, data_type: str) -> None:
        with self._lock:
            self._get_tool()
            self._add_unsafe(path, data_type)

    def remove_file(self, _filename: str) -> None:
        """Rebuild the index: drop the Chroma collection and re-add everything still on disk."""
        with self._lock:
            self._tool = None
            self._indexed.clear()
            chroma = _chroma_dir()
            try:
                if chroma.exists():
                    shutil.rmtree(chroma, ignore_errors=False)
            except OSError as e:
                logger.warning("Could not fully clear chroma dir %s: %s", chroma, e)
            chroma.mkdir(parents=True, exist_ok=True)
            self._get_tool()  # eagerly rebuild so the next /ask is fast

    def ask(self, query: str) -> str:
        with self._lock:
            tool = self._get_tool()

        agent = Agent(
            role="Document Analyst",
            goal="Answer the user's question strictly from the indexed documents.",
            backstory=(
                "You are a careful research assistant. You only answer based on the "
                "content returned by your document search tool. If the answer is not "
                "in the documents, you say so plainly."
            ),
            tools=[tool],
            allow_delegation=False,
            verbose=False,
        )
        task = Task(
            description=(
                "Use the document search tool to answer the following question. "
                "Base your answer ONLY on the tool's results. If the documents do not "
                "contain the answer, respond: 'The provided documents do not contain "
                "an answer to this question.' Cite filenames when relevant.\n\n"
                f"Question: {query}"
            ),
            expected_output="A concise, document-grounded answer.",
            agent=agent,
        )
        crew = Crew(agents=[agent], tasks=[task], verbose=False)
        result = crew.kickoff()
        return str(result)


_engine: RagEngine | None = None


def get_engine() -> RagEngine:
    global _engine
    if _engine is None:
        _engine = RagEngine()
    return _engine
