"""Local Document Intelligence web server."""

from __future__ import annotations

import asyncio
from collections import deque
from contextlib import asynccontextmanager
import hashlib
import json
import logging
import os
import re
import secrets
import threading
import time
from dataclasses import asdict, dataclass, field, replace
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import unquote

import uvicorn
from anthropic import Anthropic, APIConnectionError, APIStatusError, AuthenticationError, RateLimitError
from dotenv import dotenv_values
from markdown_it import MarkdownIt
from starlette.applications import Starlette
from starlette.concurrency import run_in_threadpool
from starlette.middleware import Middleware
from starlette.middleware.trustedhost import TrustedHostMiddleware
from starlette.requests import Request
from starlette.responses import JSONResponse, PlainTextResponse, StreamingResponse
from starlette.routing import Mount, Route
from starlette.staticfiles import StaticFiles

from documents import Document, DocumentError, read_document
from rag import (MAX_COMPARISON_FILES, Analyst, Answer, CompletionError, PassageIndex,
                 Progress, counted, direct_reply, split_text, summary_body, without_tags)
from web_search import SearchError, search_web


ROOT = Path(__file__).resolve().parent
MAX_UPLOAD = 25 * 1024 * 1024
SESSION_TTL = 2 * 60 * 60
settings = dotenv_values(next((ROOT / n for n in (".env", ".ENV") if (ROOT / n).is_file()),
                              ROOT / ".env"), encoding="utf-8-sig", interpolate=False)


def setting(name: str) -> str:
    return os.getenv(name, "").strip() or (settings.get(name) or "").strip()


API_KEY = setting("ANTHROPIC_API_KEY")
SEARCH_KEY = setting("TAVILY_API_KEY")
# Hosted copies are public, so cap how much of the API credit visitors can use.
VISITOR_HOURLY_LIMIT = int(setting("VISITOR_HOURLY_LIMIT") or 20)
DAILY_LIMIT = int(setting("DAILY_LIMIT") or 200)
AI_ACTIONS = frozenset({"chat", "summary", "compare"})
# Render sets these variables for every web service.
HOSTED = bool(os.getenv("RENDER"))
PUBLIC_HOST = os.getenv("RENDER_EXTERNAL_HOSTNAME", "").strip()
# Only rendered model text goes through this renderer. Links come from validated web sources.
markdown = MarkdownIt("commonmark", {"html": False}).enable("table").disable(["image", "link", "autolink"])


def render_answer(answer: Answer) -> dict:
    return {**asdict(answer), "html": markdown.render(answer.text)}


@asynccontextmanager
async def lifespan(app: Starlette):
    # Reuse the SDK's connection pool. Conversation state stays in each workspace.
    if API_KEY:
        with Anthropic(api_key=API_KEY, timeout=180, max_retries=1) as client:
            app.state.client = client
            yield
    else:
        app.state.client = None
        yield


@dataclass
class Workspace:
    documents: dict[str, Document] = field(default_factory=dict)
    index: PassageIndex = field(default_factory=lambda: PassageIndex([]))
    turns: list[tuple[str, Answer]] = field(default_factory=list)
    cache: dict[str, str] = field(default_factory=dict)
    lock: asyncio.Lock = field(default_factory=asyncio.Lock)
    updated: float = field(default_factory=time.monotonic)

    def library(self) -> list[dict]:
        return [{"id": doc.id, "name": doc.name, "notes": doc.notes} for doc in self.documents.values()]

    def update(self, documents: dict[str, Document]) -> dict:
        # Commit only after the index succeeds, keeping citations consistent on failure.
        self.index = PassageIndex(list(documents.values()))
        self.documents = documents
        self.turns.clear()
        self.cache.clear()
        return {"documents": self.library(), "changed": True}

    def upload(self, name: str, data: bytes) -> dict:
        if not name or len(name) > 512:
            raise DocumentError("Choose a file with a valid name.")
        digest = hashlib.sha256(name.encode() + b"\0")
        digest.update(data)
        key = digest.hexdigest()
        if key in self.documents:
            return {"documents": self.library(), "changed": False}
        try:
            document = read_document(key, name, data)
        except DocumentError:
            raise
        except Exception as exc:
            raise DocumentError("Could not read this file. Check that it opens and try again.") from exc
        names = {item.name for item in self.documents.values()}
        number = 2
        while document.name in names:
            document = replace(document, name=f"{name} ({number})")
            number += 1
        return self.update({**self.documents, key: document})

    def chat(self, analyst: Analyst, ids: list[str], data: dict) -> Answer:
        question = data.get("question")
        if not isinstance(question, str) or not question.strip() or len(question) > 2000:
            raise DocumentError("Enter a question of up to 2,000 characters.")
        question = question.strip()
        previous = self.turns[-1] if self.turns else None
        if ids:
            analyst.report("status", "Searching " + (self.documents[ids[0]].name if len(ids) == 1
                                                     else counted(len(ids), "file")))
        passages = self.index.retrieve(question, set(ids), previous[0] if previous else "",
                                       previous[1].sources if previous else ())
        if ids:
            analyst.report("update", f"Found {counted(len(passages), 'passage')} to check")
        history = json.dumps([
            {"question": next(split_text(q, limit=180), ""),
             "answer": next(split_text(a.text, limit=230), "")}
            for q, a in self.turns[-2:]
        ], ensure_ascii=False)
        sources = ()
        notice = ""
        if data.get("web") is True:
            if not SEARCH_KEY:
                raise DocumentError("Set TAVILY_API_KEY in .env to enable web search.")
            analyst.report("status", "Searching the web")
            try:
                sources = search_web(question, SEARCH_KEY)
                if not sources:
                    notice = "Tavily returned no results."
                analyst.report("update", f"Found {counted(len(sources), 'web result')}")
            except SearchError as exc:
                notice = str(exc)
                analyst.report("update", "Web search unavailable")
        if not (passages or sources):
            raise DocumentError(notice or "Choose a document or turn on web search.")
        answer = analyst.chat(question, passages, history, web_sources=sources)
        if notice:
            answer = replace(answer, notice=f"{notice} This answer uses the selected documents.")
        self.turns.append((question, answer))
        return answer

    def execute(self, action: str, data: dict, client: Anthropic | None, progress: Progress | None = None) -> dict:
        if action == "clear":
            self.turns.clear()
            return {}
        if action == "remove":
            key = data.get("id")
            if not isinstance(key, str) or key not in self.documents:
                raise DocumentError("Document no longer available.")
            return self.update({k: v for k, v in self.documents.items() if k != key})
        ids = data.get("ids", [])
        if (not isinstance(ids, list) or any(not isinstance(k, str) or k not in self.documents for k in ids)
                or len(set(ids)) != len(ids)):
            raise DocumentError("Check your document selection.")
        if client is None:
            raise DocumentError("Set ANTHROPIC_API_KEY in .env and restart the server to run analysis.")
        analyst = Analyst(client, self.cache, progress)
        if action == "chat":
            result = self.chat(analyst, ids, data)
        elif action == "summary":
            if len(ids) != 1:
                raise DocumentError("Select one document to summarize.")
            result = analyst.summarize(self.documents[ids[0]], self.index.for_documents(set(ids)))
        elif action == "compare":
            if not 2 <= len(ids) <= MAX_COMPARISON_FILES:
                raise DocumentError(f"Choose between 2 and {MAX_COMPARISON_FILES} documents.")
            focus = data.get("focus", "")
            if not isinstance(focus, str) or len(focus) > 500:
                raise DocumentError("Use up to 500 characters for the comparison focus.")
            result = analyst.compare([self.documents[k] for k in ids], self.index, focus.strip())
        else:
            raise DocumentError("Unknown action.")
        return render_answer(result)


class UsageLimiter:
    """Count AI requests per visitor and across the site. Counts reset when the server restarts."""

    def __init__(self, hourly: int, daily: int):
        self.hourly = hourly
        self.daily = daily
        self.day = None
        self.total = 0
        self.visitors: dict[str, deque[float]] = {}

    def refuse(self, visitor: str) -> str:
        """Record a request, or return the reason it is over a limit."""
        today = datetime.now(timezone.utc).date()
        if today != self.day:
            self.day, self.total = today, 0
        now = time.monotonic()
        for key, times in list(self.visitors.items()):
            while times and now - times[0] >= 3600:
                times.popleft()
            if not times:
                del self.visitors[key]
        if self.total >= self.daily:
            return "This site has reached its daily limit. Please try again tomorrow."
        times = self.visitors.get(visitor, deque())
        if len(times) >= self.hourly:
            minutes = max(1, round((3600 - now + times[0]) / 60))
            return f"You have reached the hourly limit. Please try again in about {minutes} min."
        times.append(now)
        self.visitors[visitor] = times
        self.total += 1
        return ""


def visitor_id(request: Request) -> str:
    # Clients can forge X-Forwarded-For. Cloudflare, in front of Render, sets this header itself.
    return request.headers.get("cf-connecting-ip") or (request.client.host if request.client else "")


limiter = UsageLimiter(VISITOR_HOURLY_LIMIT, DAILY_LIMIT)
sessions: dict[str, Workspace] = {}


def error(message: str, status: int = 400) -> JSONResponse:
    return JSONResponse({"error": message}, status_code=status)


def failure(exc: Exception) -> tuple[str, int]:
    if isinstance(exc, (DocumentError, CompletionError)):
        return str(exc), 400
    if isinstance(exc, (json.JSONDecodeError, UnicodeError)):
        return "Invalid request.", 400
    if isinstance(exc, AuthenticationError):
        return "Anthropic rejected the API key. Check .env and restart the server.", 502
    if isinstance(exc, RateLimitError):
        return "Claude's rate limit was reached. Retry shortly to reuse completed steps.", 429
    if isinstance(exc, APIConnectionError):
        return "Could not connect to Anthropic. Check your connection and retry.", 502
    if isinstance(exc, APIStatusError):
        return f"Claude returned HTTP {exc.status_code}. Check your credits and model access.", 502
    if isinstance(exc, OSError):
        return "Could not read the document or connect to the service. Please retry.", 503
    logging.exception("Analysis failed")
    return "The response was interrupted. Please retry.", 500


def preview_html(action: str, data: dict, text: str) -> str:
    if action == "summary":
        text = summary_body(text)
    elif action == "chat":
        text = direct_reply(data["question"], text)
    # A delta can end halfway through a citation or formatting marker.
    text = re.sub(r"(?:\[[SW]?\d*|(?<!\S)\*{1,2}|(?<!\S)#{1,6})$", "", text)
    return markdown.render(without_tags(text))


async def stream_analysis(workspace: Workspace, action: str, data: dict, client: Anthropic | None):
    """Bridge the synchronous SDK to ASGI without blocking other workspaces."""
    loop = asyncio.get_running_loop()
    events = asyncio.Queue()
    disconnected = threading.Event()
    text = ""
    last_update = 0.0

    def progress(kind: str, value: str) -> None:
        nonlocal text, last_update
        if disconnected.is_set():
            raise CompletionError("Stream closed.")
        if kind == "delta":
            text += value
            now = time.monotonic()
            # Coalesce fast tokens and limit re-rendering as long lists grow.
            if now - last_update < min(0.25, 0.055 + len(text) / 100000):
                return
            last_update = now
            event = {"html": preview_html(action, data, text)}
        else:
            event = {kind: value}
        loop.call_soon_threadsafe(events.put_nowait, event)

    async def produce():
        async with workspace.lock:
            try:
                answer = await run_in_threadpool(workspace.execute, action, data, client, progress)
                events.put_nowait({"answer": answer})
            except Exception as exc:
                events.put_nowait({"error": failure(exc)[0]})
            finally:
                workspace.updated = time.monotonic()
                events.put_nowait(None)

    worker = asyncio.create_task(produce())
    try:
        while (event := await events.get()) is not None:
            yield json.dumps(event, ensure_ascii=False) + "\n"
    finally:
        disconnected.set()
        await asyncio.shield(worker)


async def api(request: Request) -> JSONResponse | StreamingResponse:
    action = request.path_params["action"]
    token = request.headers.get("x-workspace")
    if token is None:
        return error("Missing workspace header.", 403)
    now = time.monotonic()
    for key, item in list(sessions.items()):
        if not item.lock.locked() and now - item.updated > SESSION_TTL:
            del sessions[key]
    if token not in sessions:
        if action != "session":
            return error("Session expired. Reload the page and upload your files again.", 410)
        token = secrets.token_urlsafe(32)
        sessions[token] = Workspace()

    workspace = sessions[token]
    async with workspace.lock:
        try:
            if action == "session":
                return JSONResponse({
                    "token": token, "web": bool(SEARCH_KEY), "ai": bool(API_KEY),
                    "documents": workspace.library(), "maxCompare": MAX_COMPARISON_FILES,
                    "turns": [[q, render_answer(a)] for q, a in workspace.turns],
                })
            limit = MAX_UPLOAD if action == "upload" else 128 * 1024
            body = bytearray()
            async for chunk in request.stream():
                if len(body) + len(chunk) > limit:
                    return error("Maximum file size is 25 MB." if action == "upload" else "Request too large.", 413)
                body.extend(chunk)
            if action == "upload":
                name = unquote(request.headers.get("x-filename", ""))
                result = await run_in_threadpool(workspace.upload, name, bytes(body))
            else:
                data = json.loads(body)
                if not isinstance(data, dict):
                    return error("Expected a JSON object.")
                if HOSTED and action in AI_ACTIONS and (reason := limiter.refuse(visitor_id(request))):
                    return error(reason, 429)
                client = request.app.state.client
                if action in AI_ACTIONS and request.headers.get("accept") == "application/x-ndjson":
                    return StreamingResponse(
                        stream_analysis(workspace, action, data, client),
                        media_type="application/x-ndjson",
                        headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"},
                    )
                result = await run_in_threadpool(workspace.execute, action, data, client)
            return JSONResponse(result)
        except Exception as exc:
            return error(*failure(exc))
        finally:
            workspace.updated = time.monotonic()


class HealthCheck:
    """Answer the platform's health check before host validation."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        healthy = scope["type"] == "http" and scope["path"] == "/healthz"
        await (PlainTextResponse("ok") if healthy else self.app)(scope, receive, send)


app = Starlette(
    lifespan=lifespan,
    routes=[
        Route("/api/{action}", api, methods=["POST"]),
        Mount("/", StaticFiles(directory=ROOT / "static", html=True)),
    ],
    middleware=[
        Middleware(HealthCheck),
        Middleware(TrustedHostMiddleware, allowed_hosts=["localhost", "127.0.0.1", *filter(None, [PUBLIC_HOST])]),
    ],
)

if __name__ == "__main__":
    uvicorn.run(app, host="0.0.0.0" if HOSTED else "127.0.0.1", port=int(os.getenv("PORT") or 8501))
