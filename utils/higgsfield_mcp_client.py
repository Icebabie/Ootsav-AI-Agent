#utils/higgsfield_mcp_client.py

"""
MCP client for Higgsfield's hosted MCP server.

Replaces the old REST-based `higgsfield_client` usage. Higgsfield no
longer allows external models over the plain API-key endpoint — MCP
(or their CLI) is the supported path now.

What this module does:
  1. Opens a local browser for a one-time OAuth 2.1 (PKCE) login against
     Higgsfield's account system, the first time you ever run it.
  2. Caches the resulting tokens (and refresh token) to a JSON file on
     disk via FileTokenStorage, so every run after that reuses the cached
     token / silently refreshes it — no browser required.
  3. Exposes a small async wrapper (`HiggsfieldMCP`) for calling tools
     on the server (image generation, tool listing, etc.).

Run this file directly (`python -m utils.higgsfield_mcp_client`) once to
do the first login and print the tool list, so you can confirm the tool
name and argument names used in utils/image_generation.py actually match
what the live server exposes (these can change as Higgsfield updates
their MCP surface).
"""

import asyncio
import json
import mimetypes
import os
import sys
import threading
import webbrowser
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import urlparse, parse_qs

import httpx
from mcp import ClientSession

# Windows' default console encoding (cp1252) can't print some characters
# that show up in Higgsfield's tool descriptions (≤, —, etc). Force UTF-8
# with a safe fallback so debug output never crashes mid-print again.
try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass
from mcp.client.auth import OAuthClientProvider, TokenStorage
from mcp.client.streamable_http import streamablehttp_client
from mcp.shared.auth import (
    OAuthClientInformationFull,
    OAuthClientMetadata,
    OAuthToken,
)

from config import HIGGSFIELD_MCP_URL, HIGGSFIELD_TOKEN_STORE_PATH

REDIRECT_HOST = "localhost"
REDIRECT_PORT = 8765
REDIRECT_URI = f"http://{REDIRECT_HOST}:{REDIRECT_PORT}/callback"


# ---------------------------------------------------------------------------
# Token storage — the SDK gives you the protocol, you own persistence.
# Without this, OAuthClientProvider only keeps tokens in memory and you'd
# get the browser prompt on every single run.
# ---------------------------------------------------------------------------
class FileTokenStorage(TokenStorage):
    """Persists OAuth tokens + DCR client info to a local JSON file."""

    def __init__(self, path: Path):
        self.path = path
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._seed_from_env_if_missing()
        self._data: dict[str, Any] = self._read()

    def _seed_from_env_if_missing(self) -> None:
        """
        On a deployed host with an ephemeral filesystem (Render, Cloud
        Run, most free-tier PaaS), this file gets wiped on every cold
        restart/redeploy. There's also no browser to complete a fresh
        OAuth login on a headless server.

        Workaround: do the OAuth login once locally (where a browser
        exists), then set that resulting file's raw JSON content as the
        HIGGSFIELD_TOKENS_JSON environment variable / secret on the host.
        On boot, if there's no token file yet but this env var is set,
        write it to disk first — so the deployed process starts already
        authorized and only needs to silently refresh from then on,
        never re-opening a browser.
        """
        if self.path.exists():
            return

        seed = os.getenv("HIGGSFIELD_TOKENS_JSON")
        if not seed:
            return

        try:
            json.loads(seed)  # validate before writing, fail loudly if malformed
        except json.JSONDecodeError as e:
            raise RuntimeError(
                "HIGGSFIELD_TOKENS_JSON is set but isn't valid JSON — "
                "make sure you pasted the exact contents of your local "
                "higgsfield_tokens.json file, not a path to it."
            ) from e

        self.path.write_text(seed)

    def _read(self) -> dict[str, Any]:
        if self.path.exists():
            try:
                return json.loads(self.path.read_text())
            except (json.JSONDecodeError, OSError):
                return {}
        return {}

    def _write(self) -> None:
        self.path.write_text(json.dumps(self._data, indent=2))

    async def get_tokens(self) -> OAuthToken | None:
        raw = self._data.get("tokens")
        return OAuthToken.model_validate(raw) if raw else None

    async def set_tokens(self, tokens: OAuthToken) -> None:
        self._data["tokens"] = tokens.model_dump(mode="json")
        self._write()

    async def get_client_info(self) -> OAuthClientInformationFull | None:
        raw = self._data.get("client_info")
        return OAuthClientInformationFull.model_validate(raw) if raw else None

    async def set_client_info(self, client_info: OAuthClientInformationFull) -> None:
        self._data["client_info"] = client_info.model_dump(mode="json")
        self._write()


# ---------------------------------------------------------------------------
# Local callback server — catches Higgsfield's redirect
# (http://localhost:8765/callback?code=...&state=...) after login.
# ---------------------------------------------------------------------------
class _CallbackResult:
    def __init__(self):
        self.code: str | None = None
        self.state: str | None = None
        self.error: str | None = None


def _run_callback_server(result: _CallbackResult, ready_event: threading.Event) -> None:
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            params = parse_qs(urlparse(self.path).query)

            result.code = params.get("code", [None])[0]
            result.state = params.get("state", [None])[0]
            result.error = params.get("error", [None])[0]

            self.send_response(200)
            self.send_header("Content-Type", "text/html")
            self.end_headers()
            self.wfile.write(
                b"<html><body><h2>Higgsfield login complete.</h2>"
                b"<p>You can close this tab and return to the terminal.</p>"
                b"</body></html>"
            )
            ready_event.set()

        def log_message(self, *args):
            pass  # silence default request logging

    server = HTTPServer((REDIRECT_HOST, REDIRECT_PORT), Handler)
    server.timeout = 300
    server.handle_request()  # blocks for exactly one request, then returns
    server.server_close()


async def _redirect_handler(auth_url: str) -> None:
    print("\nOpening your browser to log into Higgsfield...")
    print(f"If it doesn't open automatically, visit:\n{auth_url}\n")
    await asyncio.to_thread(webbrowser.open, auth_url)


async def _callback_handler() -> tuple[str, str | None]:
    result = _CallbackResult()
    ready_event = threading.Event()

    server_thread = threading.Thread(
        target=_run_callback_server, args=(result, ready_event), daemon=True
    )
    server_thread.start()

    # Wait for the browser redirect without blocking the event loop.
    await asyncio.to_thread(ready_event.wait, 300)

    if result.error:
        raise RuntimeError(f"Higgsfield OAuth login failed: {result.error}")
    if not result.code:
        raise TimeoutError("Timed out waiting for Higgsfield OAuth login.")

    return result.code, result.state


def _build_oauth_provider() -> OAuthClientProvider:
    storage = FileTokenStorage(HIGGSFIELD_TOKEN_STORE_PATH)

    return OAuthClientProvider(
        server_url=HIGGSFIELD_MCP_URL,
        client_metadata=OAuthClientMetadata(
            client_name="Ootsav AI Marketing Agent",
            redirect_uris=[REDIRECT_URI],
            grant_types=["authorization_code", "refresh_token"],
            response_types=["code"],
        ),
        storage=storage,
        redirect_handler=_redirect_handler,
        callback_handler=_callback_handler,
    )


def _extract_result_data(result: Any) -> dict:
    """
    MCP tool results come back either as structured content (a dict, in
    newer server/SDK versions) or as a list of content blocks where the
    first TextContent block is usually a JSON string — but not always.
    Always return something JSON-serializable, even for plain-text or
    error responses, so callers/debug code never crash on this.
    """
    structured = getattr(result, "structuredContent", None)
    if structured:
        return structured

    texts: list[str] = []
    for block in getattr(result, "content", None) or []:
        text = getattr(block, "text", None)
        if text is not None:
            try:
                return json.loads(text)
            except json.JSONDecodeError:
                texts.append(text)
        else:
            texts.append(str(block))

    if texts:
        return {"raw_text": "\n".join(texts)}

    return {}


class HiggsfieldMCP:
    """
    Thin async wrapper around Higgsfield MCP tool calls.

    Opens a fresh session per call (simple + robust for how infrequently
    image generation happens in this app). Tokens are cached on disk via
    FileTokenStorage, so this only opens a browser the first time, or if
    the refresh token itself later expires / gets revoked.
    """

    def __init__(self):
        self._oauth = _build_oauth_provider()

    async def call_tool(self, tool_name: str, arguments: dict) -> Any:
        async with streamablehttp_client(HIGGSFIELD_MCP_URL, auth=self._oauth) as (
            read,
            write,
            _,
        ):
            async with ClientSession(read, write) as session:
                await session.initialize()
                return await session.call_tool(tool_name, arguments)

    async def upload_local_file(self, path: str) -> str:
        """
        Upload a local file (e.g. a reference image) and return its
        media_id, ready to use in generate_image's `medias[].value`.

        Flow per the confirmed media_upload/media_confirm schemas:
        1. media_upload -> presigned upload_url + media_id
        2. PUT the raw bytes to upload_url ourselves
        3. media_confirm -> finalizes the upload

        CONFIRMED LIVE RESPONSE SHAPE (from a real failure log): even for
        a single file, media_upload wraps its result in a batch-style
        "uploads" list:
            {"uploads": [{"upload_url": ..., "media_id": ..., "url": ...}]}
        The original code only checked for flat top-level upload_url/
        media_id keys and crashed on this. Both shapes are handled below.
        """
        file_path = Path(path)
        content_type = mimetypes.guess_type(file_path.name)[0] or "application/octet-stream"

        upload_result = await self.call_tool(
            "media_upload",
            {"filename": file_path.name, "content_type": content_type},
        )
        data = _extract_result_data(upload_result)

        # Real shape: {"uploads": [{...}]}. Unwrap it if present.
        entry = data
        uploads = data.get("uploads")
        if isinstance(uploads, list) and uploads:
            entry = uploads[0]

        upload_url = entry.get("upload_url") or entry.get("uploadUrl")
        media_id = entry.get("media_id") or entry.get("mediaId") or entry.get("id")

        if not upload_url or not media_id:
            raise RuntimeError(
                f"Unexpected media_upload response shape, please inspect: {data}"
            )

        async with httpx.AsyncClient() as client:
            put_response = await client.put(
                upload_url,
                content=file_path.read_bytes(),
                headers={"Content-Type": content_type},
            )
            put_response.raise_for_status()

        await self.call_tool("media_confirm", {"type": "image", "media_id": media_id})

        return media_id

    async def import_url(self, url: str) -> str:
        """Import a public image URL and return its media_id."""
        result = await self.call_tool("media_import_url", {"url": url, "type": "image"})
        data = _extract_result_data(result)

        # Defensive: media_upload turned out to wrap its result in a
        # list under a key (see upload_local_file above) even for a
        # single item — check for the same pattern here just in case,
        # though it hasn't been observed failing yet.
        entry = data
        for wrapper_key in ("media", "medias", "imports"):
            wrapped = data.get(wrapper_key)
            if isinstance(wrapped, list) and wrapped:
                entry = wrapped[0]
                break
            if isinstance(wrapped, dict):
                entry = wrapped
                break

        media_id = entry.get("media_id") or entry.get("mediaId") or entry.get("id")
        if not media_id:
            raise RuntimeError(
                f"Unexpected media_import_url response shape, please inspect: {data}"
            )

        return media_id

    async def generate_image(
        self,
        *,
        model: str,
        prompt: str,
        aspect_ratio: str | None = None,
        count: int = 1,
        medias: list[dict] | None = None,
        get_cost: bool = False,
        **extra_params: Any,
    ) -> dict:
        """
        Calls generate_image per the confirmed schema:
            { "params": { "model", "prompt", "aspect_ratio", "count",
                          "medias": [{"value": media_id_or_job_id, "role": ...}],
                          "get_cost", ...model-specific params like
                          resolution/quality via **extra_params } }
        """
        params: dict[str, Any] = {"model": model, "prompt": prompt, "count": count}

        if aspect_ratio:
            params["aspect_ratio"] = aspect_ratio
        if medias:
            params["medias"] = medias
        if get_cost:
            params["get_cost"] = True
        params.update(extra_params)

        result = await self.call_tool("generate_image", {"params": params})
        return _extract_result_data(result)

    async def get_model_info(self, model_id: str) -> dict:
        """
        Look up a single model's constraints (aspect ratios, params,
        and — importantly — valid medias[].role values) via
        models_explore(action='get', model_id=...).
        """
        result = await self.call_tool(
            "models_explore", {"action": "get", "model_id": model_id}
        )
        return _extract_result_data(result)

    async def list_tools(self) -> list[str]:
        tools = await self.list_tool_objects()
        return [t.name for t in tools]

    async def list_tool_objects(self) -> list[Any]:
        async with streamablehttp_client(HIGGSFIELD_MCP_URL, auth=self._oauth) as (
            read,
            write,
            _,
        ):
            async with ClientSession(read, write) as session:
                await session.initialize()
                result = await session.list_tools()
                return result.tools


higgsfield_mcp = HiggsfieldMCP()


# Tools whose exact argument shape we need before wiring up generation +
# reference-image handling. Add/remove names here as needed.
TOOLS_OF_INTEREST = [
    "generate_image",
    "models_explore",
    "media_upload",
    "media_import_url",
    "media_confirm",
    "job_status",
    "job_display",
    "reveal_generation",
    "generate_video",
    "shorts_studio_list_presets",
    "shorts_studio_create",
    "shorts_studio_create_preset",
    "shorts_studio_status",
    "dubbing",
    "list_voices",
    "create_voice",
]


if __name__ == "__main__":
    # One-off check: run `python -m utils.higgsfield_mcp_client`
    # Triggers the browser login (first time only, cached after that) and
    # prints the full input schema for the tools we actually care about,
    # so we can confirm exact argument names before wiring anything up.
    async def _debug():
        tools = await higgsfield_mcp.list_tool_objects()
        by_name = {t.name: t for t in tools}

        print(f"\n{len(tools)} tools available in total.\n")

        for name in TOOLS_OF_INTEREST:
            tool = by_name.get(name)
            print("=" * 70)
            print(name)
            print("=" * 70)
            if tool is None:
                print("  (not found on this server)\n")
                continue
            description = getattr(tool, "description", None)
            if description:
                print(f"  {description}\n")
            print("  inputSchema:")
            print(json.dumps(tool.inputSchema, indent=4))
            print()

        # Look up the medias[].role values valid for our default model,
        # since generate_image needs an exact role string per model.
        from config import DEFAULT_IMAGE_MODEL

        for attempt_args in (
            {"action": "get", "model_id": DEFAULT_IMAGE_MODEL},
            {"action": "list", "type": "image"},
        ):
            label = f"models_explore({attempt_args!r})"
            print("=" * 70)
            print(label)
            print("=" * 70)
            try:
                catalog = await higgsfield_mcp.call_tool("models_explore", attempt_args)
                data = _extract_result_data(catalog)
                print(json.dumps(data, indent=4)[:6000])
                print()
                if "raw_text" not in data:
                    break  # got real structured data, no need for the fallback call
            except Exception as e:
                print(f"  call failed: {e!r}\n")

        # Video models — for planning the reel/video feature. Prints
        # whatever's in the catalog so we can see which models support
        # multi-language voiceover/dubbing.
        print("=" * 70)
        print("models_explore({'action': 'search', 'query': 'sora', 'type': 'video'})")
        print("=" * 70)
        try:
            sora_search = await higgsfield_mcp.call_tool(
                "models_explore", {"action": "search", "query": "sora", "type": "video"}
            )
            sora_data = _extract_result_data(sora_search)
            print(json.dumps(sora_data, indent=4)[:6000])

            # If we got a model id back, pull its full constraints too
            # (duration options, medias roles) same as we did for gpt_image_2.
            candidate_ids = []

            def _collect_ids(node):
                if isinstance(node, dict):
                    if "id" in node and isinstance(node["id"], str):
                        candidate_ids.append(node["id"])
                    for v in node.values():
                        _collect_ids(v)
                elif isinstance(node, list):
                    for item in node:
                        _collect_ids(item)

            _collect_ids(sora_data)
            for model_id in dict.fromkeys(candidate_ids):  # dedupe, keep order
                print("=" * 70)
                print(f"models_explore({{'action': 'get', 'model_id': {model_id!r}}})")
                print("=" * 70)
                detail = await higgsfield_mcp.call_tool(
                    "models_explore", {"action": "get", "model_id": model_id}
                )
                print(json.dumps(_extract_result_data(detail), indent=4)[:4000])
                print()
        except Exception as e:
            print(f"  call failed: {e!r}")

        print("=" * 70)
        print("models_explore({'action': 'list', 'type': 'video'})")
        print("=" * 70)
        try:
            video_catalog = await higgsfield_mcp.call_tool(
                "models_explore", {"action": "list", "type": "video"}
            )
            print(json.dumps(_extract_result_data(video_catalog), indent=4)[:8000])
        except Exception as e:
            print(f"  call failed: {e!r}")

    asyncio.run(_debug())