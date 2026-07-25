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
# IMPORTANT: DEFAULT_VIDEO_MODEL below is a provisional pick, NOT a
# confirmed one. Sora 2 is confirmed NOT in Higgsfield's MCP catalog
# (models_explore(action="search", query="sora", type="video") returned
# zero results). "kling3_0_turbo" is the best documented candidate for a
# single-reference-image reel (per generate_video's own tool
# description), but its exact model_id, aspect-ratio support, and
# duration limits haven't been confirmed against a live
# models_explore(action="get", model_id=...) call.
#
# Before trusting this in production, run:
#   python -m utils.higgsfield_mcp_client
# and check the printed schema for "kling3_0_turbo", "kling3_0",
# "seedance_2_0", and "marketing_studio_video" (and search for "veo").
# Then override via .env — nothing else needs to change.
DEFAULT_VIDEO_MODEL = os.getenv("DEFAULT_VIDEO_MODEL", "kling3_0_turbo")
DEFAULT_VIDEO_ASPECT_RATIO = os.getenv("DEFAULT_VIDEO_ASPECT_RATIO", "9:16")
DEFAULT_REEL_DURATION_SECONDS = int(os.getenv("DEFAULT_REEL_DURATION_SECONDS", "8"))

# Same caveat as REFERENCE_MEDIA_ROLE above — confirm this is really
# "image" for whichever model DEFAULT_VIDEO_MODEL ends up being.
VIDEO_REFERENCE_MEDIA_ROLE = os.getenv("VIDEO_REFERENCE_MEDIA_ROLE", "image")