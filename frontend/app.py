"""Lite NotebookLM Arie - Streamlit frontend. Talks to Flask backend over HTTP."""
from __future__ import annotations

import os
from urllib.parse import quote

import requests
import streamlit as st

BACKEND_URL = os.getenv("BACKEND_URL", "http://localhost:5000").rstrip("/")
REQUEST_TIMEOUT = int(os.getenv("REQUEST_TIMEOUT", "180"))

st.set_page_config(page_title="Lite NotebookLM Arie", page_icon=None, layout="wide")


@st.cache_data(ttl=2, show_spinner=False)
def fetch_files() -> list[dict]:
    try:
        r = requests.get(f"{BACKEND_URL}/files", timeout=10)
        r.raise_for_status()
        return r.json()
    except requests.RequestException as e:
        st.session_state["_files_error"] = str(e)
        return []


def upload_files(files) -> dict:
    payload = [("file", (f.name, f.getvalue(), f.type)) for f in files]
    r = requests.post(f"{BACKEND_URL}/upload", files=payload, timeout=REQUEST_TIMEOUT)
    r.raise_for_status()
    return r.json()


def delete_file(filename: str) -> dict:
    r = requests.delete(f"{BACKEND_URL}/files/{quote(filename, safe='')}", timeout=30)
    if r.status_code == 404:
        return {"error": "Not found"}
    r.raise_for_status()
    return r.json()


def ask_backend(query: str) -> str:
    r = requests.post(f"{BACKEND_URL}/ask", json={"query": query}, timeout=REQUEST_TIMEOUT)
    if r.status_code >= 400:
        try:
            return f"Error: {r.json().get('error', r.text)}"
        except ValueError:
            return f"Error: {r.text}"
    return r.json().get("answer", "(empty response)")


if "messages" not in st.session_state:
    st.session_state["messages"] = []
if "uploader_key" not in st.session_state:
    st.session_state["uploader_key"] = 0


with st.sidebar:
    st.title("Lite NotebookLM Arie")
    st.caption(f"Backend: `{BACKEND_URL}`")

    st.subheader("Upload documents")
    uploaded = st.file_uploader(
        "PDF, DOCX, TXT, HTML",
        type=["pdf", "docx", "txt", "html", "htm"],
        accept_multiple_files=True,
        key=f"uploader-{st.session_state['uploader_key']}",
    )
    if uploaded:
        with st.spinner("Uploading & indexing..."):
            try:
                result = upload_files(uploaded)
            except requests.RequestException as e:
                st.error(f"Upload failed: {e}")
            else:
                for item in result.get("uploaded", []):
                    st.toast(f"Indexed: {item['filename']} ({item['chunk_count']} chunks)")
                for item in result.get("rejected", []):
                    st.toast(f"Rejected: {item['filename']} - {item['reason']}", icon="⚠️")
                st.session_state["uploader_key"] += 1
                fetch_files.clear()
                st.rerun()

    st.divider()
    col_h, col_r = st.columns([0.7, 0.3])
    col_h.subheader("Active files")
    if col_r.button("Refresh", use_container_width=True):
        fetch_files.clear()
        st.rerun()

    files = fetch_files()
    err = st.session_state.pop("_files_error", None)
    if err:
        st.error(f"Backend unreachable: {err}")
    elif not files:
        st.caption("No files yet. Upload above to get started.")
    else:
        for entry in files:
            name = entry["filename"]
            chunks = entry["chunk_count"]
            row = st.columns([0.72, 0.18, 0.10])
            row[0].markdown(f"**{name}**")
            row[1].caption(f"{chunks} chunks")
            if row[2].button("🗑️", key=f"del-{name}", help=f"Delete {name}"):
                with st.spinner(f"Deleting {name}..."):
                    res = delete_file(name)
                if "error" in res:
                    st.error(f"Delete failed: {res['error']}")
                else:
                    st.toast(f"Deleted: {name}")
                fetch_files.clear()
                st.rerun()


st.header("Chat with your documents")

for msg in st.session_state["messages"]:
    with st.chat_message(msg["role"]):
        st.markdown(msg["content"])

if prompt := st.chat_input("Ask about your documents..."):
    st.session_state["messages"].append({"role": "user", "content": prompt})
    with st.chat_message("user"):
        st.markdown(prompt)
    with st.chat_message("assistant"):
        with st.spinner("Thinking..."):
            try:
                answer = ask_backend(prompt)
            except requests.RequestException as e:
                answer = f"Error contacting backend: {e}"
        st.markdown(answer)
    st.session_state["messages"].append({"role": "assistant", "content": answer})
