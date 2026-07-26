#server.py

"""
Web server for the Ootsav AI Marketing Agent.

Wraps the existing LangGraph brain (nodes/brain.py) in a chat-style web
UI: a chatbot panel on the right, plus a sidebar on the left for
uploading reference image(s).

This intentionally keeps a single, global, in-memory conversation —
same one-conversation-at-a-time model as app.py (the CLI). There's no
login/session system. If you want multiple independent conversations
later, the natural next step is keying `chat_state` by a session id
(e.g. a cookie) instead of using one global dict.

Run with:
    uvicorn server:app --reload

Then open http://127.0.0.1:8000
"""

import json
import queue
import shutil
import threading
import uuid
from pathlib import Path

from fastapi import FastAPI, File, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel
from starlette.datastructures import MutableHeaders

from langchain_core.messages import HumanMessage

from nodes.brain import brain
from config import MAX_IMAGE_REFERENCE_IMAGES, MAX_VIDEO_REFERENCE_IMAGES

BASE_DIR = Path(__file__).resolve().parent
UPLOAD_DIR = BASE_DIR / "uploads"
UPLOAD_DIR.mkdir(exist_ok=True)

STATIC_DIR = BASE_DIR / "static"

app = FastAPI(title="Ootsav AI Marketing Agent")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)


class NoCacheHeadersMiddleware:
    """
    Adds no-cache headers to every response WITHOUT buffering it.

    The previous version of this used `@app.middleware("http")`, which
    Starlette implements via `BaseHTTPMiddleware`. That class has a
    well-known limitation: to let you rewrite headers "after" the
    handler runs, it has to fully consume and buffer the ENTIRE response
    body first, then replay it. For a normal JSON response that's an
    invisible perf cost. For our `/api/message` SSE endpoint, it's fatal
    — every event (`status`, `director_prompt`, `done`) got held in that
    buffer until the whole multi-second generation finished, then
    dumped on the browser all at once. That's why the typing indicator
    never had time to show, "Reading your brief..." never got followed
    by anything until everything appeared at once, and the whole UI felt
    frozen instead of live.

    This is a raw ASGI middleware instead: it intercepts only the
    `http.response.start` message to inject headers, and passes every
    other ASGI message (each body chunk) straight through untouched —
    so streaming responses actually stream, chunk by chunk, as they're
    produced.
    """

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        async def send_wrapper(message):
            if message["type"] == "http.response.start":
                headers = MutableHeaders(scope=message)
                headers["Cache-Control"] = "no-cache, no-store, must-revalidate"
                headers["Pragma"] = "no-cache"
                headers["Expires"] = "0"
                # Insurance for anyone deploying behind nginx/most cloud
                # reverse proxies: several buffer proxied responses by
                # default, which would reintroduce the exact same
                # "everything arrives at once" symptom at the network
                # layer even with the ASGI-level fix above. This header
                # is the standard way to opt a response out of that.
                headers["X-Accel-Buffering"] = "no"
            await send(message)

        await self.app(scope, receive, send_wrapper)


app.add_middleware(NoCacheHeadersMiddleware)

# Uploaded reference images need to be reachable by URL too, since the
# frontend shows thumbnails for what's queued up.
app.mount("/uploads", StaticFiles(directory=str(UPLOAD_DIR)), name="uploads")


# -------------------------------------------------------
# Conversation state (single, global, in-memory)
# -------------------------------------------------------

def fresh_state() -> dict:
    return {
        "messages": [],
        "user_intent": {},
        "conversation_stage": "collecting_required_fields",
        "final_prompt": "",
        "generated_images": [],
        "generated_videos": [],
        "reference_images": [],
    }


chat_state: dict = fresh_state()
state_lock = threading.Lock()


def _is_reel(user_intent: dict) -> bool:
    return "reel" in (user_intent.get("content_type") or "").lower()


def _message_to_dict(message) -> dict:
    role = "user" if message.type == "human" else "assistant"
    return {"role": role, "content": message.content}


def _extract_media_urls(generation_results) -> list[str]:
    """
    generated_images / generated_videos hold whatever job_status last
    returned per job, with a convenience "_image_urls" / "_video_urls"
    key added when a URL was found (see utils/image_generation.py and
    utils/video_generation.py). Flatten that down to a plain URL list
    for the frontend.
    """
    urls: list[str] = []
    for item in generation_results or []:
        if not isinstance(item, dict):
            continue
        urls.extend(item.get("_image_urls") or [])
        urls.extend(item.get("_video_urls") or [])
    return urls


def _public_state() -> dict:
    """Trim the internal state down to what the frontend needs."""
    return {
        "messages": [_message_to_dict(m) for m in chat_state["messages"]],
        "user_intent": chat_state["user_intent"],
        "conversation_stage": chat_state["conversation_stage"],
        "final_prompt": chat_state["final_prompt"],
        "generated_image_urls": _extract_media_urls(chat_state["generated_images"]),
        "generated_video_urls": _extract_media_urls(chat_state["generated_videos"]),
        "pending_reference_images": [
            {"name": Path(p).name, "url": f"/uploads/{Path(p).name}"}
            for p in chat_state["reference_images"]
        ],
        "max_reference_images": (
            MAX_VIDEO_REFERENCE_IMAGES
            if _is_reel(chat_state["user_intent"])
            else MAX_IMAGE_REFERENCE_IMAGES
        ),
        "is_reel": _is_reel(chat_state["user_intent"]),
    }


class MessageIn(BaseModel):
    text: str


def _sse(event: str, data: dict) -> str:
    return f"event: {event}\ndata: {json.dumps(data)}\n\n"


# -------------------------------------------------------
# API routes
# -------------------------------------------------------

@app.get("/api/state")
def get_state():
    with state_lock:
        return _public_state()


@app.post("/api/reset")
def reset():
    global chat_state
    with state_lock:
        for path_str in chat_state.get("reference_images", []):
            try:
                Path(path_str).unlink(missing_ok=True)
            except Exception:
                pass
        chat_state = fresh_state()
        return _public_state()


@app.post("/api/upload")
async def upload_image(file: UploadFile = File(...)):
    suffix = Path(file.filename or "").suffix or ".png"
    dest = UPLOAD_DIR / f"{uuid.uuid4().hex}{suffix}"

    with dest.open("wb") as out:
        shutil.copyfileobj(file.file, out)

    with state_lock:
        cap = (
            MAX_VIDEO_REFERENCE_IMAGES
            if _is_reel(chat_state["user_intent"])
            else MAX_IMAGE_REFERENCE_IMAGES
        )
        chat_state["reference_images"].append(str(dest))
        # Enforce the same cap the backend already enforces at
        # generation time, so the sidebar never implies more images
        # will be used than actually will be.
        chat_state["reference_images"] = chat_state["reference_images"][:cap]

        return _public_state()


@app.post("/api/message")
async def send_message(payload: MessageIn):
    """
    Server-Sent Events stream for one chat turn.

    Events:
      status          - transient status text (e.g. "Thinking...")
      director_prompt - the Creative Director's final_prompt, sent as
                         soon as it's ready, ahead of the (slower)
                         image/video generation step
      done            - the full updated public state for this turn
      error           - something went wrong; message has details
    """

    event_queue: "queue.Queue" = queue.Queue()

    def on_prompt_ready(prompt: str):
        event_queue.put(("director_prompt", {"final_prompt": prompt}))

    def worker():
        try:
            with state_lock:
                chat_state["messages"].append(HumanMessage(content=payload.text))
                about_to_generate = chat_state["conversation_stage"] in (
                    "ready_to_generate",
                    "reviewing_image",
                )

            if about_to_generate:
                event_queue.put((
                    "status",
                    {"message": "Reading your brief..."},
                ))

            # brain() reads/mutates via its return value, not chat_state
            # directly — we merge the result back in below. Deliberately
            # NOT holding state_lock across this call: it can take a
            # while (LLM + Higgsfield calls with polling), and we don't
            # want /api/state or /api/upload blocked for that entire
            # window in a way that makes the UI feel frozen.
            update = brain(chat_state, on_prompt_ready=on_prompt_ready)

            with state_lock:
                # Replicate LangGraph's `add_messages` reducer by hand,
                # since we're calling the node function directly instead
                # of going through the compiled graph (which is what
                # lets us pass on_prompt_ready through in the first
                # place).
                new_messages = update.pop("messages", [])
                chat_state["messages"].extend(new_messages)
                chat_state.update(update)

            event_queue.put(("done", _public_state()))

        except Exception as e:
            event_queue.put(("error", {"message": str(e)}))
        finally:
            event_queue.put((None, None))  # sentinel

    threading.Thread(target=worker, daemon=True).start()

    def event_stream():
        while True:
            event, data = event_queue.get()
            if event is None:
                break
            yield _sse(event, data)

    return StreamingResponse(
        event_stream(),
        media_type="text/event-stream",
        headers={
            # Belt-and-suspenders alongside the middleware above — some
            # proxies/browsers key off headers set directly on the
            # response object rather than injected by middleware.
            "Cache-Control": "no-cache, no-store, must-revalidate",
            "X-Accel-Buffering": "no",
            "Connection": "keep-alive",
        },
    )


# Serve the frontend last, so /api/* routes above take precedence.
app.mount("/", StaticFiles(directory=str(STATIC_DIR), html=True), name="static")