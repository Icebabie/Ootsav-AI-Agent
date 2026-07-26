#config.py

from pathlib import Path

from dotenv import load_dotenv
import os

load_dotenv()

# Gemini
GEMINI_API_KEY = os.getenv("GEMINI_API_KEY")

# --- Higgsfield (legacy REST API key/secret) -------------------------------
# No longer used for image generation — Higgsfield blocks external models
# on the plain API-key endpoint. Kept only in case you still need it for
# something outside generation (e.g. an old upload call). Safe to delete
# once you've confirmed nothing else references these.
HF_API_KEY = os.getenv("HF_API_KEY")
HF_API_SECRET = os.getenv("HF_API_SECRET")

# --- Higgsfield (MCP) --------------------------------------------------
# Hosted MCP server. Override via .env if Higgsfield changes the URL or
# you point at a self-hosted MCP server instead.
HIGGSFIELD_MCP_URL = os.getenv("HIGGSFIELD_MCP_URL", "https://mcp.higgsfield.ai/mcp")

# Where OAuth tokens + client registration info get cached on disk so the
# app doesn't need to open a browser on every run. Override via .env if
# you want it somewhere else (e.g. inside the project for a dev container).
HIGGSFIELD_TOKEN_STORE_PATH = Path(
    os.getenv(
        "HIGGSFIELD_TOKEN_STORE_PATH",
        str(Path.home() / ".config" / "ootsav-ads" / "higgsfield_tokens.json"),
    )
)

# Image Generation Defaults
DEFAULT_IMAGE_MODEL = "gpt_image_2"
DEFAULT_IMAGE_RESOLUTION = "1k"   # gpt_image_2 options: 1k, 2k, 4k
DEFAULT_IMAGE_QUALITY = "low"     # gpt_image_2 options: low, medium, high

# gpt_image_2's medias[].roles is just ["image"], confirmed via
# models_explore(action="get", model_id="gpt_image_2"). If you ever
# switch DEFAULT_IMAGE_MODEL, re-run that lookup — role names are
# model-specific and this will silently be wrong for a different model.
REFERENCE_MEDIA_ROLE = "image"

# Reference image limits
MAX_IMAGE_REFERENCE_IMAGES = 4
MAX_VIDEO_REFERENCE_IMAGES = 1

# --- Video Generation Defaults ---------------------------------------------
# CONFIRMED: the official hosted Higgsfield MCP server's model roster
# includes Veo 3.1 (per Higgsfield's own site and independent write-ups
# describing the 7 hosted models: Soul V2, Veo 3.1, Kling 3.0, GPT Image 2,
# Flux 2, Nano Banana Pro, Seedance 2.0). Sora 2 is confirmed NOT present
# (models_explore(action="search", query="sora", type="video") returned
# zero results in testing) — so Veo 3.1 is the right pick per your
# original request.
#
# "veo3_1" below is a best-guess slug based on the naming pattern seen in
# other confirmed model ids (e.g. "kling3_0" — version folded into the
# name, no underscore before the major version). This has NOT been
# confirmed against a live models_explore(action="get", model_id=...)
# call yet. Before trusting this in production, run:
#   python -m utils.higgsfield_mcp_client
# and search/get for "veo" to confirm the exact id, its duration
# range, and its medias[].role — then override via .env
# (DEFAULT_VIDEO_MODEL=<confirmed_id>) without touching any code.
DEFAULT_VIDEO_MODEL = os.getenv("DEFAULT_VIDEO_MODEL", "veo3_1")
DEFAULT_VIDEO_ASPECT_RATIO = os.getenv("DEFAULT_VIDEO_ASPECT_RATIO", "9:16")
DEFAULT_REEL_DURATION_SECONDS = int(os.getenv("DEFAULT_REEL_DURATION_SECONDS", "8"))

# Same caveat as REFERENCE_MEDIA_ROLE above — confirm this is really
# "image" for whichever model DEFAULT_VIDEO_MODEL ends up being.
VIDEO_REFERENCE_MEDIA_ROLE = os.getenv("VIDEO_REFERENCE_MEDIA_ROLE", "image")

# --- Brand Reference (hardcoded, first-generation only) --------------------
# A single image (e.g. Ootsav's logo + a UI screenshot collage) that
# should automatically ride along as a reference on the FIRST generation
# of a post/reel — so the user never has to attach it themselves.
#
# It is intentionally NOT re-attached during an edit request ("use the
# same brand logo", "make it brighter", etc.) — at that point the
# already-generated image is passed back in as the reference instead
# (see nodes/brain.py's handle_review), and stacking the raw brand image
# on top of that would just confuse the edit model about what it's
# editing.
#
# To use this: drop your image file at the path below (create the
# `brand_reference` folder next to this file if it doesn't exist yet)
# and name it exactly "logo.png" (or change BRAND_REFERENCE_IMAGE_PATH to
# match your actual filename/extension). If the file isn't there, this
# feature is simply skipped — nothing else changes.
BRAND_REFERENCE_IMAGE_PATH = Path(
    os.getenv(
        "BRAND_REFERENCE_IMAGE_PATH",
        str(Path(__file__).resolve().parent / "brand_reference" / "logo.png"),
    )
)