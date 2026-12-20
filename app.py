"""Streamlit entry point for Document Intelligence System."""

from __future__ import annotations

import hashlib
import json
import os
from collections.abc import Callable, Sequence
from dataclasses import replace
from pathlib import Path

import streamlit as st
from dotenv import dotenv_values
from groq import APIConnectionError, APIStatusError, AuthenticationError, Groq, RateLimitError
from streamlit.runtime.uploaded_file_manager import UploadedFile

from documents import SUPPORTED_TYPES, Document, DocumentError, read_document
from rag import MAX_COMPARISON_FILES, Analyst, Answer, CompletionError, Passage, PassageIndex, split_text
from web_search import SearchError, search_web


APP_NAME = "Document Intelligence System"

STYLE = """
<style>
    [data-testid="stHeader"] { background: transparent; }
    [data-testid="stSidebar"] [data-testid="stFileUploaderDropzone"] {
        background: #fcfaf5;
        border: 1px dashed #9aa89b;
        border-radius: .85rem;
    }
    .stMainBlockContainer { max-width: 76rem; padding-top: 3.6rem; }
    .app-hero {
        display: flex;
        flex-wrap: wrap;
        align-items: center;
        justify-content: space-between;
        gap: 1.5rem 2rem;
        padding: clamp(1.35rem, 3.7vw, 2.7rem);
        border: 1px solid #123b33;
        border-radius: 1.25rem;
        background: radial-gradient(ellipse at 95% -40%, #368674 0%, transparent 67%), #123b33;
        box-shadow: 0 12px 32px #123b3315;
        color: #fffef4;
        margin-bottom: .45rem;
    }
    .app-hero h1 {
        color: inherit;
        font-size: clamp(1.8rem, 3.6vw, 3rem);
        line-height: 1.1;
        letter-spacing: -.045em;
        margin: 0 0 .65rem;
        padding: 0;
    }
    .app-hero p { color: #e5eee5; margin: 0; }
    .app-empty p { color: #4a5b50; margin: 0; }
    .app-library-stats { display: flex; gap: .65rem; margin: 0; padding: 0; }
    .app-library-stats div {
        min-width: 6rem;
        border: 1px solid #bcd4c857;
        border-radius: .85rem;
        padding: .65rem .9rem;
        background: #ffffff13;
    }
    .app-library-stats dt { color: #e5eee5; font-size: .82rem; }
    .app-library-stats dd {
        margin: 0;
        font-size: 1.45rem;
        line-height: 1.35;
        font-weight: 700;
        font-variant-numeric: tabular-nums;
    }
    [data-testid="stTabs"] [role="tablist"] {
        width: fit-content;
        max-width: 100%;
        gap: .25rem;
        padding: .27rem;
        border: 1px solid #deded2;
        border-radius: .85rem;
        background: #fffef9;
    }
    [data-testid="stTabs"] [data-baseweb="tab-highlight"],
    [data-testid="stTabs"] [data-baseweb="tab-border"],
    [data-testid="stTabs"] .react-aria-SelectionIndicator { display: none; }
    [data-testid="stTabs"] [role="tab"] { border-radius: .55rem; min-height: 2.65rem; padding: .52rem 1rem; }
    [data-testid="stTabs"] [role="tab"] p { font-size: .95rem; font-weight: 650; }
    [data-testid="stTabs"] [role="tab"][aria-selected="true"] { background: #e4f0e9; color: #125748; }
    .app-empty {
        display: flex;
        align-items: flex-start;
        gap: 1rem;
        border: 1px solid #deded2;
        border-radius: 1rem;
        background: #fffef9;
        padding: clamp(1.2rem, 3vw, 2.15rem);
    }
    .app-empty h2 { padding: 0; margin: 0 0 .35rem; font-size: 1.2rem; letter-spacing: -.02em; }
    .app-empty-icon {
        position: relative;
        flex: 0 0 2.75rem;
        height: 2.75rem;
        border-radius: .85rem;
        background: #e4f0e9;
    }
    .app-empty-icon::before, .app-empty-icon::after {
        content: "";
        position: absolute;
        width: .85rem;
        height: 1.1rem;
        border: 2px solid #15705f;
        border-radius: .15rem;
    }
    .app-empty-icon::before { left: .82rem; top: .7rem; background: #e4f0e9; z-index: 1; }
    .app-empty-icon::after { left: 1.1rem; top: .95rem; }
    .st-key-chat_controls, .st-key-summary_controls, .st-key-comparison_controls,
    .st-key-summary_result, .st-key-comparison_result { background: #fffef9; border-radius: 1rem; }
    [data-testid="stChatMessage"] { border-radius: .9rem; }
    [data-testid="stText"] pre { white-space: pre-wrap; overflow-wrap: anywhere; }
    @media (max-width: 640px) {
        .stMainBlockContainer { padding-top: 3.4rem; }
        .app-hero { gap: 1rem; }
        [data-testid="stTabs"] [role="tab"] { padding-inline: .75rem; }
    }
</style>
"""


def sync_library(uploads: Sequence[UploadedFile]) -> tuple[tuple[Document, ...], list[tuple[str, str]]]:
    cache = st.session_state.get("parsed_files", {})
    active = {}
    for upload in uploads:
        data = upload.getvalue()
        digest = hashlib.sha256(upload.name.encode("utf-8") + b"\0")
        digest.update(data)
        file_id = digest.hexdigest()
        if file_id in active:
            continue
        if file_id in cache:
            active[file_id] = cache[file_id]
            continue
        try:
            active[file_id] = read_document(file_id, upload.name, data)
        except DocumentError as error:
            active[file_id] = (upload.name, str(error))
        except Exception:
            active[file_id] = (upload.name, "Could not read this file. Check that it opens and try uploading a fresh copy.")

    st.session_state.parsed_files = active
    documents = []
    used_names: set[str] = set()
    for entry in active.values():
        if isinstance(entry, Document):
            label = entry.name
            number = 2
            while label in used_names:
                label = f"{entry.name} ({number})"
                number += 1
            documents.append(replace(entry, name=label))
            used_names.add(label)
    errors = [entry for entry in active.values() if isinstance(entry, tuple)]
    return tuple(documents), errors


def index_library(documents: Sequence[Document]) -> PassageIndex:
    revision = tuple(document.id for document in documents)
    if st.session_state.get("library_revision") != revision:
        st.session_state.index = PassageIndex(documents)
        st.session_state.library_revision = revision
        st.session_state.turns = []
        st.session_state.summary_results = {}
        st.session_state.comparison_result = None
        st.session_state.workflow_cache = {}
        for widget in ("chat_files", "summary_file", "compare_files"):
            st.session_state.pop(widget, None)
    return st.session_state.index


def run_analyst(api_key: str, status: str, operation: Callable[[Analyst], Answer]) -> Answer | None:
    try:
        with st.spinner(status), Groq(api_key=api_key, timeout=45, max_retries=1) as client:
            return operation(Analyst(client, st.session_state.workflow_cache))
    except AuthenticationError:
        st.error("Groq rejected the server credentials. Update the server configuration and restart the app.")
    except RateLimitError:
        st.warning("Groq's rate limit was reached. Try the same request when your quota resets. "
                   "Completed summary or comparison steps are reused during this session.")
    except APIConnectionError:
        st.error("The request to Groq could not finish. Check your connection and retry.")
    except APIStatusError as error:
        st.error(f"Groq could not complete the request (HTTP {error.status_code}). Check your Groq account and model access.")
    except CompletionError as error:
        st.error(str(error))
    return None


def show_answer(answer: Answer) -> None:
    if answer.notice:
        st.warning(answer.notice)
    # Keep Markdown tables and headings while avoiding remote image loads from generated text.
    st.markdown(answer.text.replace("![", r"\!\["))
    if answer.sources:
        with st.expander(f"Source excerpts ({len(answer.sources)})"):
            for source in answer.sources:
                st.text(f"[{source.ref}]  {source.filename} · {source.location}")
                if source.context:
                    st.text(source.context)
                st.text(source.text)
    if answer.web_sources:
        with st.expander(f"Web sources ({len(answer.web_sources)})"):
            for result in answer.web_sources:
                st.text(f"[{result.ref}]  {result.title}")
                st.link_button(f"Open {result.ref}", result.url)


def history_context(turns: Sequence[tuple[str, Answer]]) -> str:
    return json.dumps([
        {
            "question": next(split_text(question, limit=180), ""),
            "answer": next(split_text(answer.text, limit=230), ""),
        }
        for question, answer in turns[-2:]
    ], ensure_ascii=False)


def empty_panel(title: str, description: str) -> None:
    st.html(f"""
        <section class="app-empty">
            <div class="app-empty-icon" aria-hidden="true"></div>
            <div><h2>{title}</h2><p>{description}</p></div>
        </section>
    """)


def answer_chat(question: str, passages: Sequence[Passage], history: str, api_key: str,
                tavily_key: str) -> Answer | None:
    web_sources = ()
    notice = ""
    if tavily_key:
        try:
            with st.spinner("Searching with Tavily…"):
                web_sources = search_web(question, tavily_key)
            if not web_sources:
                notice = "Tavily returned no results for this question."
        except SearchError as error:
            notice = str(error)

    if not (passages or web_sources):
        st.warning(notice or "Select at least one document or enable web search.")
        return None

    answer = run_analyst(api_key, "Reading the available sources…",
                         lambda analyst: analyst.chat(question, passages, history, web_sources=web_sources))
    if answer is not None and notice:
        return replace(answer, notice=f"{notice} This answer uses the selected documents.")
    return answer


def chat_panel(names: dict[str, str], index: PassageIndex, api_key: str, tavily_key: str) -> None:
    turns = st.session_state.turns
    with st.container(border=True, key="chat_controls"):
        selection, actions = st.columns([4, 1], vertical_alignment="bottom")
        selected = []
        if names:
            selected = selection.multiselect("Search in", list(names), default=list(names),
                                             format_func=names.__getitem__, key="chat_files")
        help_text = ("Sends your question to Tavily and adds web sources to the answer." if tavily_key
                     else "Set TAVILY_API_KEY on the server to enable web search.")
        use_web = selection.toggle("Web search", key="tavily_search", disabled=not tavily_key, help=help_text)
        use_web = use_web and bool(tavily_key)
        if actions.button("Clear chat", disabled=not turns, width="stretch"):
            turns.clear()

    if not turns:
        if selected:
            empty_panel("Ask about your files", "Try asking about a deadline, a figure, or a specific clause.")
        elif use_web:
            empty_panel("Search the web", "Ask a question to get an answer with links to web sources.")
        elif tavily_key:
            empty_panel("Start a conversation", "Select a document from your library or turn on Web search.")
        else:
            empty_panel("Chat with your documents", "Upload a file or select an existing document to start a conversation.")
    for question, answer in turns:
        with st.chat_message("user"):
            st.text(question)
        with st.chat_message("assistant"):
            show_answer(answer)

    placeholder = "Ask a question" if use_web else "Ask a question about your documents"
    question = st.chat_input(placeholder, max_chars=2000, disabled=not api_key or not (selected or use_web))
    if question and question.strip():
        question = question.strip()
        previous_question, previous_sources = (turns[-1][0], turns[-1][1].sources) if turns else ("", ())
        passages = index.retrieve(question, set(selected), previous_question, previous_sources)
        with st.chat_message("user"):
            st.text(question)
        with st.chat_message("assistant"):
            answer = answer_chat(question, passages, history_context(turns), api_key, tavily_key if use_web else "")
        if answer is not None:
            turns.append((question, answer))
            st.rerun()


def summary_panel(documents: dict[str, Document], names: dict[str, str], index: PassageIndex, api_key: str) -> None:
    if not documents:
        empty_panel("Summarize a document", "Upload a file to pull out its main points, figures, and conclusions.")
        return

    with st.container(border=True, key="summary_controls"):
        selection, action = st.columns([3, 1], vertical_alignment="bottom")
        selected = selection.selectbox("Document to summarize", list(documents),
                                       format_func=names.__getitem__, key="summary_file")
        generate = action.button("Generate summary", type="primary", disabled=not api_key or selected is None,
                                 width="stretch")

    results = st.session_state.summary_results
    if generate:
        answer = run_analyst(api_key, "Summarizing the document…", lambda analyst: analyst.summarize(
            documents[selected], index.for_documents({selected})
        ))
        if answer is not None:
            results[selected] = answer
    if selected in results:
        with st.container(border=True, key="summary_result"):
            show_answer(results[selected])


def comparison_panel(documents: dict[str, Document], names: dict[str, str], index: PassageIndex, api_key: str) -> None:
    if len(documents) < 2:
        empty_panel("Compare files side by side", "Upload at least two documents to find agreements, differences, and gaps.")
        return

    with st.container(border=True, key="comparison_controls"):
        sources, options = st.columns(2)
        selected = sources.multiselect("Documents to compare", list(documents), default=list(documents)[:2],
                                       max_selections=MAX_COMPARISON_FILES, format_func=names.__getitem__, key="compare_files")
        focus = options.text_input("Comparison focus (optional)", placeholder="Pricing, timelines, or policy changes",
                                   max_chars=500).strip()
        compare = st.button("Compare documents", type="primary", disabled=not api_key or len(selected) < 2)

    selection = (tuple(selected), focus)
    if compare:
        answer = run_analyst(api_key, "Comparing the selected documents…", lambda analyst: analyst.compare(
            [documents[document_id] for document_id in selected], index, focus
        ))
        if answer is not None:
            st.session_state.comparison_result = (selection, answer)
    result = st.session_state.comparison_result
    if result is not None and result[0] == selection:
        with st.container(border=True, key="comparison_result"):
            show_answer(result[1])


def main() -> None:
    st.set_page_config(page_title=APP_NAME, page_icon="📄", layout="wide")
    st.html(STYLE)
    env_file = Path(__file__).with_name(".env")
    if not env_file.is_file():
        env_file = env_file.with_name(".ENV")
    file_settings = dotenv_values(env_file, encoding="utf-8-sig", interpolate=False)
    api_key = os.environ.get("GROQ_API_KEY", "").strip() or (file_settings.get("GROQ_API_KEY") or "").strip()
    tavily_key = os.environ.get("TAVILY_API_KEY", "").strip() or (file_settings.get("TAVILY_API_KEY") or "").strip()

    with st.sidebar:
        st.subheader("Document library")
        uploads = st.file_uploader("Upload documents", type=list(SUPPORTED_TYPES), accept_multiple_files=True,
                                   label_visibility="collapsed")
        st.caption("PDF, DOCX, XLSX, CSV, TXT, and Markdown")
        documents, errors = sync_library(uploads)
        for name, reason in errors:
            st.warning(f"{name}\n\n{reason}")
        for document in documents:
            for note in document.notes:
                st.warning(f"{document.name}\n\n{note}")

    try:
        index = index_library(documents)
    except OSError:
        st.error("The tokenizer could not initialize. Check the server’s network connection and reload the app.")
        return

    st.html(f"""
        <section class="app-hero" aria-labelledby="app-title">
            <div>
                <h1 id="app-title">{APP_NAME}</h1>
                <p>Ask questions, summarize documents, and compare sources side by side.</p>
            </div>
            <dl class="app-library-stats" aria-label="Library overview">
                <div><dt>Documents</dt><dd>{len(documents):,}</dd></div>
            </dl>
        </section>
    """)
    if not api_key:
        st.info("Analysis is available once Groq is configured on the server.")

    document_map = {document.id: document for document in documents}
    names = {document.id: document.name for document in documents}

    chat, summary, comparison = st.tabs(["Chat", "Summary", "Compare"])
    with chat:
        chat_panel(names, index, api_key, tavily_key)
    with summary:
        summary_panel(document_map, names, index, api_key)
    with comparison:
        comparison_panel(document_map, names, index, api_key)


main()
